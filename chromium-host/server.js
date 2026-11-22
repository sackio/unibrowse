// Chromium-host RPC: spawns + tracks + reaps container chromiums on behalf
// of the mcp-server, which lives in a separate container. Decouples chromium
// lifecycle from mcp-server lifecycle so deploys / restarts of the mcp-server
// don't kill in-flight Auth0 sessions / broker tabs.
//
// Endpoints (all JSON, port 9020, docker-network-only):
//   POST /launch     → spawn chromium + paired Xvfb. Returns {pid, display}.
//   GET  /processes  → list tracked chromiums (pid, profileName, startedAt, alive).
//   DELETE /processes/:pid → SIGTERM the chromium (graceful close).
//   GET  /health     → liveness probe.
//
// All the spawn / Xvfb / signal-handling / startup-cleanup / profile-self-heal
// logic from src/tools/chrome-launcher.ts lives HERE now. The client side in
// mcp-server becomes a thin HTTP POST.

import { spawn, execSync } from "node:child_process";
import * as http from "node:http";
import * as fs from "node:fs";
import * as path from "node:path";
import * as crypto from "node:crypto";
import * as os from "node:os";

const PORT = parseInt(process.env.PORT || "9020", 10);
const PROFILES_DIR = process.env.PROFILES_DIR || "/app/.chrome-profiles";
const EXTENSION_DIR = process.env.EXTENSION_DIR || "/app/extension";
const CHROME_BIN = process.env.CHROME_PATH || "/usr/bin/chromium-browser";

/** Track spawned chromium + Xvfb procs for graceful close + visibility. */
const launchedProcesses = new Map(); // pid → { proc, profileName, startedAt, display }
const launchedXvfbs = new Map();     // pid → { proc, display }

/* ---------- Persistent-profile allowlist ------------------------------- */
// Some profiles are NOT disposable: they hold long-lived auth state that is
// expensive to rebuild. `ecobee-broker` is the canonical case — a cookie
// holder for ha's ecobee_silent integration, sitting on an Auth0 SSO session
// that mints silent JWTs for three thermostats. It is idle BY DESIGN (weeks
// can pass with no interaction while it works perfectly), which is exactly
// why an activity-keyed reaper is the wrong instrument: it would
// preferentially kill whatever is most correct.
//
// An entry protects the profile from BOTH destroyers:
//   (1) the automatic reaper below, and
//   (2) `freshProfile:true` wiping profileDir at launch (the default!).
// It deliberately does NOT block reapExistingForProfile() during a launch of
// that same profile — that is the OWNER relaunching, and blocking it would
// break their self-heal.
//
// `owner` and `resetCost` are REQUIRED. That keeps the refusal text accurate
// per-profile (written by whoever knows the consequence, not hardcoded from
// one example), makes the owner DM deliverable at all, and forces whoever
// declares a profile persistent to articulate what breaks if it isn't.
//
// ⚠️ Read fresh on EVERY check, never cached: restarting this sidecar to pick
// up a config change would kill every chromium it tracks — including the ones
// the file exists to protect.
const PERSISTENT_FILE = process.env.PERSISTENT_FILE || path.join(PROFILES_DIR, "_persistent.json");
const loadPersistent = () => {
  try {
    if (!fs.existsSync(PERSISTENT_FILE)) return [];
    const raw = JSON.parse(fs.readFileSync(PERSISTENT_FILE, "utf8"));
    const list = Array.isArray(raw) ? raw : (raw.profiles || []);
    const ok = [];
    for (const e of list) {
      if (!e?.profileName) { console.warn(`[chromium-host] persistent entry skipped: no profileName`); continue; }
      if (!e.owner) { console.warn(`[chromium-host] persistent entry "${e.profileName}" skipped: owner is REQUIRED`); continue; }
      if (!e.resetCost) { console.warn(`[chromium-host] persistent entry "${e.profileName}" skipped: resetCost is REQUIRED`); continue; }
      ok.push(e);
    }
    return ok;
  } catch (e) {
    // Fail SAFE: an unreadable allowlist must not silently downgrade to
    // "nothing is protected". Treat parse failure as protect-everything by
    // returning a sentinel the callers honour.
    console.error(`[chromium-host] persistent allowlist unreadable (${e.message}) — failing SAFE (all profiles treated persistent)`);
    return null;
  }
};
const persistentEntry = (profileName) => {
  const list = loadPersistent();
  if (list === null) {
    return { profileName, owner: "unknown", resetCost: "unknown — allowlist file is unreadable, so this profile is protected by default", _failSafe: true };
  }
  return list.find((e) => e.profileName === profileName) || null;
};

/** ha's redraft: lead with the SAFE path, override last. */
const persistentRefusal = (entry, action) => [
  `EPERSISTENT: profile "${entry.profileName}" is marked persistent (owner: session \`${entry.owner}\`)`,
  ` — refusing to ${action}.`,
  ``,
  `YOU PROBABLY WANT A RESTART, NOT A WIPE.`,
  `A process-only restart reuses the profile and self-heals:`,
  `    browser_launch_isolated_chrome({profileName:"${entry.profileName}", freshProfile:false})`,
  `Try that first — it clears a hung or crashed chromium without touching auth state.`,
  ``,
  `Cost of wiping THIS profile: ${entry.resetCost}`,
  ``,
  `Not session \`${entry.owner}\`? Ask them before overriding.`,
  ``,
  `To deliberately reset anyway, re-issue with BOTH:`,
  `    freshProfile: true`,
  `    forceProfileName: "${entry.profileName}"`,
  `The profileName must be repeated verbatim. This friction is intentional.`,
  `Overrides are logged (caller + timestamp) and the owner is DM'd.`,
].join("\n");

/* ---------- Owner notification (best-effort, never throws) ------------- */
// Verified reachable from this container 2026-08-01 (POST → 201, delivered).
// Every exemption mechanism can fail; the difference between recoverable and
// catastrophic is whether the owner finds out in minutes or in days. So a
// reap or an override is ALWAYS announced — but a notify failure must never
// break or block the operation it is reporting.
const ATC_URL = process.env.ATC_URL || "http://192.168.1.168:3030/messages";

// ⚠️ DRILL MARKING (ha, 2026-08-01, after a live routing test). A rehearsal and
// a real incident were indistinguishable by priority — both `critical`, with
// only the content differing. The failure mode is the INVERSE of alert fatigue:
// a drill that looks identical to the real thing teaches the recipient that
// this alert is usually a drill, so the one that isn't gets pattern-matched
// away. An allowlist entry with `drill: true` therefore marks its notifications
// structurally, not just by wording, and drops them to `info`.
const drillTag = (entry) => (entry?.drill ? "[DRILL] " : "");
const drillPriority = (entry, real) => (entry?.drill ? "info" : real);
// Point the reader at where to look, not just what happened — matters for
// whoever reads this cold, which is the likely case for a rare alert.
const WHERE_TO_LOOK =
  "\n\nInspect current state: GET /reaper on chromium-host — lists every tracked " +
  "instance with persistent / owner / wouldReap, without waiting for a sweep.";
const notifyOwner = (owner, subject, content, priority = "warning") => {
  if (!owner || owner === "unknown") return;
  try {
    const u = new URL(ATC_URL);
    const body = JSON.stringify({ to: owner, from: "chromium-host", subject, content, priority });
    const req = http.request({
      host: u.hostname, port: u.port || 80, path: u.pathname, method: "POST",
      headers: { "Content-Type": "application/json", "Content-Length": Buffer.byteLength(body) },
      timeout: 5000,
    }, (res) => { res.resume(); });
    req.on("timeout", () => { console.warn(`[chromium-host] notify ${owner}: timeout`); req.destroy(); });
    req.on("error", (e) => console.warn(`[chromium-host] notify ${owner} failed: ${e.message}`));
    req.write(body); req.end();
  } catch (e) { console.warn(`[chromium-host] notify ${owner} threw: ${e.message}`); }
};

/* ---------- Startup cleanup -------------------------------------------- */
// Wipes stale SingletonLock/Socket/Cookie + stale /tmp/.X11-unix sockets
// from previous incarnations. Run once at boot.
//
// ⛔ ONLY OUR OWN LOCKS, AND THAT IS NOT A REFINEMENT — IT IS THE WHOLE POINT
// NOW THAT TWO SIDECARS SHARE ONE PROFILES DIRECTORY. This swept every profile
// unconditionally, so bringing up the second sidecar deleted the SingletonLock
// of all three browsers the first one was RUNNING (measured 2026-10-23 17:21:
// "startup cleanup: 18 stale lock/socket(s) removed", and apis / ots-xtest /
// alpacavpn2 were live). Nothing broke visibly, which is the hazard: the lock
// is the only thing stopping a second chromium opening the same user-data-dir,
// and two chromiums writing one profile's Cookies and History is corruption,
// not a conflict anyone gets told about.
//
// ⭐ THE DISCRIMINATOR IS IN THE LOCK ITSELF. Chromium writes SingletonLock as
// a symlink to `<hostname>-<pid>` (measured: `c9cda625ce96-40`), so a lock
// naming a hostname that is not ours belongs to another container — whose
// browser may be alive, and whose own boot will clean it. A lock naming US is
// stale by construction: our pid namespace restarted with us.
//
// ⛔ THIS REQUIRES A STABLE `hostname:` PER SIDECAR IN docker-compose.yml.
// Docker's default hostname is the container id, which changes on every
// recreate — so without it a recreated sidecar stops recognising its own
// predecessor's locks and leaves profiles permanently unlaunchable. The compose
// file sets `hostname: chromium-host` / `chromium-host-chrome` for exactly this
// reason; do not remove them.
//
// ⚠️ SingletonSocket and SingletonCookie carry no hostname, so they follow the
// lock's verdict rather than being judged on their own. Removing them while
// leaving a live foreign lock would strip a running browser's IPC path and
// leave it looking healthy.
const runStartupCleanup = () => {
  const cleaned = [];
  const me = os.hostname();
  const keptForeign = [];
  if (fs.existsSync(PROFILES_DIR)) {
    for (const profile of fs.readdirSync(PROFILES_DIR)) {
      const lockPath = path.join(PROFILES_DIR, profile, "SingletonLock");
      let target = null;
      try { target = fs.readlinkSync(lockPath); } catch { /* absent, or not a symlink */ }
      if (target) {
        // `<hostname>-<pid>`; the hostname itself may contain dashes, so split
        // on the LAST one. A target we cannot parse is treated as foreign —
        // the conservative direction, since the cost of keeping a stale lock
        // is one refused launch and the cost of removing a live one is a
        // corrupted profile.
        const cut = target.lastIndexOf("-");
        const host = cut > 0 ? target.slice(0, cut) : null;
        if (host !== me) {
          keptForeign.push(`${profile} (${target})`);
          continue;
        }
      }
      for (const lock of ["SingletonLock", "SingletonSocket", "SingletonCookie"]) {
        const p = path.join(PROFILES_DIR, profile, lock);
        try { fs.lstatSync(p); fs.unlinkSync(p); cleaned.push(p); } catch {}
      }
    }
  }
  if (keptForeign.length) {
    console.log(`[chromium-host] startup cleanup: LEFT ${keptForeign.length} lock(s) held by another container: ${keptForeign.join(", ")}`);
  }
  if (fs.existsSync("/tmp/.X11-unix")) {
    for (const f of fs.readdirSync("/tmp/.X11-unix")) {
      if (!/^X\d+$/.test(f)) continue;
      const p = path.join("/tmp/.X11-unix", f);
      try { fs.unlinkSync(p); cleaned.push(p); } catch {}
    }
  }
  if (cleaned.length) console.log(`[chromium-host] startup cleanup: ${cleaned.length} stale lock/socket(s) removed`);
};

/* ---------- Profile self-heal ------------------------------------------ */
const selfHealProfile = (profileDir) => {
  const prefs = path.join(profileDir, "Default", "Preferences");
  if (!fs.existsSync(prefs)) return;
  try {
    const obj = JSON.parse(fs.readFileSync(prefs, "utf8"));
    let dirty = false;
    if (obj?.profile?.exit_type && obj.profile.exit_type !== "Normal") {
      obj.profile.exit_type = "Normal"; dirty = true;
    }
    if (obj?.profile?.exited_cleanly === false) {
      obj.profile.exited_cleanly = true; dirty = true;
    }
    if (dirty) {
      fs.writeFileSync(prefs, JSON.stringify(obj));
      console.log(`[chromium-host] self-healed ${prefs}`);
    }
  } catch (e) { console.warn(`[chromium-host] self-heal failed (${prefs}): ${e.message}`); }
};

/* ---------- Stale extension state cleanup (freshProfile:false) -------- */
// Diagnosed 2026-06-11 (ha + ben): launching with freshProfile:false against
// a profile whose prior chromium was killed mid-flight (e.g. dead PID 19
// holding the ecobee-broker profile) causes the new chromium to die during
// service-worker startup — extension never registers, upstream sees
// `extensionId: None`. Wiping the whole profile fixes it but loses auth
// cookies (Auth0 SSO, OAuth refresh tokens, etc.), which the ecobee_silent
// broker depends on (freshProfile:false is by design).
//
// Intermediate tier: wipe ONLY the directories tied to extension/runtime
// state that go stale across launches, while preserving Cookies / Login
// Data / Local Storage / IndexedDB / page-side persistent storage.
//
// Wiped:
//   Singleton{Lock,Socket,Cookie}        — point at the dead chromium's PID
//   Default/Service Worker               — chromium's SW database (extension
//                                          SW + PAGE SWs). ⛔ This line used to
//                                          claim page SWs "reinstall themselves
//                                          cheaply on next visit". That is
//                                          UNTESTED, not falsified — see the
//                                          warning below.
//   Default/Extension State              — chromium's per-extension state
//   Default/Local Extension Settings     — extension's chrome.storage.local
//                                          (incl. stable __unibrowseExtensionId,
//                                          stale server_config). Seed CS
//                                          re-populates on next load.
//   Default/Extension Scripts            — chromium's extension script cache
//   Default/Extension Rules              — declarativeNetRequest rules cache
//
// Preserved (the whole point — Auth0 cookies live here):
//   Default/Cookies + Cookies-journal    — login session
//   Default/Login Data + journal         — saved passwords
//   Default/Local Storage                — page-side localStorage
//   Default/Session Storage              — page-side sessionStorage
//   Default/IndexedDB                    — page-side IndexedDB
//   Default/Web Data                     — autofill / forms
//
// ⛔ "COOKIES PRESERVED" IS NOT "THE SITE STILL WORKS", AND THE LIST ABOVE
// IMPLIED OTHERWISE UNTIL 2026-10-12. ⭐ That lesson stands on its own — a
// preservation list answers "what survives", not "does the site work", so state
// what BREAKS too. The incident that prompted it does NOT support a cause:
// WHAT HAPPENED: after this tier ran on ecobee-broker, the ecobee consumerportal
// rendered BLANK — bodyLen 0 after 35s, holding consumerportal/index.html#/devices
// and NOT bouncing to /en-us/, which is what a logged-out session does. The
// `auth0` cookie survived (httpOnly, exp 10-15).
// ⛔ THIS TIER IS UNPROVEN AS THE CAUSE, AND THE CAUSE IS UNKNOWN. An earlier
// version of this comment blamed the SW clear; that is RETRACTED. `ha` proposed
// the SW-shell theory at 01:11 EDT and WEAKENED IT THEMSELVES at 01:14 by
// measuring the tab: readyState complete, 23 scripts, body holding 15 top-level
// children including DIV.ng-scope ⇒ the AngularJS app BOOTSTRAPPED and then
// rendered nothing. A missing SW cache does not fit that. They also ruled out
// the integration re-navigating the shared tab (href byte-identical 42s apart).
// Their leading idea, ALSO NOT ESTABLISHED, is a dead portal SESSION: an
// unexpired httpOnly auth0 cookie coexisting with a server-side-dead session —
// the shape they measured 2026-10-11, where the portal showed a Logout link and
// "Hi !" / "My Devices (0)" at 111 chars, i.e. the cookie passes the page gate
// while the API returns nothing. Today is the same failure further along, at 0.
// ⭐ CONTROL, same tier, same night, measured by the unibrowse seat: profile
// alpaca-signup took the identical clear at ~00:45 and app.alpaca.markets/signup
// rendered FULLY afterwards (6 inputs, 1 form, #root height 2181). A real
// datapoint about this tier's blast radius — and no longer needed to exonerate a
// tier nobody is accusing.
// ⚠️ UNRESOLVED: whether the blank portal breaks ha's JWT macro at all, or is
// cosmetic. `ha` deliberately did NOT re-seed Auth0 at 01:20 — a botched login
// locks an account with a lock history for days — and armed a 07:30 check.
// ⛔ A HEALTHY POLL IS NOT EVIDENCE EITHER WAY: ha measured ecobee reads
// surviving ~11.5h on a cached token after an earlier sidecar death, so
// "it is polling" cannot distinguish a working JWT macro from a dead one.
// ⭐ METHOD, worth more than the incident: what killed the SW theory inside three
// minutes was a CAVEAT attached to the suggestion that carried it — "the initial
// HTML cannot itself come from the SW, so a fully blank page is not completely
// explained by the SW clear alone." State the limit of your own hypothesis and
// someone else can falsify it cheaply. Memo `c0f8d91f`.
const STALE_EXTENSION_DIRS = [
  "Default/Service Worker",
  "Default/Extension State",
  "Default/Local Extension Settings",
  "Default/Extension Scripts",
  "Default/Extension Rules",
];
const STALE_SINGLETON_FILES = ["SingletonLock", "SingletonSocket", "SingletonCookie"];
// ⛔⛔ THE WIPE IS WHY A POD GETS A NEW EXTENSION ID ON EVERY START, and the
// seeded `eid` does NOT save it. MEASURED 2026-10-15 on unibrowse-sidecar-0:
// three different ids across three launches of one pod, with the identity file
// still holding the id minted on 2026-10-13 and nothing ever adopting it.
// MECHANISM, which is a RACE and not a missing feature:
//   · background.js resolves its id when the service worker starts: it reads
//     chrome.storage.local.__unibrowseExtensionId and, finding nothing, MINTS a
//     random one, writes it, caches it in self, and registers with it.
//   · unibrowse-seed.js writes the seeded `eid` into that same key — but it is
//     a content script on the seed PAGE, so it cannot run before the worker.
//   · storage.local for the extension IS Default/Local Extension Settings,
//     which this function deletes, so each launch starts from empty and the
//     worker always wins the race.
// ⇒ The seed can only ever fix the NEXT launch, and the wipe removes it again
//   first. This is the same fault as the 1,329 ids in 26h on ha's
//   ecobee-broker, and it is an EXTERNAL-CONTRACT event: other seats match on
//   extension ids and on how many exist.
// ⭐ So a caller that needs a stable identity sets
//   UNIBROWSE_PRESERVE_EXTENSION_IDENTITY=1 and keeps Local Extension Settings,
//   which the PVC then carries across restarts. ⛔ DEFAULT IS OFF, deliberately:
//   ha's ecobee_silent broker hardcodes freshProfile:false precisely to keep
//   Auth0 cookies while getting a clean extension slate, and flipping the
//   default would change that seat's behaviour without telling them.
const PRESERVE_EXTENSION_IDENTITY =
  String(process.env.UNIBROWSE_PRESERVE_EXTENSION_IDENTITY || "") === "1";

const wipeStaleExtensionData = (profileDir) => {
  const removed = [];
  for (const f of STALE_SINGLETON_FILES) {
    const p = path.join(profileDir, f);
    try { fs.lstatSync(p); fs.unlinkSync(p); removed.push(f); } catch {}
  }
  for (const rel of STALE_EXTENSION_DIRS) {
    // Keeping this one directory is the whole of the fix; see the note above.
    if (PRESERVE_EXTENSION_IDENTITY && /Local Extension Settings/.test(rel)) {
      continue;
    }
    const p = path.join(profileDir, rel);
    if (!fs.existsSync(p)) continue;
    try {
      fs.rmSync(p, { recursive: true, force: true });
      removed.push(rel);
    } catch (e) {
      // NFS sillyrename / EBUSY: profiles dir is bind-mounted host-side. If
      // unlink fails, rename aside so the next launch isn't blocked.
      if (e?.code === "EBUSY" || e?.code === "ENOTEMPTY") {
        const aside = `${p}.dead-${Date.now()}`;
        try { fs.renameSync(p, aside); removed.push(`${rel} (→ ${path.basename(aside)})`); }
        catch (mvErr) { console.warn(`[chromium-host] wipeStale ${rel} failed: rm=${e.message} rename=${mvErr.message}`); }
      } else {
        console.warn(`[chromium-host] wipeStale ${rel} failed: ${e.message}`);
      }
    }
  }
  if (removed.length) console.log(`[chromium-host] wipeStale ${profileDir}: ${removed.join(", ")}`);
};

/* ---------- Managed server seed --------------------------------------- */
// Write a tiny JSON file into each profile telling the extension which MCP
// server URL to connect to. The extension's server-resolver checks here
// before falling back to localhost autodetect.
/* ---------- Incognito grant for the loaded extension -------------------- */
// ⛔ WITHOUT THIS AN ISOLATED PROFILE CANNOT OPEN AN INCOGNITO TAB, and the
// failure surfaces two hops away as "Extension not allowed in incognito mode"
// from browser_create_tab({incognito:true}) — which reads as a tool bug rather
// than a missing per-profile grant.
//
// MEASURED 2026-10-12: alpaca's VPN signup lane could not run the only signup
// method that passes (a FRESH INCOGNITO tab straight on /signup, memo
// 5eaf3446) because this grant has never existed on the ISOLATED path, while
// the site-browser path has seeded it since 2026-10-11 via
// scripts/utils/unibrowse-unpacked-entry.json. The lane was therefore running
// the procedure the corpus records as FAILING, so comparing it against the
// home slot was never like-for-like. The manifest already declares
// "incognito": "spanning", so the extension permits it; what was missing is
// the USER grant — the same field chrome://extensions' "Allow in incognito"
// toggle writes.
//
// ⭐ THE ID IS DERIVED, NOT HARDCODED. Chromium computes an unpacked
// extension's id from SHA-256 of its absolute directory path, first 128 bits,
// each hex nibble mapped to a-p. VERIFIED 2026-10-12 against two independent
// known ids: /app/extension => edoicfpldmlabgdalemfgflpldiijdmm (read out of a
// live container profile) and /mnt/nas/data/code/unibrowse/extension =>
// pikjoohganfooeancifkoccakcocchmk (the host template's id). ⇒ A hardcoded id
// would silently grant incognito to a NONEXISTENT extension if EXTENSION_DIR
// moved, and nothing would report it. (That fragility still exists in
// unibrowse-unpacked-entry.json, which hardcodes its id while the launcher
// overrides only the path.)
const unpackedExtensionId = (dir) =>
  crypto.createHash("sha256").update(dir, "utf8").digest("hex").slice(0, 32)
    .split("").map((c) => String.fromCharCode(97 + parseInt(c, 16))).join("");

const ensureIncognitoGrant = (profileDir, extDir) => {
  const prefsPath = path.join(profileDir, "Default", "Preferences");
  const id = unpackedExtensionId(extDir);
  try {
    let prefs = {};
    const existed = fs.existsSync(prefsPath);
    if (existed) prefs = JSON.parse(fs.readFileSync(prefsPath, "utf8"));
    const settings = ((prefs.extensions = prefs.extensions || {}).settings =
      prefs.extensions.settings || {});
    if (settings[id] && settings[id].incognito === true) return;
    // ⚠️ VERIFIED only for an entry chromium had ALREADY written: flipping it
    // on profile alpaca-signup worked (incognito tab created + attached +
    // rendered, 2026-10-12 00:52). Pre-seeding a MINIMAL entry into a virgin
    // profile is NOT verified — chromium may rewrite the entry when
    // --load-extension loads it. The log line says which case ran, so the
    // first virgin launch answers it rather than leaving it to be assumed.
    const seeded = !settings[id];
    settings[id] = Object.assign({}, settings[id], { incognito: true });
    fs.mkdirSync(path.dirname(prefsPath), { recursive: true });
    fs.writeFileSync(prefsPath, JSON.stringify(prefs));
    console.log(
      `[chromium-host] incognito granted to ${id} (${seeded ? "SEEDED NEW ENTRY — unverified path" : "flipped existing entry"}` +
      `${existed ? "" : ", Preferences created"}) in ${prefsPath}`,
    );
  } catch (e) {
    // ⛔ Never fail a launch over this: a profile that cannot open an incognito
    // tab is still a working browser for every other caller.
    console.warn(`[chromium-host] incognito grant failed (${prefsPath}): ${e.message}`);
  }
};

const writeServerSeed = (profileDir, serverHint) => {
  if (!serverHint) return;
  const seed = { url: serverHint, writtenBy: "chromium-host", at: new Date().toISOString() };
  try {
    fs.writeFileSync(path.join(profileDir, "managed-server.json"), JSON.stringify(seed));
  } catch (e) { console.warn(`[chromium-host] failed to write managed-server.json: ${e.message}`); }
};

/* ---------- Reap pre-existing chromium for same profile ---------------- */
// If a chromium is still alive for this profile, SIGTERM it before we wipe
// the profile or spawn a new one. Without this, the new chromium tries to
// acquire SingletonLock against a running peer using the same user-data-dir
// and either dies silently or comes up degraded — its extension never
// connects to mcp-server, which surfaces upstream as `extensionId: None`
// from browser_launch_isolated_chrome. (Diagnosed 2026-06-11: ha's
// ecobee_silent broker had been hitting a 16-day-old container PID 19
// holding the ecobee-broker profile after a recent extension-reload nuked
// its WS registration.)
//
// We look in TWO places: (1) our own launchedProcesses tracking map, and
// (2) raw `ps` for any chromium with `--user-data-dir=<that profile>`.
// (2) catches chromiums that survived a chromium-host process restart
// (they keep running but the tracking map is empty after our reboot).
const reapExistingForProfile = async (profileName) => {
  const profileDir = path.join(PROFILES_DIR, profileName);
  const tracked = []; // {pid, proc, display}
  for (const [pid, v] of launchedProcesses) {
    // ⚠️ Capture `display` HERE, before anything is killed. The first version
    // of the Xvfb reap below read launchedProcesses AFTER the kill+3s wait —
    // but each proc's own "exit" handler deletes its entry, so by then the
    // displays were already gone and the reap matched nothing. It silently did
    // nothing at all, and the leak looked fixed because the common path
    // (destroyInstance) was reaping correctly on its own.
    if (v.profileName === profileName) tracked.push({ pid, proc: v.proc, display: v.display });
  }
  // ps-scan for untracked chromiums using the same profile dir.
  const untrackedPids = [];
  try {
    // ⚠️ MUST be `ps -o pid,args`. This previously used `ps -eww -o pid=,args=`
    // — but this container is BUSYBOX, whose ps rejects `-w` outright
    // ("ps: unrecognized option: w"). execSync therefore threw, the catch below
    // logged a warning nobody read, and untrackedPids stayed EMPTY. So this
    // entire fallback — whose stated job is catching chromiums that survived a
    // chromium-host restart, i.e. exactly when launchedProcesses is empty and
    // this is the ONLY defence — has never once worked.
    // Verified 2026-08-01: with a chromium provably holding ecobee-broker, the
    // -eww form matched 0 processes and this form matched 1.
    // busybox ps prints full args (not truncated), so -ww was never needed.
    const out = execSync(
      `ps -o pid,args | grep -F -- "--user-data-dir=${profileDir}" | grep -v grep || true`,
      { encoding: "utf8" }
    );
    for (const line of out.split("\n")) {
      const m = line.trim().match(/^(\d+)\s+(.*)$/);
      if (!m) continue;
      const pid = parseInt(m[1], 10);
      const args = m[2];
      // Skip helper procs (zygote/gpu/utility/renderer) — only the main
      // chromium process holds the SingletonLock.
      if (/--type=(zygote|gpu-process|utility|renderer)/.test(args)) continue;
      if (tracked.some((t) => t.pid === pid)) continue;
      untrackedPids.push(pid);
    }
  } catch (e) { console.warn(`[chromium-host] ps scan failed: ${e.message}`); }

  if (!tracked.length && !untrackedPids.length) return;
  console.log(`[chromium-host] reaping for profile ${profileName}: tracked=[${tracked.map(t=>t.pid).join(",")}] untracked=[${untrackedPids.join(",")}]`);

  for (const t of tracked) {
    try { t.proc.kill("SIGTERM"); }
    catch (e) { console.warn(`[chromium-host] SIGTERM tracked pid=${t.pid} failed: ${e.message}`); }
  }
  for (const pid of untrackedPids) {
    try { process.kill(pid, "SIGTERM"); }
    catch (e) { console.warn(`[chromium-host] SIGTERM untracked pid=${pid} failed: ${e.message}`); }
  }

  // Wait up to 3s for all to die. Tracked drop out of launchedProcesses via
  // their exit handler; untracked we re-check with kill(0).
  const allPids = [...tracked.map(t => t.pid), ...untrackedPids];
  const deadline = Date.now() + 3000;
  const isAlive = (pid) => {
    if (launchedProcesses.has(pid)) return true;
    try { process.kill(pid, 0); return true; } catch { return false; }
  };
  while (Date.now() < deadline) {
    if (!allPids.some(isAlive)) break;
    await new Promise((r) => setTimeout(r, 100));
  }
  for (const pid of allPids) {
    if (!isAlive(pid)) continue;
    try {
      console.warn(`[chromium-host] pid=${pid} did not exit on SIGTERM; SIGKILL`);
      process.kill(pid, "SIGKILL");
    } catch (e) { console.warn(`[chromium-host] SIGKILL pid=${pid} failed: ${e.message}`); }
  }

  // ⚠️ TEAR DOWN THE PAIRED XVFBs TOO. destroyInstance() already does this and
  // carries a comment explaining why: without it "a fix for the leak merely
  // relocates it — the chromium dies, the Xvfb lingers, and a display number
  // burns on every cycle." That fix was applied there and never propagated
  // HERE, which is the path every RELAUNCH takes. Measured 2026-08-12: a caller
  // relaunching `ecobee-broker` every ~75s leaked one Xvfb per cycle and
  // consumed the whole :90-:189 range (100 live Xvfbs, host load 8) in a few
  // hours, after which every launch landed on a random already-occupied
  // display. The chromium reap above was working perfectly the entire time —
  // which is exactly why nobody looked here.
  const freedDisplays = new Set();
  for (const t of tracked) if (t.display) freedDisplays.add(t.display);
  for (const [xpid, v] of launchedXvfbs) {
    if (!v.display || !freedDisplays.has(v.display)) continue;
    // Don't kill an Xvfb some OTHER still-live chromium is sharing.
    const shared = Array.from(launchedProcesses.entries())
      .some(([p, e2]) => !allPids.includes(p) && e2.display === v.display);
    if (shared) { console.warn(`[chromium-host] display ${v.display} shared; leaving Xvfb ${xpid} up`); continue; }
    try { v.proc.kill("SIGTERM"); launchedXvfbs.delete(xpid); } catch {}
    console.log(`[chromium-host] reaped Xvfb ${xpid} (${v.display}) paired to ${profileName}`);
  }

  // Final settle for the kernel to release file handles on the profile dir
  // so the imminent rmSync succeeds first time.
  await new Promise((r) => setTimeout(r, 200));
};

/* ---------- Orphan-Xvfb sweep ------------------------------------------ */
// The backstop. Every targeted reap is keyed on knowing which Xvfb belongs to
// which chromium — via launchedXvfbs, or the tracked entry's `display`. Both
// fail for an instance that outlived a chromium-host restart, because the
// tracking maps start empty and nothing reconstructs them. That is precisely
// the population that accumulates.
//
// So instead of trusting bookkeeping, ask the kernel: an Xvfb whose display
// has no chromium on it is garbage, however it got that way. This is what
// would have caught the original 100-display exhaustion regardless of which
// path leaked it.
//
// ⚠️ Age guard: an Xvfb we spawned seconds ago legitimately has no chromium
// yet (we spawn it, wait for the socket, THEN spawn chromium). Untracked
// Xvfbs need no guard — they predate this process, so they cannot be mid-launch.
const XVFB_ORPHAN_GRACE_MS = 60_000;

const scanProcs = () => {
  const xvfbs = [];        // {pid, display}
  const chromeDisplays = new Set();
  let pids = [];
  try { pids = fs.readdirSync("/proc").filter(n => /^\d+$/.test(n)); } catch { return { xvfbs, chromeDisplays }; }
  for (const pid of pids) {
    let cmd;
    try { cmd = fs.readFileSync(`/proc/${pid}/cmdline`, "utf8"); } catch { continue; }
    if (!cmd) continue;
    const parts = cmd.split("\0").filter(Boolean);
    if (!parts.length) continue;
    if (/(^|\/)Xvfb$/.test(parts[0])) {
      const d = parts.find(a => /^:\d+$/.test(a));
      if (d) xvfbs.push({ pid: parseInt(pid, 10), display: d });
      continue;
    }
    if (!parts.some(a => a.startsWith("--user-data-dir="))) continue;
    if (parts.some(a => /^--type=/.test(a))) continue;   // helper proc, not the browser
    try {
      const env = fs.readFileSync(`/proc/${pid}/environ`, "utf8");
      const m = env.split("\0").find(v => v.startsWith("DISPLAY="));
      if (m) chromeDisplays.add(m.slice("DISPLAY=".length));
    } catch { /* raced with exit */ }
  }
  return { xvfbs, chromeDisplays };
};

const reapOrphanXvfbs = (reason = "sweep") => {
  const { xvfbs, chromeDisplays } = scanProcs();
  const now = Date.now();
  let reaped = 0;
  for (const { pid, display } of xvfbs) {
    if (chromeDisplays.has(display)) continue;
    const tracked = launchedXvfbs.get(pid);
    if (tracked && now - (tracked.spawnedAt || 0) < XVFB_ORPHAN_GRACE_MS) continue;  // mid-launch
    try {
      process.kill(pid, "SIGTERM");
      launchedXvfbs.delete(pid);
      reaped++;
    } catch { /* already gone */ }
  }
  if (reaped) console.log(`[chromium-host] orphan-Xvfb sweep (${reason}): reaped ${reaped} display(s) with no chromium`);
  return reaped;
};

/* ---------- Relaunch-loop breaker -------------------------------------- */
// A caller whose recovery for "my browser isn't working" is "relaunch it" will
// relaunch forever, because relaunching is itself destructive: it wipes the
// profile's extension storage and therefore the stable extensionId the caller
// was looking for. The retry destroys the thing it is retrying for.
//
// Measured 2026-08-12: ha's `ecobee-broker` was relaunched 1,329 times in 26
// hours — one every ~75s, sustained, each leaking an Xvfb until the whole
// :90-:189 display range was gone and office sat at load 8. Nothing anywhere
// in the path said "this is the 400th time."
//
// ⭐ The guard is a LOOP DETECTOR, not a cooldown. A fixed minimum interval
// would punish legitimate rapid relaunches (a test harness, a human iterating)
// while a 75s loop sails straight through it — 75s is already slower than any
// cooldown worth setting. What distinguishes a loop is SUSTAINED repetition,
// so that is what to measure.
const LOOP_WINDOW_MS = parseInt(process.env.LOOP_WINDOW_MS || `${15 * 60 * 1000}`, 10);
const LOOP_MAX_LAUNCHES = parseInt(process.env.LOOP_MAX_LAUNCHES || "8", 10);
const launchHistory = new Map();   // profileName → [epochMs, ...]

const detectRelaunchLoop = (profileName) => {
  if (!profileName) return null;
  const now = Date.now();
  const hist = (launchHistory.get(profileName) || []).filter(t => now - t < LOOP_WINDOW_MS);
  hist.push(now);
  launchHistory.set(profileName, hist);
  if (hist.length <= LOOP_MAX_LAUNCHES) return null;
  const spanMin = Math.round((now - hist[0]) / 60000) || 1;
  console.warn(
    `[chromium-host] RELAUNCH LOOP: "${profileName}" launched ${hist.length}x in ${spanMin}min — refusing. ` +
    `Relaunching wipes the profile's extension storage, so the extensionId changes every cycle; ` +
    `if the caller is retrying because the id went missing, retrying is what removed it.`
  );
  return {
    error: "ERELAUNCHLOOP",
    profileName,
    launches: hist.length,
    windowMinutes: Math.round(LOOP_WINDOW_MS / 60000),
    message:
      `Refusing to relaunch "${profileName}": ${hist.length} launches in the last ${spanMin} minutes ` +
      `looks like a retry loop. Each relaunch WIPES this profile's extension storage and mints a NEW ` +
      `extensionId, so if you are relaunching because the extensionId you had stopped working, the ` +
      `relaunch is the cause and not the cure. Attach to the existing instance instead ` +
      `(browser_list_attached_tabs shows the current extensionId), or wait out the window. ` +
      `Tune with LOOP_MAX_LAUNCHES / LOOP_WINDOW_MS.`,
  };
};

/* ---------- Proxy spec (MIRROR of src/utils/proxy-spec.ts) ------------- */
// ⚠️ DUPLICATED DELIBERATELY. This container has no build step and no access to
// the mcp-server tree's path aliases, so it cannot import that module. If the
// accepted grammar changes on one side, change it on the other: a spec accepted
// here but rejected there (or the reverse) means the proxy applies on one launch
// path and not the other, which presents as an intermittent exit IP.
const PROXY_SCHEMES = ["http", "https", "socks4", "socks5"];
const DEFAULT_PROXY_BYPASS = [
  "localhost", "127.0.0.1", "[::1]",
  "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "169.254.0.0/16",
];

function parseProxySpec(raw) {
  if (typeof raw !== "string" || raw.trim() === "") throw new Error("proxy must be a non-empty string");
  const spec = raw.trim();
  if (spec.startsWith("-")) throw new Error(`proxy may not start with '-': ${JSON.stringify(spec)}`);
  if (/[\s;'"|&$`\\<>(){}]/.test(spec)) throw new Error(`proxy contains forbidden characters: ${JSON.stringify(spec)}`);
  if (spec.includes("@")) throw new Error("proxy may not carry credentials — a command line is world-readable via ps");
  let scheme = "", hostPort = spec;
  const i = spec.indexOf("://");
  if (i !== -1) {
    scheme = spec.slice(0, i).toLowerCase();
    hostPort = spec.slice(i + 3);
    if (!PROXY_SCHEMES.includes(scheme)) throw new Error(`proxy scheme must be one of ${PROXY_SCHEMES.join(", ")}`);
  }
  if (hostPort.includes("/")) throw new Error("proxy must be host:port with no path");
  let host, portStr;
  const v6 = hostPort.match(/^\[([0-9A-Fa-f:]+)\]:(\d+)$/);
  if (v6) { host = `[${v6[1]}]`; portStr = v6[2]; }
  else {
    const idx = hostPort.lastIndexOf(":");
    if (idx === -1) throw new Error("proxy must include a port");
    host = hostPort.slice(0, idx); portStr = hostPort.slice(idx + 1);
    if (!/^[A-Za-z0-9.\-_]+$/.test(host)) throw new Error(`proxy host is not a hostname or IPv4 literal: ${JSON.stringify(host)}`);
  }
  if (!host) throw new Error("proxy is missing a host");
  if (!/^\d+$/.test(portStr)) throw new Error("proxy port must be numeric");
  const port = Number(portStr);
  if (port < 1 || port > 65535) throw new Error(`proxy port out of range 1-65535 (got ${port})`);
  return scheme ? `${scheme}://${host}:${port}` : `${host}:${port}`;
}

// The mcp-server host is appended whether or not the caller kept the defaults:
// a killswitch VPN blocks LAN egress, so proxying the extension's own WebSocket
// FAILS it, and the launch then reads as "the proxy is broken".
function buildProxyBypassList(override, serverHint) {
  const base = override && String(override).trim() !== ""
    ? String(override).split(";").map((x) => x.trim()).filter(Boolean)
    : [...DEFAULT_PROXY_BYPASS];
  let serverHost = "";
  try { if (serverHint) serverHost = new URL(String(serverHint).replace(/^ws/, "http")).hostname; } catch {}
  if (serverHost && !base.some((e) => e.toLowerCase() === serverHost.toLowerCase())) base.push(serverHost);
  return base.join(";");
}

/* ---------- Portable-profile marker ------------------------------------ */
// ⭐ A PROPERTY OF THE PROFILE, NOT OF THE CALL. A profile whose cookies were
// sealed with Chrome's fixed no-keyring key (anything from an osdrive.sh rig,
// which passes --password-store=basic so its profiles can move between hosts)
// must be launched with that same flag here or Chrome cannot decrypt them.
// Making it a launch argument instead would mean a caller who forgets it gets
// a browser that comes up silently signed out — so it lives next to the
// profile, where it cannot be forgotten. Sibling of Default/, like
// .unibrowse-identity.json, so wipeStaleExtensionData cannot reach it.
const PORTABLE_MARKER = ".unibrowse-portable";
const isPortableProfile = (profileDir) => {
  try { return fs.existsSync(path.join(profileDir, PORTABLE_MARKER)); } catch { return false; }
};

/* ---------- Launch a chromium ------------------------------------------ */
const launchChromium = async ({
  profileName,
  urls = ["chrome://extensions/"],
  freshProfile = true,
  headless = false,
  width,
  height,
  serverHint,            // e.g. "ws://mcp-server:9010/ws"
  proxy,                 // scoped VPN/proxy egress for THIS profile only
  proxyBypassList,       // caller override; REPLACES the defaults, never merges
  forceProfileName,      // must equal profileName verbatim to wipe a persistent profile
  caller,                // optional session id, for the override audit line
}) => {
  if (!profileName) throw new Error("profileName is required");
  if (!fs.existsSync(PROFILES_DIR)) fs.mkdirSync(PROFILES_DIR, { recursive: true });
  const profileDir = path.join(PROFILES_DIR, profileName);
  // Reap any tracked chromium for this profileName first — fresh-launch
  // semantics require we don't co-exist with a stale instance holding the
  // SingletonLock. This runs whether or not freshProfile is set, because the
  // collision happens regardless of whether the dir is wiped.
  await reapExistingForProfile(profileName);
  // NFS-resilient cleanup — see chrome-launcher.ts for the rationale.
  // .nfsXXXX sillyrenames from the previous chromium can throw EBUSY on
  // unlink; fall back to renaming the dir aside so the fresh launch isn't
  // blocked. External sweep reaps *.dead-* later.
  // ⚠️ PERSISTENT GUARD — the second destroyer. `freshProfile` DEFAULTS TO
  // TRUE, so an ordinary-looking relaunch silently wipes profileDir and any
  // auth state in it. For a persistent profile that must be deliberate, and
  // the override has to NAME the profile: a bare `force:true` gets set once
  // in a helper and inherited by every later call, so the friction evaporates
  // without anyone noticing. `forceProfileName` cannot be inherited usefully.
  if (freshProfile) {
    const pe = persistentEntry(profileName);
    if (pe && forceProfileName !== profileName) {
      const err = new Error(persistentRefusal(pe, "wipe profileDir (freshProfile:true)"));
      err.code = "EPERSISTENT";
      throw err;
    }
    if (pe) {
      const who = caller || "unknown caller";
      console.warn(`[chromium-host] PERSISTENT OVERRIDE: "${profileName}" wiped by ${who} at ${new Date().toISOString()} (forceProfileName matched)`);
      notifyOwner(pe.owner,
        `${drillTag(pe)}⚠️ persistent profile "${profileName}" was force-wiped`,
        `${pe.drill ? "*** THIS IS A DRILL — a rehearsal, not a real incident. ***\n\n" : ""}` +
        `chromium-host: profileDir for "${profileName}" was deliberately wiped via forceProfileName by ${who} at ${new Date().toISOString()}.\n\nReset cost you declared: ${pe.resetCost}\n\nIf this wasn't you, the auth state is already gone — begin your re-seed procedure.${WHERE_TO_LOOK}`,
        drillPriority(pe, "critical"));
    }
  }
  if (freshProfile && fs.existsSync(profileDir)) {
    try {
      fs.rmSync(profileDir, { recursive: true, force: true });
    } catch (rmErr) {
      if (rmErr?.code === "EBUSY" || rmErr?.code === "ENOTEMPTY") {
        const aside = `${profileDir}.dead-${Date.now()}`;
        try {
          fs.renameSync(profileDir, aside);
          console.warn(`[chromium-host] rmSync EBUSY (NFS sillyrename?); renamed ${profileDir} → ${aside}`);
        } catch (mvErr) {
          console.error(`[chromium-host] could not clear ${profileDir}: rm=${rmErr.message} rename=${mvErr.message}. Launching with stale profile.`);
        }
      } else {
        throw rmErr;
      }
    }
  }
  if (!fs.existsSync(profileDir)) fs.mkdirSync(profileDir, { recursive: true });
  if (!freshProfile) {
    // Intermediate cleanup tier for persistent-profile launches: wipe
    // extension/SW state that goes stale across launches while preserving
    // Cookies / Login Data / IndexedDB. Required because brokers like
    // ecobee_silent hardcode freshProfile:false to keep Auth0 cookies but
    // need a clean extension-side slate. See wipeStaleExtensionData() for
    // full diagnosis.
    wipeStaleExtensionData(profileDir);
    selfHealProfile(profileDir);
  }
  writeServerSeed(profileDir, serverHint);
  ensureIncognitoGrant(profileDir, EXTENSION_DIR);

  const args = [
    `--user-data-dir=${profileDir}`,
    `--load-extension=${EXTENSION_DIR}`,
    "--no-first-run",
    "--no-default-browser-check",
    "--disable-sync",
    "--disable-features=TranslateUI",
    "--disable-default-apps",
    "--no-sandbox", "--disable-dev-shm-usage",   // we're in a container
  ];
  // ⛔ OPT-IN BY MARKER, AND IT MUST STAY OPT-IN. MEASURED 2026-10-21: the warm
  //   rig's Amazon session, transplanted into a sidecar profile, rendered
  //   "Sign in"; the identical profile launched with this one flag rendered
  //   "Hello, Benjamin". Without it Chrome picks a different password store,
  //   cannot decrypt fixed-key cookies, and DROPS them — the browser looks
  //   merely logged out, which sends you looking at the session instead of at
  //   the launch. That cost an afternoon.
  // ⛔ DO NOT flip this to a default. Every EXISTING sidecar profile's cookies
  //   are sealed with whatever store Chrome picks WITHOUT the flag, so making
  //   it global would make those undecryptable in turn — ha's ecobee-broker
  //   auth among them. Safe only on a profile that arrived already sealed with
  //   the fixed key, which is exactly what the marker asserts.
  if (isPortableProfile(profileDir)) args.push("--password-store=basic");
  // ── Fingerprint floor ───────────────────────────────────────────────────
  // ⛔ WITHOUT THESE THE BROWSER HAS NO WebGL AND NO AUDIO DEVICE, and neither
  // is a subtle tell: `canvas.getContext('webgl')` returning null and
  // `enumerateDevices()` returning [] are things no real desktop browser does.
  //
  // MEASURED 2026-10-23 on this image (Chromium 150.0.7871.181 Alpine), headful
  // on Xvfb, reading the result out of the page title over the devtools HTTP
  // target list:
  //   no flags                            → WEBGL=NULL
  //   --use-angle=gl                      → WEBGL=OK, ANGLE (Mesa, llvmpipe …)
  //   --use-angle=swiftshader             → WEBGL=NULL
  // ⭐ `gl`, NOT `swiftshader`, and that ordering is the whole finding. ANGLE's
  // SwiftShader backend wants a Vulkan window surface (VK_KHR_xcb_surface) that
  // SwiftShader's ICD does not provide, so it works under --headless=new and
  // fails in a real X window; and this image ships no SwiftShader library at
  // all. ANGLE over desktop GL goes to Mesa's llvmpipe instead and needs no
  // Vulkan surface, so it works headful, which is the only mode we run.
  // ⚠️ The renderer string then says llvmpipe, which is itself a
  // software-rasterizer tell. Having WebGL with llvmpipe beats having none;
  // closing that gap means spoofing getParameter, which is independently
  // detectable, so it is deliberately NOT done here.
  //
  // --use-fake-device-for-media-stream: measured 0 → 3 devices
  // (audioinput, videoinput, audiooutput). ⚠️ A page GRANTED mic or camera
  // permission sees "fake" in the labels; an unpermissioned one sees empty
  // labels either way, which is the state a bot-detection probe reads.
  //
  // ⭐ Defaults, not impositions: anything a deployment names in
  // UNIBROWSE_CHROME_EXTRA_ARGS wins, because that is the knob the k8s
  // ConfigMap already uses and silently overriding it would be worse than
  // having no default at all.
  const extraArgsRaw = String(process.env.UNIBROWSE_CHROME_EXTRA_ARGS || "");
  const FINGERPRINT_FLOOR = [
    ["--use-gl=", "--use-gl=angle"],
    ["--use-angle=", "--use-angle=gl"],
    ["--ignore-gpu-blocklist", "--ignore-gpu-blocklist"],
    ["--use-fake-device-for-media-stream", "--use-fake-device-for-media-stream"],
  ];
  if (!headless) {
    for (const [prefix, flag] of FINGERPRINT_FLOOR) {
      if (!extraArgsRaw.includes(prefix)) args.push(flag);
    }
  }

  // ⭐ Further GPU and fingerprint flags belong in deployment config, not in
  // this file: the k8s ConfigMap sets them per deployment.
  // ⛔ Space-separated, and each entry must already be a complete flag. We do
  // not parse or validate them — a flag Chrome rejects says so in its own
  // stderr, whereas a flag we silently "corrected" would not.
  for (const extra of extraArgsRaw.split(/\s+/)) {
    if (extra) args.push(extra);
  }
  if (width && height) args.push(`--window-size=${width},${height}`);
  if (headless) args.push("--headless=new", "--disable-gpu");
  // Scoped proxy egress. Validated here too: this endpoint is reachable
  // independently of mcp-server, so it cannot assume a caller validated.
  let appliedProxy = null, appliedBypass = null;
  if (proxy) {
    appliedProxy = parseProxySpec(proxy);
    appliedBypass = buildProxyBypassList(proxyBypassList, serverHint);
    args.push(`--proxy-server=${appliedProxy}`);
    args.push(`--proxy-bypass-list=${appliedBypass}`);
  }
  args.push(...urls);

  const env = { ...process.env };
  // ⛔ BEFORE the spawn, not after: fontconfig scans once at process start, so a
  // font installed later is invisible to a chromium already running. Awaited on
  // every launch, but the promise is cached, so only the first one pays.
  await ensureFonts();

  let xvfb = null, display = null;
  if (!headless) {
    // Pick a display that is not already taken. The old `:${90+random(100)}`
    // collided in practice (observed 2026-08-01: swap-ben and
    // qf-dash-t014-specs both landed on :109), which puts two chromiums on one
    // Xvfb. Check both our own tracking map and the actual X11 sockets, since
    // instances can outlive a sidecar restart.
    // Sweep orphans first — otherwise their stale X11 sockets still read as
    // "taken" below and the range exhausts even though nothing is using them.
    reapOrphanXvfbs("pre-launch");
    const taken = new Set();
    for (const [, v] of launchedXvfbs) if (v.display) taken.add(v.display);
    for (const [, v] of launchedProcesses) if (v.display) taken.add(v.display);
    try {
      for (const f of fs.readdirSync("/tmp/.X11-unix")) {
        const m = f.match(/^X(\d+)$/);
        if (m) taken.add(`:${m[1]}`);
      }
    } catch {}
    display = null;
    for (let n = 90; n < 190; n++) {
      if (!taken.has(`:${n}`)) { display = `:${n}`; break; }
    }
    if (!display) {
      // Exhausted the range — fall back to the old behaviour rather than
      // refusing to launch, but say so loudly.
      display = `:${90 + Math.floor(Math.random() * 100)}`;
      console.warn(`[chromium-host] no free display in :90-:189 (${taken.size} taken); falling back to random ${display} — collision likely`);
    }
    try {
      // ⚠️ 1280x1024 is a 5:4 resolution essentially no 2026 desktop runs, and
      // `screen.width`/`height` are two of the cheapest values a page can read.
      // 1920x1080 is the single most common desktop size, so it is the default
      // here; UNIBROWSE_XVFB_SCREEN overrides it per deployment.
      // ⛔ Nothing downstream may assume this number: window position and size
      // are read from the X server at use time (the `window` action), precisely
      // so a geometry change here cannot silently move every click.
      xvfb = spawn("Xvfb", [display, "-screen", "0", XVFB_SCREEN, "-nolisten", "tcp"], { detached: true, stdio: "ignore" });
      xvfb.unref();
      const start = Date.now();
      while (Date.now() - start < 1500) {
        if (fs.existsSync(`/tmp/.X11-unix/X${display.slice(1)}`)) break;
        execSync("sleep 0.1");
      }
      env.DISPLAY = display;
      console.log(`[chromium-host] spawned Xvfb ${display} (pid ${xvfb.pid}) for ${profileName}`);
    } catch (e) {
      console.warn(`[chromium-host] Xvfb spawn failed: ${e.message}`);
      xvfb = null;
    }
  }

  const proc = spawn(CHROME_BIN, args, { detached: true, stdio: "ignore", env });
  proc.unref();
  if (!proc.pid) throw new Error("failed to spawn chromium (no pid)");

  // extensionId is filled in later by mcp-server once the newcomer extension
  // registers (POST /processes/:pid/extension). It lives HERE rather than in
  // mcp-server because the whole point of this sidecar is outliving
  // mcp-server restarts — a mapping held over there would vanish on deploy,
  // which is precisely when you need to find an orphan again.
  launchedProcesses.set(proc.pid, { proc, profileName, startedAt: Date.now(), display, extensionId: null });
  proc.once("exit", () => launchedProcesses.delete(proc.pid));
  if (xvfb?.pid) {
    launchedXvfbs.set(xvfb.pid, { proc: xvfb, display, spawnedAt: Date.now() });
    xvfb.once("exit", () => launchedXvfbs.delete(xvfb.pid));
  }
  // ⛔ ECHO THE PROXY. mcp-server refuses the launch if it asked for one and
  // this field does not come back matching — that is the only way a caller can
  // tell "proxied" from "this sidecar predates proxy support and ignored it",
  // which otherwise returns 200 and an unproxied browser on the host's own IP.
  return { pid: proc.pid, display, profileDir, proxy: appliedProxy, proxyBypassList: appliedBypass };
};

/* ---------- Signal handler --------------------------------------------- */
let shuttingDown = false;
const shutdown = (sig) => {
  if (shuttingDown) return;
  shuttingDown = true;
  console.log(`[chromium-host] ${sig} — closing ${launchedProcesses.size} chromium(s)...`);
  for (const [pid, { proc }] of launchedProcesses) { try { proc.kill("SIGTERM"); } catch {} }
  for (const [pid, { proc }] of launchedXvfbs) { try { proc.kill("SIGTERM"); } catch {} }
};
process.once("SIGTERM", () => shutdown("SIGTERM"));
process.once("SIGINT", () => shutdown("SIGINT"));

/* ---------- Destroy one instance (chromium + its paired Xvfb) ---------- */
// ⚠️ PROCESS-ONLY. This never touches profileDir — that is a committed
// property, not an accident. Killing the process costs the owner a cheap
// relaunch onto surviving auth state; deleting the profile costs a full
// credential re-seed. Disk is not what we are reclaiming here; RAM is.
//
// Tears down the PAIRED XVFB too. Without that, a "fix" for the leak merely
// relocates it — the chromium dies, the Xvfb lingers, and a display number
// burns on every cycle.
const destroyInstance = (pid, { reason = "requested" } = {}) => {
  const entry = launchedProcesses.get(pid);
  if (!entry) return { ok: false, error: "not found" };
  const freed = { pid, profileName: entry.profileName, display: entry.display, xvfbPid: null };
  try { entry.proc.kill("SIGTERM"); }
  catch (e) { return { ok: false, error: e.message }; }
  // ⛔ ESCALATE. A chromium whose browser process is hung IGNORES SIGTERM — it is
  // handled on the very thread that is stuck. MEASURED 2026-11-22: civic-fetch and
  // shopify-landed-test (both with wedged extension workers) were "destroyed" here,
  // returned ok, lost their Xvfb, and kept running — their network service went on
  // answering the server's WS pings, so mcp-server listed them connected and the
  // recording reaper timed out on them every tick. The relaunch path (above) already
  // escalated; this one did not.
  setTimeout(() => {
    if (entry.proc.exitCode !== null || entry.proc.signalCode !== null) return;
    console.warn(`[chromium-host] pid=${pid} profile=${entry.profileName} did not exit 5s after SIGTERM; SIGKILL`);
    try { entry.proc.kill("SIGKILL"); }
    catch (e) { console.warn(`[chromium-host] SIGKILL pid=${pid} failed: ${e.message}`); }
  }, 5000).unref?.();
  // Reap the Xvfb bound to this instance's display.
  if (entry.display) {
    for (const [xpid, v] of launchedXvfbs) {
      if (v.display !== entry.display) continue;
      // Don't kill an Xvfb another live chromium is still sharing (possible
      // for instances predating the collision fix above).
      const shared = Array.from(launchedProcesses.entries())
        .some(([p, e2]) => p !== pid && e2.display === entry.display);
      if (shared) { console.warn(`[chromium-host] display ${entry.display} shared; leaving Xvfb ${xpid} up`); break; }
      try { v.proc.kill("SIGTERM"); freed.xvfbPid = xpid; } catch {}
      break;
    }
  }
  console.log(`[chromium-host] destroyed pid=${pid} profile=${entry.profileName} display=${entry.display || "-"} xvfb=${freed.xvfbPid || "-"} reason=${reason}`);
  return { ok: true, freed };
};

/* ---------- Automatic reaper ------------------------------------------- */
// ⚠️ SHIPS IN DRY-RUN. The `persistent` allowlist is consulted by profileName,
// but nothing that is already running was launched with any knowledge of it —
// so on first deploy an enforcing reaper would classify the fleet's most
// important instance (a 10-day-old, dormant-by-design cookie holder) as
// maximally reapable. The exemption and the outage would ship in the same
// release. General form: a guard keyed on metadata only new objects can carry
// is inert for exactly the population that most needs it.
//
// So: run the full logic, log and DM what it WOULD reap, kill nothing, until
// a cycle proves the exemptions actually fire. Flip with REAPER_MODE=enforce.
const REAPER_MODE = process.env.REAPER_MODE || "dryrun";   // dryrun | enforce | off
const REAPER_TTL_MS = parseInt(process.env.REAPER_TTL_MS || `${72 * 3600 * 1000}`, 10);
const REAPER_INTERVAL_MS = parseInt(process.env.REAPER_INTERVAL_MS || `${3600 * 1000}`, 10);

const reaperSweep = () => {
  if (REAPER_MODE === "off") return;
  const now = Date.now();
  const candidates = [];
  for (const [pid, v] of launchedProcesses) {
    const ageMs = now - v.startedAt;
    if (ageMs < REAPER_TTL_MS) continue;
    const pe = persistentEntry(v.profileName);
    if (pe) {
      // Routine correctness — a quiet skip plus a log line. Erroring on this
      // every hour would train everyone to ignore the reaper's output.
      console.log(`[chromium-host] reaper: SKIP ${v.profileName} (pid ${pid}, ${(ageMs/3.6e6).toFixed(1)}h) — rule=persistent owner=${pe.owner}${pe._failSafe ? " [FAIL-SAFE: allowlist unreadable]" : ""}`);
      continue;
    }
    candidates.push({ pid, profileName: v.profileName, ageH: +(ageMs / 3.6e6).toFixed(1) });
  }
  if (!candidates.length) { console.log(`[chromium-host] reaper (${REAPER_MODE}): nothing over ${(REAPER_TTL_MS/3.6e6).toFixed(0)}h`); return; }

  const list = candidates.map((c) => `${c.profileName} (pid ${c.pid}, ${c.ageH}h)`).join(", ");
  if (REAPER_MODE === "dryrun") {
    console.log(`[chromium-host] reaper DRY-RUN — WOULD reap ${candidates.length}: ${list}`);
    return;
  }
  for (const c of candidates) {
    const r = destroyInstance(c.pid, { reason: `reaper age>${(REAPER_TTL_MS/3.6e6).toFixed(0)}h` });
    console.log(`[chromium-host] reaper: REAPED ${c.profileName} (pid ${c.pid}, ${c.ageH}h) rule=age ok=${r.ok}`);
  }
};
setInterval(reaperSweep, REAPER_INTERVAL_MS).unref?.();

/* ---------- HTTP server ------------------------------------------------ */
// ── HUMAN MODE: OS-LEVEL INPUT ──────────────────────────────────────────────
//
// Ben, #unibrowse 2026-10-23: "the key is we really need it to not be in the
// browser that it gets solved it needs to be mouse and keyboard automation
// that's made to look realistic", and then "in human mode the unibrowse
// combination extension/ui-eye app should prevent scripted manipulation to
// fill out things and force the agents to do human like movements".
//
// ⛔ WHY THE SIDECAR AND NOT mcp-server: xdotool and the Xvfb displays are
// HERE. mcp-server runs in a container on server4 with no docker socket and no
// python3, so it cannot reach either. It sends intent ("click this point on
// :96"); this builds the gesture and runs it.
//
// ⭐ The whole gesture is ONE xdotool invocation, so a 120-step path costs one
// spawn rather than 120. Typing is the exception — `xdotool type` swallows the
// rest of an argv chain, so humanmotion.typeRuns returns separate invocations.
//
// ⚠️ NOTHING HERE GOES THROUGH A SHELL. Every argument is a separate argv
// element, and `display` is matched against /^:\d{1,3}$/ before use, because
// this endpoint takes a string from another host and hands it to a process.
import * as humanmotion from "./humanmotion.js";
import { execFile } from "node:child_process";

const XDO_TIMEOUT_MS = 120_000;

// ⚠️ Validated rather than trusted: a malformed geometry makes Xvfb exit at
// once, and the symptom is every launch failing to find a display — which reads
// as a sidecar fault, not as a typo in an env var.
const XVFB_SCREEN = (() => {
  const want = String(process.env.UNIBROWSE_XVFB_SCREEN || "1920x1080x24");
  if (!/^\d{3,5}x\d{3,5}x(16|24|30)$/.test(want)) {
    console.warn(`[chromium-host] UNIBROWSE_XVFB_SCREEN=${want} is not WxHxD — using 1920x1080x24`);
    return "1920x1080x24";
  }
  return want;
})();

// ⛔ THE IMAGE SHIPS ONE USABLE FONT FAMILY. Measured 2026-10-23 by width
// comparison in a sidecar page (fonts.check() is useless here — it returns true
// for families that are absent): of 42 common Windows, macOS and Linux families,
// exactly ONE was present, FreeSans. A real desktop browser exposes dozens, and
// the installed set is a standard fingerprinting signal, so "one" identifies the
// container as well as a label would.
// ⚠️ Same constraint as xdotool: the image cannot be rebuilt (its Dockerfile pins
// a chromium alpine no longer serves), so the sidecar installs these at boot.
// ⛔ MUST COMPLETE BEFORE CHROMIUM STARTS — fontconfig scans at process start, so
// a font installed after launch is invisible to that browser.
// ⛔ TWO IMAGES, TWO PACKAGE MANAGERS, AND THE SECOND ONE FAILED SILENTLY TO
// EVERYONE NOT READING ITS LOG. This file is bind-mounted into BOTH sidecars —
// alpine/chromium-150 and Debian/Chrome-for-Testing-155 — so every self-heal
// here that shelled out to `apk` simply did not happen on the second one.
// Measured 2026-10-23 17:21 on the Chrome sidecar's first launch:
//   [chromium-host] 1/3 desktop font families present — installing a desktop set
//   [chromium-host] font install FAILED: spawn apk ENOENT
// It then ran with FIVE font families, which is the fingerprint tell the whole
// font floor exists to remove, on the image we had just stood up to be the
// more realistic of the two.
//
// ⭐ The package NAMES differ too, not just the command, so a generic "install
// these" wrapper over one list would fail on the other distro — hence a map.
const PKGS = {
  apk: {
    fonts: ["ttf-dejavu", "ttf-liberation", "font-noto", "font-noto-cjk", "ttf-freefont"],
    xdotool: ["xdotool"],
  },
  apt: {
    fonts: ["fonts-dejavu-core", "fonts-liberation", "fonts-noto-core", "fonts-noto-cjk"],
    xdotool: ["xdotool"],
  },
};

/** Which package manager this image has. Cached — it cannot change under us. */
let pkgMgr;
function packageManager() {
  if (pkgMgr !== undefined) return pkgMgr;
  for (const m of ["apk", "apt-get"]) {
    try { execSync(`command -v ${m}`, { stdio: "ignore" }); pkgMgr = m === "apk" ? "apk" : "apt"; return pkgMgr; }
    catch { /* next */ }
  }
  pkgMgr = null;
  return pkgMgr;
}

/**
 * Install packages by role, on whichever distro this is.
 * ⚠️ Resolves with an ERROR STRING rather than throwing: every caller is a boot
 * self-heal whose job is to log and carry on, and a throw here would take the
 * sidecar down over a missing font.
 */
function pkgInstall(role) {
  return new Promise((resolve) => {
    const mgr = packageManager();
    if (!mgr) return resolve("no supported package manager (neither apk nor apt-get)");
    const names = PKGS[mgr][role];
    if (!names?.length) return resolve(`no ${role} packages defined for ${mgr}`);
    const cmd = mgr === "apk"
      ? ["apk", ["add", "--no-cache", ...names]]
      // ⚠️ DEBIAN_FRONTEND and -y or apt-get waits on a prompt no one can answer
      // and the 300s timeout kills it, which reads as a network failure.
      : ["sh", ["-c", `DEBIAN_FRONTEND=noninteractive apt-get update -qq && ` +
                      `DEBIAN_FRONTEND=noninteractive apt-get install -y -qq --no-install-recommends ${names.join(" ")}`]];
    execFile(cmd[0], cmd[1], { timeout: 300_000 }, (err, _o, se) => {
      resolve(err ? `${mgr}: ${String(se || err.message).trim().slice(0, 300)}` : null);
    });
  });
}
let fontsReady = null;
function ensureFonts() {
  if (fontsReady) return fontsReady;
  fontsReady = new Promise((resolve) => {
    // ⛔ COUNT FAMILIES, NOT FILES. The image ships 33 font FILES and exactly one
    // family a page can select (FreeSans), so a file-count threshold reports a
    // healthy font set and installs nothing — measured 2026-10-23, and the first
    // version of this check did precisely that. Ask for the families instead.
    const probe = "fc-list : family 2>/dev/null | tr ',' '\\n' | " +
                  "grep -icE '^(dejavu sans|liberation sans|noto sans)$'";
    execFile("sh", ["-c", probe], (err, out) => {
      const have = parseInt(String(out || "0").trim(), 10) || 0;
      if (!err && have >= 3) return resolve(have);
      console.warn(`[chromium-host] ${have}/3 desktop font families present — installing a desktop set (${packageManager() || "no package manager"})`);
      pkgInstall("fonts").then((e2) => {
        if (e2) {
          console.error(`[chromium-host] font install FAILED: ${e2}`);
          return resolve(have);
        }
        execFile("sh", ["-c", "fc-cache -f >/dev/null 2>&1; " + probe], (_e3, out3) => {
          const now = parseInt(String(out3 || "0").trim(), 10) || 0;
          console.log(`[chromium-host] fonts installed: ${have} -> ${now}/3 desktop families`);
          resolve(now);
        });
      });
    });
  });
  return fontsReady;
}

// ⛔ xdotool IS NOT IN THE IMAGE, and a container recreate therefore DELETES it.
// Measured 2026-10-23, the hard way: it had been `apk add`ed into the running
// container at some point, every OS-level input path silently depended on that,
// and the first recreate took it out. The image cannot be rebuilt to fix this —
// its Dockerfile pins a chromium version alpine no longer serves — so the
// sidecar installs it itself at boot and says so in the log.
let xdotoolReady = null;
function ensureXdotool() {
  if (xdotoolReady) return xdotoolReady;
  xdotoolReady = new Promise((resolve) => {
    execFile("sh", ["-c", "command -v xdotool"], (err) => {
      if (!err) return resolve(true);
      console.warn(`[chromium-host] xdotool missing (not in the image) — installing (${packageManager() || "no package manager"})`);
      pkgInstall("xdotool").then((e2) => {
        if (e2) {
          console.error(`[chromium-host] xdotool install FAILED: ${e2}`);
          return resolve(false);
        }
        console.log("[chromium-host] xdotool installed");
        resolve(true);
      });
    });
  });
  return xdotoolReady;
}

const xdotool = (display, args) => new Promise((resolve, reject) => {
  execFile("xdotool", args, { env: { ...process.env, DISPLAY: display }, timeout: XDO_TIMEOUT_MS },
    (err, stdout, stderr) => {
      if (err) return reject(new Error(`xdotool ${args[0]}: ${String(stderr || err.message).trim()}`));
      resolve(String(stdout).trim());
    });
});

async function mouseAt(display) {
  const out = await xdotool(display, ["getmouselocation", "--shell"]);
  const d = Object.fromEntries(out.split("\n").filter((l) => l.includes("=")).map((l) => l.split("=")));
  return { x: parseInt(d.X, 10), y: parseInt(d.Y, 10) };
}

async function humanInput(body) {
  const { display, action } = body || {};
  if (!/^:\d{1,3}$/.test(String(display || ""))) {
    return { ok: false, error: `display must look like ":96", got ${JSON.stringify(display)}` };
  }
  if (!(await ensureXdotool())) {
    return { ok: false, error: "xdotool is not available in the sidecar and could not be installed — OS-level input is impossible until it is" };
  }
  const rng = new humanmotion.Rng(body.seed);
  const opts = { rng, targetWidth: body.width, button: body.button };

  try {
    switch (action) {
      case "where":
        return { ok: true, ...(await mouseAt(display)) };

      // ⭐ THE X SERVER IS THE AUTHORITY ON WINDOW POSITION, NOT THE PAGE.
      // Measured 2026-10-23: a sidecar chromium reports outerWidth/outerHeight
      // as 0 and screenX/screenY as 0, so the usual
      // `screenX + (outerWidth-innerWidth)/2` gives a NEGATIVE origin and every
      // click lands off the display. Nothing errors — xdotool clamps to 0 and
      // reports success. This returns the real geometry instead.
      case "window": {
        // ⛔ NOT `getactivewindow`. Xvfb runs with no window manager, so
        // _NET_ACTIVE_WINDOW does not exist and xdotool aborts with
        // "your windowmanager claims not to support _NET_ACTIVE_WINDOW"
        // (measured 2026-10-23). Search by class instead. One chromium per
        // display is the sidecar's arrangement, so the first match is the one.
        const found = (await xdotool(display, ["search", "--onlyvisible", "--class", "chrom"]))
          .split("\n").map((l) => l.trim()).filter(Boolean);
        if (!found.length) return { ok: false, error: `no visible chromium window on ${display}` };
        const out = await xdotool(display, ["getwindowgeometry", "--shell", found[0]]);
        const d = Object.fromEntries(out.split("\n").filter((l) => l.includes("=")).map((l) => l.split("=")));
        return {
          ok: true,
          windowId: d.WINDOW ? parseInt(d.WINDOW, 10) : null,
          windowsOnDisplay: found.length,
          x: parseInt(d.X, 10), y: parseInt(d.Y, 10),
          width: parseInt(d.WIDTH, 10), height: parseInt(d.HEIGHT, 10),
        };
      }

      case "move":
      case "hover": {
        const from = await mouseAt(display);
        await xdotool(display, humanmotion.moveChain(from.x, from.y, body.x, body.y, opts));
        return { ok: true, ...(await mouseAt(display)), from };
      }

      case "click": {
        const from = await mouseAt(display);
        await xdotool(display, humanmotion.clickChain(from.x, from.y, body.x, body.y, opts));
        return { ok: true, ...(await mouseAt(display)), from };
      }

      // Ben, #unibrowse 2026-10-23: "human-like scrolling which sometimes
      // involves scrolling with the arrow keys sometimes scroll with the scroll
      // wheel ... different speeds of scrolling and hesitancy and sometimes
      // over scrolling and going back". `plan: false` falls back to plain
      // wheel bursts for a caller that needs an exact amount — an arrow key
      // scrolls the FOCUSED scroller, which is not always the one under the
      // pointer.
      // Ben, #unibrowse 2026-10-23: "also need human-like dragging". Press,
      // pause, carry, hold, release — slower and steadier than a free move,
      // and with no settle jitter at the end, because jittering around a drop
      // target is how a thing lands on the wrong row.
      case "drag": {
        const from = (body.fromX != null && body.fromY != null)
          ? { x: body.fromX, y: body.fromY }
          : await mouseAt(display);
        // Travel to the grab point first, as a hand does — a drag that begins
        // with the pointer teleporting onto the handle is not a drag.
        if (from.x !== (await mouseAt(display)).x || from.y !== (await mouseAt(display)).y) {
          await xdotool(display, humanmotion.moveChain((await mouseAt(display)).x, (await mouseAt(display)).y, from.x, from.y, opts));
        }
        await xdotool(display, humanmotion.dragChain(from.x, from.y, body.x, body.y, opts));
        return { ok: true, ...(await mouseAt(display)), from };
      }

      case "scroll": {
        const notches = body.notches ?? -3;
        if (body.plan === false) {
          await xdotool(display, humanmotion.scrollChain(notches, opts));
          return { ok: true, notches, via: "wheel-only" };
        }
        const plan = humanmotion.scrollPlan(notches, null, rng);
        const counts = { wheel: 0, key: 0, pause: 0 };
        for (const step of plan) {
          counts[step.op]++;
          if (step.op === "wheel") {
            const button = step.notches > 0 ? "4" : "5";
            const chain = [];
            for (let i = 0; i < Math.abs(step.notches); i++) {
              chain.push("click", button, "sleep", rng.uniform(0.012, 0.035).toFixed(3));
            }
            await xdotool(display, chain);
          } else if (step.op === "key") {
            const chain = [];
            for (let i = 0; i < step.repeat; i++) {
              chain.push("key", "--clearmodifiers", step.key,
                "sleep", rng.uniform(0.03, 0.09).toFixed(3));
            }
            await xdotool(display, chain);
          }
          await new Promise((r) => setTimeout(r, step.delay * 1000));
        }
        return { ok: true, notches, via: "mixed", ...counts };
      }

      // ⛔ `sensitive: true` types cleanly — no typos. Pass it for a password,
      // a card number, an amount or a quantity: a corrected typo is a real
      // wrong character for as long as it exists.
      case "type": {
        const text = String(body.text ?? "");
        const program = humanmotion.typeProgram(text, null, rng, !!body.sensitive);
        let typos = 0;
        for (const step of program) {
          await new Promise((r) => setTimeout(r, step.delay * 1000));
          if (step.op === "backspace") {
            typos++;
            await xdotool(display, ["key", "--clearmodifiers", "BackSpace"]);
          } else {
            // ⛔ One xdotool call per character. `type` cannot be chained with
            // sleeps — it swallows the rest of the argv chain (measured
            // 2026-10-23, the literal chain text landed in the field) — and the
            // program's whole point is that the gaps are not uniform.
            await xdotool(display, ["type", "--clearmodifiers", "--delay", "0", "--", step.char]);
          }
        }
        return { ok: true, chars: text.length, keystrokes: program.length,
                 corrections: typos, sensitive: !!body.sensitive };
      }

      case "key": {
        const chain = [];
        for (let i = 0; i < (body.repeat || 1); i++) {
          chain.push("key", "--clearmodifiers", String(body.key),
            "sleep", rng.uniform(0.05, 0.14).toFixed(3));
        }
        await xdotool(display, chain);
        return { ok: true, key: body.key, repeat: body.repeat || 1 };
      }

      default:
        return { ok: false, error: `unknown action ${JSON.stringify(action)} — one of where/move/hover/click/scroll/type/key` };
    }
  } catch (e) {
    return { ok: false, error: String(e.message || e) };
  }
}

const readBody = (req) => new Promise((resolve, reject) => {
  let buf = "";
  req.on("data", (c) => buf += c);
  req.on("end", () => resolve(buf));
  req.on("error", reject);
});
const send = (res, status, body) => {
  res.writeHead(status, { "Content-Type": "application/json" });
  res.end(JSON.stringify(body));
};

const server = http.createServer(async (req, res) => {
  try {
    if (req.method === "GET" && req.url === "/health") {
      return send(res, 200, { ok: true, running: launchedProcesses.size });
    }
    if (req.method === "GET" && req.url === "/processes") {
      const list = Array.from(launchedProcesses.entries()).map(([pid, v]) => ({
        pid, profileName: v.profileName, startedAt: v.startedAt, display: v.display,
        extensionId: v.extensionId || null, persistent: !!persistentEntry(v.profileName),
        alive: !v.proc.killed,
      }));
      return send(res, 200, { processes: list });
    }
    const extMatch = req.method === "POST" && (req.url || "").match(/^\/processes\/(\d+)\/extension$/);
    if (extMatch) {
      const pid = parseInt(extMatch[1], 10);
      const entry = launchedProcesses.get(pid);
      if (!entry) return send(res, 404, { error: "not found" });
      const body = JSON.parse(await readBody(req) || "{}");
      if (!body.extensionId) return send(res, 400, { error: "extensionId required" });
      entry.extensionId = body.extensionId;
      console.log(`[chromium-host] pid=${pid} profile=${entry.profileName} ← extensionId=${body.extensionId}`);
      return send(res, 200, { ok: true });
    }
    if (req.method === "POST" && req.url === "/launch") {
      const body = JSON.parse(await readBody(req) || "{}");
      const loop = detectRelaunchLoop(body.profileName);
      if (loop) return send(res, 429, loop);
      const result = await launchChromium(body);
      return send(res, 200, result);
    }
    // NOTE: parse the URL rather than regexing req.url directly — the override
    // arrives as a query param, which the old `^/processes/(\d+)$` anchor
    // would have silently failed to match.
    const parsed = new URL(req.url || "/", "http://localhost");
    const delMatch = req.method === "DELETE" && parsed.pathname.match(/^\/processes\/(\d+)$/);
    if (delMatch) {
      const pid = parseInt(delMatch[1], 10);
      const entry = launchedProcesses.get(pid);
      if (!entry) return send(res, 404, { error: "not found" });
      // An EXPLICIT destroy against a persistent profile is a loud refusal —
      // as opposed to the automatic reaper, which skips quietly. Automatic =
      // routine correctness; deliberate = must be acknowledged.
      const pe = persistentEntry(entry.profileName);
      const force = parsed.searchParams.get("forceProfileName");
      const caller = parsed.searchParams.get("caller") || "unknown caller";
      if (pe && force !== entry.profileName) {
        return send(res, 409, {
          error: "EPERSISTENT",
          profileName: entry.profileName,
          owner: pe.owner,
          message: persistentRefusal(pe, `destroy pid ${pid}`),
        });
      }
      if (pe) {
        console.warn(`[chromium-host] PERSISTENT OVERRIDE: destroying "${entry.profileName}" pid=${pid} by ${caller} at ${new Date().toISOString()}`);
        notifyOwner(pe.owner,
          `${drillTag(pe)}persistent profile "${entry.profileName}" was force-destroyed`,
          `${pe.drill ? "*** THIS IS A DRILL — a rehearsal, not a real incident. ***\n\n" : ""}` +
          `chromium-host: the chromium for "${entry.profileName}" (pid ${pid}) was deliberately destroyed via forceProfileName by ${caller} at ${new Date().toISOString()}.\n\nThis is PROCESS-ONLY — profileDir was NOT touched, so your auth state survives and a relaunch with freshProfile:false should self-heal.${WHERE_TO_LOOK}`,
          drillPriority(pe, "warning"));
      }
      const r = destroyInstance(pid, { reason: pe ? `explicit override by ${caller}` : `explicit request by ${caller}` });
      return r.ok ? send(res, 200, { ok: true, freed: r.freed }) : send(res, 500, { error: r.error });
    }
    if (req.method === "GET" && parsed.pathname === "/reaper") {
      // Visibility for the break-test: what the reaper currently thinks,
      // without waiting an hour for a sweep.
      const now = Date.now();
      const rows = Array.from(launchedProcesses.entries()).map(([pid, v]) => {
        const pe = persistentEntry(v.profileName);
        const ageH = +((now - v.startedAt) / 3.6e6).toFixed(1);
        return {
          pid, profileName: v.profileName, ageH,
          persistent: !!pe, owner: pe?.owner || null,
          wouldReap: !pe && (now - v.startedAt) >= REAPER_TTL_MS,
        };
      });
      return send(res, 200, {
        mode: REAPER_MODE, ttlHours: +(REAPER_TTL_MS / 3.6e6).toFixed(1),
        allowlistReadable: loadPersistent() !== null,
        instances: rows,
      });
    }
    if (req.method === "POST" && req.url === "/input") {
      const body = JSON.parse(await readBody(req) || "{}");
      const r = await humanInput(body);
      return send(res, r.ok ? 200 : 400, r);
    }
    send(res, 404, { error: "no route", method: req.method, url: req.url });
  } catch (e) {
    // A policy refusal is not a server fault. Without this the launch guard
    // returned 500, which is indistinguishable from "the sidecar broke" — so
    // a caller couldn't tell a deliberate refusal from an outage, and would
    // reasonably retry it. 409 matches the DELETE refusal path.
    if (e?.code === "EPERSISTENT") {
      console.warn(`[chromium-host] refused (EPERSISTENT): ${String(e.message).split("\n")[0]}`);
      return send(res, 409, { error: "EPERSISTENT", message: e.message });
    }
    console.error(`[chromium-host] handler error:`, e);
    send(res, 500, { error: e.message });
  }
});

runStartupCleanup();
server.listen(PORT, () => console.log(`[chromium-host] listening on :${PORT}, profiles=${PROFILES_DIR}, extension=${EXTENSION_DIR}`));

/* ---------- Autostart, for environments nothing can reach into ----------
 * ⭐ WHY THIS EXISTS. In compose, mcp-server POSTs /launch into this sidecar
 * over the docker network, so a browser only ever starts because something
 * outside asked. That makes the sidecar INBOUND-dependent, and it is easy to
 * miss because the chromium it spawns then dials OUT — so the data path looks
 * outbound while the control path is not.
 *
 * ⛔ MEASURED CONSEQUENCE, caught 2026-10-13 while writing k8s/chromium-sidecar.yaml:
 * a pod on the barn cluster (192.168.0.x) cannot be POSTed to from office
 * (192.168.1.x) without a Service plus a NodePort plus a route back across the
 * router. I had already told `cluster` and Ben that "nothing has to reach INTO
 * the pod" — that was wrong for the control path.
 *
 * ⇒ With these two variables set, the sidecar launches its own browser at
 * startup and the pod becomes genuinely outbound-only: no Service, no
 * NodePort, no inbound rule. /launch still works for anyone who can reach it.
 *
 *   UNIBROWSE_AUTOLAUNCH_PROFILE   profile name to launch (e.g. "pod-0")
 *   UNIBROWSE_SERVER_URL           serverHint, e.g. "ws://192.168.1.199:9010/ws"
 *   UNIBROWSE_AUTOLAUNCH_URL       optional extra URL after the seed page
 *
 * ⛔⛔ THE SEED URL IS THE WHOLE MECHANISM, AND `serverHint` IS NOT.
 * Caught 2026-10-13 by grepping for a reader of managed-server.json and
 * finding none: `writeServerSeed()` writes <profileDir>/managed-server.json
 * and NOTHING in this repo ever reads it — not src/, not extension/. What
 * actually tells the extension where to dial is the bootstrap page
 * `<http>/__unibrowse_seed?ws=…&http=…&eid=…`, served by mcp-server and
 * handled by extension/unibrowse-seed.js at document_start, which writes
 * chrome.storage.local before background.js's resolveServerConfig() probes.
 * src/tools/chrome-launcher.ts:246 prepends it — so every launch that comes
 * through POST /launch gets it, and a launch that calls launchChromium()
 * DIRECTLY, as this autostart does, does not.
 *
 * ⛔ Two consequences if the seed is missing, neither of which looks like
 * this bug from the outside:
 *   1. resolveServerConfig() finds no stored config and defaults to
 *      localhost:9010 — i.e. the sidecar's OWN container. The pod runs, the
 *      browser runs, and no extension ever registers with mcp-server.
 *   2. No `eid` ⇒ no stable identity. wipeStaleExtensionData() runs on EVERY
 *      persistent-profile launch and removes Local Extension Settings, which
 *      is exactly where __unibrowseExtensionId lives ⇒ a NEW extension id on
 *      every pod restart. That is the fault that produced 1,329 distinct ids
 *      in 26h on ha's ecobee-broker, and it is an external-contract event
 *      (other seats match on extension ids and on how many exist).
 * ⇒ The PVC alone does NOT make the id survive. The PVC plus the `eid` seed
 *   does, because the identity file is a sibling of Default/ and the wipe
 *   cannot reach it.
 *
 * ⚠️ freshProfile is FALSE here, deliberately and non-negotiably. The whole
 * point of the per-replica PVC is that the profile — and therefore the stable
 * extension id — survives a restart. A fresh launch on every pod start would
 * delete the profile dir and re-mint the id on every reschedule, which is an
 * external-contract event other seats match on.
 */
const AUTOLAUNCH_PROFILE = process.env.UNIBROWSE_AUTOLAUNCH_PROFILE || "";
const AUTOLAUNCH_SERVER  = process.env.UNIBROWSE_SERVER_URL || "";
const AUTOLAUNCH_URL     = process.env.UNIBROWSE_AUTOLAUNCH_URL || "";

// ⚠️ MUST STAY BYTE-COMPATIBLE WITH stableExtensionIdFor() in
// src/tools/chrome-launcher.ts:40 — same directory, same filename flattening,
// same JSON shape, same `ext_<uuid>` format. The two paths share one profiles
// dir, so if they disagree the same profile gets two identities and the
// mismatch only shows up as a duplicate registration days later.
const stableExtensionIdForProfile = (profileName) => {
  if (!profileName) return null;
  const key = String(profileName).replace(/[^A-Za-z0-9._-]/g, "_");
  const file = path.join(PROFILES_DIR, ".unibrowse-identities", `${key}.json`);
  try {
    if (fs.existsSync(file)) {
      const parsed = JSON.parse(fs.readFileSync(file, "utf8"));
      if (parsed?.extensionId) return String(parsed.extensionId);
    }
  } catch { /* corrupt → re-mint below */ }
  try {
    const id = `ext_${crypto.randomUUID()}`;
    fs.mkdirSync(path.dirname(file), { recursive: true });
    fs.writeFileSync(file, JSON.stringify(
      { extensionId: id, profileName, mintedAt: new Date().toISOString() }, null, 2));
    console.log(`[chromium-host] minted stable extensionId ${id} for profile ${profileName} (${file})`);
    return id;
  } catch (e) {
    // Not fatal: the browser still comes up and still registers, it just
    // mints a fresh id each restart. Say so, because that is the expensive
    // failure and it is otherwise silent.
    console.warn(`[chromium-host] ⚠️ could not persist a stable extensionId (${file}): ${e.message} — this profile will get a NEW id on every restart`);
    return null;
  }
};

// ws://host:9010/ws → http://host:9010, which is where /__unibrowse_seed lives.
const seedBootstrapUrl = (wsHint, profileName) => {
  const httpHint = String(wsHint).replace(/^ws/, "http").replace(/\/ws$/, "");
  const eid = stableExtensionIdForProfile(profileName);
  return `${httpHint}/__unibrowse_seed?ws=${encodeURIComponent(wsHint)}&http=${encodeURIComponent(httpHint)}`
    + (eid ? `&eid=${encodeURIComponent(eid)}` : "");
};

if (AUTOLAUNCH_PROFILE) {
  if (!AUTOLAUNCH_SERVER) {
    // ⛔ Fail LOUD rather than launching a browser that cannot find its
    // server. With no server URL there is no seed page to build, so the
    // extension defaults to localhost:9010 inside this container — which
    // presents upstream as "the pod is running but no extension ever
    // registered", the least diagnosable shape there is.
    console.error("[chromium-host] ⛔ UNIBROWSE_AUTOLAUNCH_PROFILE is set but UNIBROWSE_SERVER_URL is not. Refusing to autolaunch a browser with no server to dial.");
  } else {
    setTimeout(() => {
      const seedUrl = seedBootstrapUrl(AUTOLAUNCH_SERVER, AUTOLAUNCH_PROFILE);
      // The seed goes FIRST and on the command line, so its content script
      // runs at document_start before the background worker auto-connects.
      const urls = AUTOLAUNCH_URL ? [seedUrl, AUTOLAUNCH_URL] : [seedUrl];
      console.log(`[chromium-host] autolaunching profile=${AUTOLAUNCH_PROFILE} server=${AUTOLAUNCH_SERVER} seed=${seedUrl}`);
      launchChromium({
        profileName: AUTOLAUNCH_PROFILE,
        serverHint: AUTOLAUNCH_SERVER,
        urls,
        freshProfile: false,
      }).then(
        (r) => console.log(`[chromium-host] autolaunch ok: pid=${r?.pid} display=${r?.display} ext=${r?.extensionId || "pending"}`),
        (e) => console.error(`[chromium-host] autolaunch FAILED: ${e?.message || e}`),
      );
    }, 1000);
  }
}
