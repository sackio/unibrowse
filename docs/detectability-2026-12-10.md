# Drover detectability: what marks it as automated, and the hardening plan

2026-12-10. A read-and-reason analysis. No browser was launched against any site for this
report. Evidence is tagged **measured** when it comes from the unibrowse seat's 2026-12-10
readings, a host command run on office for this report, or an earlier measurement recorded
in code comments. It is tagged **inferred** when it is read from code or from public sources
and has not been observed on drover. Each inferred item names the single check that would
settle it.

Scope: a general hardening plan for all sites, as Ben asked. This is not an Amazon plan.
Vendor-specific notes appear only as published background.

## The question this answers

The measured pattern is:

- The same account in desktop Chrome on office, from the same house IP, with a real GPU
  and a real user, is not walled.
- Signed-out drover is not walled.
- Signed-in drover is walled.

So the IP is not the cause, and drover's per-request automation signals are not enough
to trip a wall alone. What differs is the **device the account sees**. The account's
history shows a desktop with a GTX 660. Drover presents a software-rendered, oddly
shaped, input-quirky device that may also change from host to host. Account-risk engines
score a session against the account's known devices, and they set the bar much higher
than for an anonymous visitor. This is **inferred**, and it is the usual design of these
engines (see Fingerprint.com's new-device detection; Castle's write-ups below).

Two consequences follow, and they shape the ranking:

1. **Device plausibility and continuity matter more than any single CDP trick.** The top
   items are the ones that make drover look like a different and lesser machine on every
   visit.
2. **Drover already closes the classic automation markers.** `Runtime.enable` and
   `Console.enable` are never sent, branded Chrome gives a real TLS and HTTP/2
   fingerprint, `navigator.webdriver` is false, and input is OS-level XTEST rather than
   CDP `Input.dispatch*`. What remains is quieter, so it is ranked below the device
   items.

## Ranked list

| # | Tell | Drover shows it? | Fix cost |
|---|---|---|---|
| 1 | Software WebGL and canvas (llvmpipe) | yes, measured | medium-high (host install + display rework) |
| 2 | Profile fingerprint drifts across hosts; claimed CPUs vs real CPUs | yes, inferred from code | low |
| 3 | Window and screen geometry of a bare Xvfb with no WM | yes, measured (partly) | low-medium |
| 4 | Keystrokes with zero hold time; text with no keys | yes, inferred from code | low |
| 5 | Pointer calibration pattern on every page | yes, inferred from code | low |
| 6 | Page-visible side effects of the driver (injected style, scripted scroll and focus, instant dialogs, main-world eval) | yes, from code | low |
| 7 | Navigation shape (Page.navigate with a forged Referer, no click) | yes, from code | low-medium |
| 8 | Possible "unsupported command-line flag" infobar | unknown, inferred | trivial to check |
| 9 | Thin font set | yes, from Dockerfile | low |
| 10 | Media devices, speech voices, audio input | yes, partly measured earlier | low |
| 11 | Residual CDP domains (Page, Network, Emulation focus/geo, screencast) | yes, from code | low |
| 12 | Egress: VPN or datacenter exits | only on `us-vpn` and `pinned` egress | policy only |
| 13 | TLS / HTTP2 / headers / locale / timezone | no (coherent) | none |

---

### 1. Software WebGL and canvas: llvmpipe under Xvfb

**(a) What it is.** `WEBGL_debug_renderer_info` exposes the unmasked renderer string.
`ANGLE (Mesa/X.org, llvmpipe (LLVM 15.0.6 256 bits))` names a CPU rasterizer that no
consumer desktop with a GPU reports. The same software path also shapes the **canvas 2D
and WebGL pixel hashes**, the list of WebGL extensions and parameters (max texture size,
precision formats), WebGL and canvas **timing** (llvmpipe on a 1-CPU cap is slow), and
WebGPU adapter availability. Vendors cross-check the renderer against the UA, the canvas
hash, and the hardware claims. A software renderer on a machine that claims 6 cores and
32 GB is a "VM or headless" red pill.

**(b) Status: present, measured.** The renderer string was measured on 2026-12-10. The
code makes it deliberate: `drover/worker/drover_worker.py:47-66` sets
`EXTRA = --use-gl=angle --use-angle=gl-egl --ignore-gpu-blocklist --disable-gpu-compositing`.
The Dockerfile installs only `libegl1 libvulkan1` and Mesa from Debian
(`drover/worker/Dockerfile:16-20`). `drover/flows/live.py:87-88` passes no GPU device. A
code comment records that the 80-site panel scored llvmpipe 53/80 against SwiftShader
50/80, "within noise." So moving between software renderers never mattered. Moving to
real hardware has not been tried.

**Host facts, measured on office for this report:**
- 2× NVIDIA GeForce GTX 660, driver 470.256.02. Loaded modules are `nvidia`,
  `nvidia_drm`, `nvidia_modeset` and `nvidia_uvm`. `nouveau` is not loaded.
- `/dev/nvidia0`, `/dev/nvidia1`, `/dev/nvidiactl`, `/dev/nvidia-modeset` and
  `/dev/nvidia-uvm` are present. `/dev/dri/card1`, `card2`, `renderD128` and
  `renderD129` are present, owned by `nvidia_drm`.
- **No nvidia-container-toolkit.** `which nvidia-container-runtime nvidia-ctk` finds
  nothing, and `docker info` lists runtimes `io.containerd.runc.v2 runc` only.
- Host userspace has `libnvidia-gl-470`, the EGL vendor file `10_nvidia.json`, and the
  Vulkan ICD `nvidia_icd.json`.

**(c) Fix.**

*Mounting `/dev/dri` into the container with Mesa does not work here.* The render nodes
belong to the proprietary `nvidia_drm`. Mesa has no driver for them, because its NVIDIA
driver is nouveau, which needs the nouveau kernel module, and the nvidia module holds
the cards. Mesa would fall back to llvmpipe, and nothing would change. The only Mesa
path onto this hardware is **Zink** (GL on the NVIDIA Vulkan ICD). That yields a
`zink (NVIDIA GeForce GTX 660)` renderer string, which no real desktop shows. Do not use
it.

*The 470 driver can give a container hardware GL.* The userspace libraries inside the
container must exactly match 470.256.02, and the container needs `/dev/nvidia*`. There
are three ways to get there, best first:

1. **Replace Xvfb with a headless Xorg on the NVIDIA driver.** This is the
   recommended route. Run `Xorg` with `nvidia_drv.so` 470.256.02 and a virtual screen:
   `Option "AllowEmptyInitialConfiguration"`, `Option "ConnectedMonitor" "DFP-0"`, and a
   `CustomEDID` for 1920x1080. Chrome then gets GLX and EGL-on-X11 through the real
   driver. Its renderer reads as a desktop's,
   `ANGLE (NVIDIA Corporation, NVIDIA GeForce GTX 660/PCIe/SSE2, OpenGL 4.5.0 NVIDIA 470.256.02)`.
   Check that against desktop Chrome's `chrome://gpu` on office first: it is **the same
   GPU the account already knows**, which also buys device continuity (item 2).
   - Infra: install `nvidia-container-toolkit` on office, with `NVIDIA_DRIVER_CAPABILITIES=graphics,utility,display`.
     The alternative is bind-mounting `/dev/nvidia*` plus the 470 userspace and Xorg
     module into the image, pinned to 470.256.02.
   - Run one Xorg per GPU, with one screen per concurrent drover container, or one
     Xorg per container on `--gpus device=N`. `DROVER_MAX_LIVE=4` (`_drover.py:209`)
     fits 2 GPUs × 2 screens.
   - XTEST still works on Xorg. Keep `--disable-gpu-compositing` (the input fix,
     `drover_worker.py:52-63`). It moves only the compositor to software, and WebGL and
     canvas stay on the GPU. Then re-verify input under Xorg, because the input fix was
     measured under Xvfb.
2. **Keep Xvfb and add VirtualGL 3.1+ with the EGL back end on `/dev/dri/renderD128`.**
   VirtualGL 3.1 added interposition of EGL on X11. Chrome's GPU process must inherit
   `LD_PRELOAD`, and the sandbox may refuse it. This route is lighter on infra but
   riskier, and whether it works is not established.
3. **Use ANGLE on Vulkan with the NVIDIA ICD** (`--use-angle=vulkan --enable-features=Vulkan`).
   It renders offscreen, so Xvfb can stay. The renderer string reads
   `ANGLE (NVIDIA, Vulkan 1.2.x (NVIDIA GeForce GTX 660 ...))`, which is not what
   desktop Linux Chrome shows by default. That is better than llvmpipe but still a
   mismatch. Use it only as a fallback.

Do **not** spoof the renderer string by script. A string override with llvmpipe pixels
underneath is a canvas/renderer contradiction, and that is a stronger signal than honest
llvmpipe (Castle; Scrapfly; scrappey's SwiftShader-tell note).

**Pin GPU-backed, signed-in profiles to office.** It is the only host where a GPU is
known to be usable by Docker. The barn GPUs (gpu1-gpu4, DRA) are cluster-managed and
would present a different card.

**(d) Cost and risk.**
- **Cost:** medium-high. It needs a host package install on office, which per the fleet
  rules needs Ben's explicit authorization and goes through the `servers` seat. It also
  needs an Xorg config, an image change, and re-validation of the XTEST input path.
- **Risks:**
  - The 470 branch is legacy (Kepler), and a kernel update can break it on the host.
  - A container library version mismatch fails silently back to software, so verify
    the renderer string on every start and refuse to run a signed-in profile if it
    reads llvmpipe.
  - GPU memory contention with Ben's desktop on the same cards.
- **Expected impact:** the largest single change. It removes the clearest "not a real
  desktop" signal and makes the device match the account's history.

**What others do.** Commercial anti-detect browsers either run on real GPUs or spoof
the renderer and noise canvas together. Spoofing only the string is called out as
self-defeating because canvas output betrays it. llvmpipe is described as "an instant
tell on Linux," and simple checks flag `swiftshader|llvmpipe|virtualbox` substrings.
Chromium's own documentation and the Chrome DevRel guide cover running Chrome with
NVIDIA GPUs on Linux servers. Docker users report that the compose GPU reservation
alone still produced SwiftShader, so the driver libraries and flags must be right.
Sources: [Castle: WebGL renderer in fingerprinting (2025-02-12)](https://castle.io/blog/the-role-of-webgl-renderer-in-browser-fingerprinting),
[scrappey: SwiftShader renderer tell](https://scrappey.com/qa/anti-bot/what-is-the-swiftshader-renderer-tell),
[Scrapfly WebGL fingerprint test](https://scrapfly.io/web-scraping-tools/webgl-fingerprint),
[microlink: WebGL without a GPU](https://microlink.io/blog/webgl-without-a-gpu),
[PortSwigger forum: blocking by WebGL renderer](https://forum.portswigger.net/thread/block-detection-by-using-webgl-ee98d3ca),
[Chromium: server-side headless Linux Chrome with GPUs](https://chromium.googlesource.com/chromium/src/+/main/docs/gpu/server-side-headless-linux-chrome-with-gpus.md),
[Chrome DevRel: WebGPU/WebGL in headless Chrome](https://developer.chrome.com/blog/supercharge-web-ai-testing?hl=en),
[Docker forum: NVIDIA GPU still SwiftShader](https://forums.docker.com/t/hardware-acceleration-for-headless-chrome-with-nvidia-gpu/132557).

---

### 2. The device changes under the account: host drift and CPU claims

**(a) What it is.** An account-risk engine keeps a device record per account:
`hardwareConcurrency`, `deviceMemory`, GPU, screen, fonts, canvas hash, and timezone.
A logged-in session whose device record differs from last time reads as a new device,
and a session that differs every time reads as a farm. Separately, a page can measure
real parallelism: run N Web Workers on a fixed workload and time them. If the timing
shows one core while `hardwareConcurrency` claims 6, the claim is false.

**(b) Status: present, inferred from code.**
- Kept profiles live on the NAS (`drover/flows/_lock.py:30`,
  `/mnt/nas/data/.secrets/drover-profiles`). Any host can start them, so
  `hardwareConcurrency` and `deviceMemory` report whatever host the profile ran on
  (measured 6 and 32 on office). On a different host the GPU class and core count
  change too.
- Every container is capped at `--cpus 1.0` (`drover/flows/_drover.py:225`), while
  Chrome reports the host's 6 cores. With llvmpipe also consuming that one CPU, pages
  run slowly, and long tasks and slow rAF are measurable.
- **Discriminator:** run a 6-worker timing test in the bench probe on office. Then log
  `navigator.hardwareConcurrency` per run with the host name, from the run logs.

**(c) Fix.**
- Pin each signed-in (`kind: standing`) profile to one host in `profiles.json`. Office
  is the right host once item 1 lands. Have `Live.__enter__` (`live.py:47`) and
  `run_session` (`_drover.py:331`) refuse to run it elsewhere.
- Record a fingerprint baseline per profile on first run: renderer, cores, memory,
  screen, a fonts hash, and a canvas hash, read in the isolated world. Compare it at
  every start, and refuse to run the profile if it has drifted.
- Raise `DROVER_CPUS` for standing profiles to 3-4. The cap exists for the host-load
  incident of 2026-11-18. Standing profiles are few, so cap their count rather than
  their cores.
- Optionally, pin cores with `--cpuset-cpus`. That does not change what Chrome reports,
  which comes from the host count, but it makes the timing consistent.

**(d) Cost and risk.** Low: a few lines in the launcher plus a baseline file. The risk
is reduced capacity on office for standing profiles. The impact is high for signed-in
walls, and it compounds with item 1.

**What others do.** Anti-detect browsers bind each profile to one fixed fingerprint
that is stored with the profile, and they never let it vary run to run. "Keep the
fingerprint coherent across device, locale and network" is the first piece of advice in
current stealth write-ups. Vendors describe new-device detection as a core account-
takeover signal. Sources:
[Scrapfly: Chrome CDP stealth detection explained (2026-10-01)](https://scrapfly.io/blog/posts/chrome-cdp-stealth-browser-automation-detection-explained),
[Castle: why a classic CDP signal stopped working](https://castle.io/blog/why-a-classic-cdp-bot-detection-signal-suddenly-stopped-working-and-nobody-noticed)
(the "red pills" for VMs and fake hardware).

---

### 3. Window and screen geometry of a bare Xvfb

**(a) What it is.** A page reads `screen.width/height`, `availWidth/availHeight`,
`availTop`, `screenX/screenY`, `outerWidth/outerHeight`, `innerWidth/innerHeight` and
`devicePixelRatio`. On a real desktop:
- A taskbar or panel makes `availHeight` smaller than `height`.
- A window manager puts the window at a non-trivial position, or maximizes it.
- `outerHeight - innerHeight` equals Chrome's tab strip plus toolbar, about 80-90 CSS
  px on Linux with no bookmarks bar.
- `outerWidth/outerHeight` are never 0.

Sensors such as Akamai's collect the screen and window block early in page parse.

**(b) Status: present.**
- **Measured:** screen 1920x1080, outer 1919x1079, inner 1919x936. That gives
  `outer - inner = 143` px, about 55 px more than Chrome's own chrome. The likely
  causes are an infobar (item 8) or Chrome's custom frame without a WM.
- **Measured, known issue p0pp:** outer reads 0x0 at parse time on the first cold
  top-level navigation.
- **Inferred:** `availHeight == height` and `screenX == screenY == 0`, because there is
  no panel and no WM.
- **No window manager runs.** `start_wm()` exists (`drover_worker.py:93-121`) and
  would start openbox, but the image does not install openbox or any WM
  (`drover/worker/Dockerfile:16-20`; confirmed in the image layer history of
  `2026-10-26re`). The Hands docstring confirms the effect: "outer/screen metrics read
  0 under Xvfb with no window manager (memo adc92d28)" (`drover_worker.py:1170-1173`).
- **Discriminator:** dump the X root window (`xwd -root` inside the container) to see
  whether an infobar is present, and read the probe's `availH` and `outerH` fields
  (`drover/bench/probe.html:67-69`).

**(c) Fix.**
- Add `openbox` to the Dockerfile; `start_wm()` already supports it. Run Chrome
  maximized (`--start-maximized`) rather than `--window-size` + `--window-position=0,0`
  (`drover_worker.py:424`).
- Add a strut so the screen has a work area. A small dock window holding
  `_NET_WM_STRUT_PARTIAL` (for example a 27 px top bar like GNOME's, or a
  40-48 px bottom bar) gives `availHeight` 1053 or 1032-1040 under openbox. This gives
  the screen a plausible desktop shape.
- Fix p0pp: before the first real cold top-level navigation, load a local `data:` page,
  wait until `outerWidth > 0` reads in the isolated world, and only then navigate. The
  WM's ConfigureNotify should also populate the bounds earlier.
- After 1 and 2 land, re-measure `outer - inner`. If it is still about 143, find and
  remove the infobar (item 8).
- Re-run the input-after-navigation check under openbox. The comments note that a WM
  did not fix the input drop and `--disable-gpu-compositing` did, so keep that flag.

**(d) Cost and risk.** Low-medium: an image rebuild plus a small change at startup. The
risk is that the XTEST calibration offset changes with decorations. `Hands.geometry()`
already reads the real window bounds, so the risk is small. The impact is medium. These
fields are cheap for sensors to collect and rarely vary on real desktops.

**What others do.** Running headful under Xvfb is the common recipe for avoiding
headless traces. Write-ups warn that headful mode does not hide fingerprint mismatches,
and window geometry is one of them. Anti-detect products set the screen, the work area
and the window position together as one profile. Sources:
[Scrapfly CDP stealth explained](https://scrapfly.io/blog/posts/chrome-cdp-stealth-browser-automation-detection-explained),
[Medium: Decoding Akamai 2.0](https://medium.com/@240942649/decoding-akamai-2-0-418e7c7fa0a0),
[Scrapfly: Akamai _abck and sensor data](https://scrapfly.io/blog/posts/akamai-bot-manager-understanding-abck-cookies-and-sensor-data).

---

### 4. Keystrokes with zero hold time, and text that arrives without keys

**(a) What it is.** Keystroke dynamics use **dwell time** (keydown to keyup on one key)
and **flight time** (keyup to the next keydown). Humans hold a key for roughly
50-150 ms. A press and release sent back to back gives a dwell near 0 ms, and every
event carries `timeStamp`, so the page sees it. Separately, text that lands as
`beforeinput`/`input` events with no keydown or keyup is a paste, an IME, or an
automation tool.

**(b) Status: present, inferred from code.**
- `Hands.type()` sends each character with
  `xdo("type", "--clearmodifiers", "--delay", "0", "--", char)`
  (`drover_worker.py:1655-1672`). xdotool's `type` presses and releases each key with
  no hold between them; `--delay` spaces the keystrokes but does not hold them. Every
  `xdo("key", ...)` (Enter, Tab, BackSpace, ctrl+a, the scroll-plan arrow keys at
  `:1460-1463`) is the same.
- The gaps between keystrokes are human-shaped (`hm.type_program`), but the hold is
  missing. `humanmotion.MotionConfig` has `dwell_min/max = 50/130` ms, and only mouse
  clicks use it (`press_timing`).
- Characters outside the US keymap go through `Input.insertText` (`:1670`), and the
  `type` and `fill` steps at `:3281` and `:3403` do as well. Those produce text with no
  key events.
- `keys_reach_once` (`:2020-2045`) calls `element.focus()` from the isolated world,
  then sends a lone `Shift_L` press before any typing.
- The bench probe records keydown gaps but never keyup times
  (`drover/bench/probe.html:147-150`), which is why this has never shown up in a
  measurement.
- **Discriminator:** add `keyup` to the probe and compute dwell. A median under 5 ms
  confirms the problem.

**(c) Fix.**
- In `Hands.type()` and the key helpers, send
  `keydown <sym> sleep <dwell> keyup <sym>`, with the dwell drawn from
  `hm.press_timing` or a dedicated per-key dwell distribution. Allow slight
  **rollover**, where the next keydown comes before the previous keyup, at fast pairs.
  Shifted characters need `keydown Shift_L` held across the letter.
- Drop `Input.insertText` for ordinary text. For non-US characters, set an XKB layout
  that has them (`setxkbmap -layout us -variant intl`, or a compose sequence), or
  accept the IME-shaped event and use it only where a human would also use an IME.
- Replace the `Shift_L` focus probe with a verify-after: type the first character for
  real and read the field.

**(d) Cost and risk.** Low: a contained change in one file plus the probe. The risk is
slightly slower typing. The impact is medium to high on any site with behavioral
biometrics (login forms are the usual place), and it applies most at sign-in, which is
where the walls are.

**What others do.** Keystroke-timing bot detection works on timings alone, without
knowing which key was pressed (IFIP SEC'24). Practitioners report sub-50 ms keystrokes
as a bot marker. Generated human-like dwell and flight models are the standard
countermeasure (MDPI 2024). nodriver-class tools move input to the OS for the same
reason. Sources:
[Uni Hamburg / IFIP SEC'24: bot detection from keystroke timings](https://www.inf.uni-hamburg.de/en/inst/ab/net/news/ifipsec2024.html),
[arXiv 2207.13394 BeCAPTCHA-Type](https://arxiv.org/abs/2207.13394v3),
[MDPI Sensors 24(12):3735](https://mdpi.com/1424-8220/24/12/3735),
[Wikipedia: keystroke dynamics](https://www.wikipedia.org/wiki/Keystroke_dynamics).

---

### 5. The pointer calibration pattern on every page

**(a) What it is.** Behavioral sensors (Akamai, HUMAN/PerimeterX, Kasada, Castle)
record mousemove traces from the moment the sensor loads. A pointer that, on every
page, jumps to two or more scattered screen points before heading for its target is a
repeated signature. A pointer that starts at the exact screen center of a fresh Xvfb
is another.

**(b) Status: present, inferred from code.**
- `Hands.calibrate()` (`drover_worker.py:1214-1265`) walks the pointer to a
  pseudo-random spread of points (`(700,500)`, `(300,250)`, `(1300,300)`, ...), each
  jittered by ±40 px. It does this at least twice per calibration.
- Calibration runs at session start (`:1819`) and again after navigations and focus
  recovery (`:1871`, `:2153-2222`, `:2930`).
- Each path is human-shaped by humanmotion, but the *pattern* (hop, hop, then go to
  target) recurs on every page.
- The check runs a mousemove listener in the isolated world, which pages cannot see.
  The *movements* are real, and pages see those.

**(c) Fix.** Make `Hands.geometry()` (`:1267`) the primary offset source. It needs no
movement: it reads `Browser.getWindowForTarget` and `innerHeight`. Confirm the offset
passively, during the natural approach to the first target. The approach path itself
gives the sightings. Fall back to the probe walk only when the geometry fails. At
startup, park the pointer somewhere plausible, such as the lower right of the page or
near where the last action ended, not the screen center.

**(d) Cost and risk.** Low. The risk is a wrong offset on pages where geometry
misleads, such as the emulated viewport, which already has its own branch. The impact
is medium: it removes a per-page repeated pattern from exactly the traces that
behavioral models score.

**What others do.** Castle and HUMAN describe continuous behavioral re-scoring of
mouse, scroll and typing. "Identical timing and input patterns add risk even when
static properties pass" (Scrapfly). Sources:
[Castle: classic CDP signal stopped working (behavioral layer)](https://castle.io/blog/why-a-classic-cdp-bot-detection-signal-suddenly-stopped-working-and-nobody-noticed),
[ScrapeBadger: PerimeterX/HUMAN 2026 guide](https://scrapebadger.com/blog/how-to-bypass-perimeterx-human-security-complete-2026-guide),
[Scrapfly CDP stealth explained](https://scrapfly.io/blog/posts/chrome-cdp-stealth-browser-automation-detection-explained).

---

### 6. Page-visible side effects of the driver

The isolated world hides drover's *globals*, but not its *effects on the shared DOM and
event stream*. Each effect below is visible to the page.

| Effect | Where | How a page sees it | Fix |
|---|---|---|---|
| Injects `<style>*{scroll-behavior:auto !important}</style>` into `<head>` and sets an inline `scroll-behavior` on `<html>` and `<body>` | `_tame_scroll`, `drover_worker.py:1180-1196` | A MutationObserver on `head`; `getComputedStyle(html).scrollBehavior`; a DOM integrity check | Remove it. Instead, poll for the element's rect to settle after each wheel burst; `reach()` already re-measures. |
| `scrollIntoView()` and `window.scrollBy` / `scrollTop +=` fallbacks | `:1351`, `:1410-1425` | `scroll` events with no preceding `wheel`, `keydown` or touch | Keep only for the "row would be lost" case, and log each use so the rate is known. For horizontal reach, use Shift+wheel (XTEST button 6/7) first. |
| `element.focus()` from the isolated world before typing or checking | `:2035`, `:2277`, `:2347`, `:2426`, `:2634`, `:3251`, `:3495` | A `focus` or `focusin` with no preceding `mousedown`, `pointerdown` or Tab `keydown` | Focus by a real click, or by Tab from the previous field. |
| Every JS dialog auto-accepted in milliseconds | `_on_cdp_event`, `:668-683` | `alert()` and `confirm()` return in under 50 ms; a human takes seconds | Delay the accept with a random 0.8-3 s wait (fire it from a timer thread; the read thread must not block). |
| `eval_main`: `Runtime.evaluate` in the page's main world | `:945-951`, op at `:3441` | Any page hook on prototypes or getters it touches (rebrowser calls this `mainWorldExecution`); stack frames without a script URL | Keep it rare and read-only, and never touch DOM APIs from it. Prefer reading the same data from the isolated world through DOM text or `<script type=application/json>`. |
| `Input.insertText` (also in item 4) | `:1670`, `:3281`, `:3403` | Text with no key events | See item 4. |

**(b) Status:** present, from code. **(d) Cost and risk:** low. Each change is local.
Removing the scroll taming may bring back the "smooth-scroll drift" miss that it fixed,
which is handled by waiting for the element to be still. **Impact:** low to medium
each. They matter mostly on sites that run DOM-integrity or behavioral checks.

**What others do.** rebrowser-patches offers an `alwaysIsolated` mode and lists
`mainWorldExecution` as a detector test. patchright runs evaluations in isolated
contexts by default. Both treat main-world execution as the leak. Sources:
[rebrowser-bot-detector](https://uithub.com/rebrowser/rebrowser-bot-detector),
[rebrowser-patches](https://uithub.com/rebrowser/rebrowser-patches),
[patchright](https://github.com/Kaliiiiiiiiii-Vinyzu/patchright).

---

### 7. Navigation shape

**(a) What it is.** A human reaches a deep page by clicking. The old page sees a
`pointerdown`/`mousedown`/`click` on an `<a>`, then `beforeunload`/`pagehide`. The
request carries `Referer`, `Sec-Fetch-Site: same-origin` and `Sec-Fetch-User: ?1`.
`Page.navigate` produces a browser-initiated navigation:
- The old page sees an unload with no preceding click.
- If drover adds a `referrer` parameter, the request carries a Referer, but the
  `Sec-Fetch-Site` value Chrome computes for a browser-initiated navigation may still
  be `none`. That combination does not occur in normal browsing.

**(b) Status: present, from code.** `Browser.navigate()` (`drover_worker.py:870-909`)
issues `Page.navigate` and, for same-site navigations, forges
`referrer=<last url>, transitionType=link`. The code comment there records that this
alone did not pass Akamai on Lowe's. The `Sec-Fetch-Site` inconsistency is
**inferred**. **Discriminator:** have `drover/bench/collect.py` log the request headers
of a forged-referrer navigation between two paths on the local collector.

**(c) Fix.**
- For any navigation to a URL that appears as a link on the current page, click the
  link through `Hands` (the `act` path already does this).
- For a first visit to a host, type the URL into the omnibox the way a person does:
  XTEST `ctrl+L`, type it with real key timing, then Enter. That gives a true typed
  navigation, with `Sec-Fetch-Site: none` and no Referer.
- Stop forging `referrer` on `Page.navigate`. Keep `Page.navigate` only for `data:` and
  local pages.

**(d) Cost and risk.** Low-medium. Omnibox typing interacts with the omnibox-focus
pitfalls documented at `:425-436`, and link-finding needs a resolver. The impact is
medium on sites that model navigation paths (Akamai, Kasada), and high on deep-link-
heavy flows.

**What others do.** Bypass guides for Akamai and Kasada consistently advise arriving at
deep pages from the homepage and through links, with a warmed sensor and cookies,
rather than hitting deep URLs directly. Sources:
[Scrapfly: Akamai _abck and sensor data](https://scrapfly.io/blog/posts/akamai-bot-manager-understanding-abck-cookies-and-sensor-data),
[ZenRows: bypass Akamai](https://www.zenrows.com/blog/bypass-akamai),
[ScrapingBee: Kasada](https://www.scrapingbee.com/blog/how-to-bypass-kasada/).

---

### 8. A possible "unsupported command-line flag" infobar

**(a) What it is.** Chrome shows a yellow warning infobar for flags on its "bad flags"
list. An infobar takes viewport height, which changes `innerHeight` (item 3), and it is
a visible artifact in any screen recording.

**(b) Status: unknown, inferred.** Drover passes `--disable-blink-features=AutomationControlled`
(`drover_worker.py:423`) and `--ignore-gpu-blocklist` (`:66`). A Chromium review from
around 2015-16 added the unsupported-flag message for `--{enable,disable}-blink-features`.
Whether current Chrome 156 still shows it was not checked. The 143 px measured in item 3
is consistent with an infobar. **Discriminator:** an `xwd -root` of the display.

**(c) Fix.** If the infobar is present, first try adding `--test-type`, which is
believed to suppress the bad-flags infobar. Verify that it changes nothing else a page
can see. If it does, accept the infobar and correct the geometry instead. Do **not**
drop `--disable-blink-features=AutomationControlled`: a code comment records that
without it, a pipe-driven browser reports `navigator.webdriver === true` (`:418-422`).

**(d) Cost and risk.** Trivial to check. Fixing it is low cost.

**What others do.** patchright adds the same flag and removes `--enable-automation`.
Skyvern's maintainers say many sites break without the flag. Sources:
[Chromium review 928593004](https://codereview.chromium.org/928593004),
[Skyvern discussion #125](https://github.com/Skyvern-AI/skyvern/discussions/125),
[Scrapfly: patchright](https://scrapfly.io/blog/posts/patchright-web-scraping).

---

### 9. A thin font set

**(a) What it is.** Font enumeration works by measuring text widths against fallback
fonts. A machine that claims Linux desktop Chrome should have a distro-desktop font set
(Ubuntu, DejaVu full, Liberation, Noto incl. CJK, Cantarell), not a minimal container
set.

**(b) Status: present, from the Dockerfile.** The image installs only
`fonts-liberation fonts-noto-core fonts-noto-color-emoji fonts-dejavu-core`
(`drover/worker/Dockerfile:20`). The probe checks only 15 families
(`probe.html:88-98`).

**(c) Fix.** Match the font packages of the desktop the account already uses: diff
office's `fc-list : family` against the image's. Typical additions are `fonts-ubuntu`,
`fonts-dejavu-extra`, `fonts-noto-cjk` and `fonts-freefont-ttf`. Bake them into the
image. Do not mount fonts from the host, because the image runs on other hosts too.

**(d) Cost and risk.** Low, at roughly 100-300 MB more in the image. The impact is
low-medium, and it raises continuity with the account's known device (item 2).

**What others do.** Anti-detect profiles ship OS-consistent font lists. A fonts hash is
among the fields reported in community Akamai sensor work. Sources:
[akamai_sensor_generator 1.69](https://github.com/luluhoc/akamai_sensor_generator_1.69),
[Scrapfly CDP stealth explained](https://scrapfly.io/blog/posts/chrome-cdp-stealth-browser-automation-detection-explained).

---

### 10. Media devices, speech voices, and audio input

**(a)** `enumerateDevices()` counts by kind, `speechSynthesis.getVoices()`, and the
`AudioContext` properties are all readable by a page. A desktop usually shows at least
one audio output and often an audio input.

**(b) Status: present.** `start_audio()` loads only a null **sink**
(`drover_worker.py:123-135`). An earlier bench measured `devices (0)` before the sink
was added. No source and no speech voices are installed.

**(c) Fix.** Add `--load=module-null-source source_name=mic` so there is one
`audioinput`. Optionally, install `speech-dispatcher` with an espeak voice, as an
Ubuntu desktop has. Leave the camera absent, which is common on desktops.

**(d) Cost and risk.** Low cost, low impact.

**What others do.** CreepJS-style checks flag zero devices and empty voice lists.
Anti-detect products fake media-device counts per profile.

---

### 11. Residual CDP domains

**(a)** After the May 2025 V8 patches, the classic serialization trick (an `Error.stack`
getter fired by console serialization while `Runtime.enable` is on) no longer fires in
current Chrome. Even before that, drover avoided it: it never sends `Runtime.enable` or
`Console.enable` (`drover_worker.py:14-18`), and the bench probe checks it
(`probe.html:100-109`, `cdpLeak`). The domains drover does use are:
- `Page.enable` (`:467`)
- `Network.enable`, only during `net_watch` and HAR recording (`:725-745`)
- `Emulation.setFocusEmulationEnabled` (`:1705`), which makes `document.hasFocus()`
  always true
- `Emulation.setGeolocationOverride` (`:488`)
- `Page.startScreencast` (`:3383`), for recording
- `Page.createIsolatedWorld` and `Runtime.evaluate` in that world (`:910-935`)

**(b) Status:** present, from code. None of these has a widely published page-side
detector. Vendors say they hold "other JavaScript signals that leak in certain setups,"
without naming them.

**(c) Fix.** Keep the current discipline. Turn off focus emulation when it is not
needed: it exists to work around the Xvfb focus bug, and with a WM (item 3) real focus
may make it unnecessary. Re-test. Run `rebrowser-bot-detector` against drover on a local
copy of its page (not a live site) as a regression test, alongside the bench probe.

**(d) Cost and risk.** Low cost, low expected impact.

**What others do.**
- rebrowser-patches: `addBinding` / `alwaysIsolated` / `enableDisable` modes for
  `Runtime.enable`.
- patchright: no `Runtime.enable`, plus the Console API disabled.
- nodriver: CDP only, with no chromedriver.
- Castle (June 2025) traces the shift from patching JavaScript APIs to minimizing CDP.
- DataDome says CDP signals "have never been ground truth" in a layered model.
- A 2026 DEV post claims two remaining V8 preview-serialization side channels; that is
  unverified.

Drover's design (no Runtime/Console, isolated world, OS input) already matches or
exceeds these tools on this axis. Sources:
[rebrowser: fixing the Runtime.enable detection](https://backiee.wasmer.app/https_rebrowser_net/blog/how-to-fix-runtime-enable-cdp-detection-of-puppeteer-playwright-and-other-automation-libraries-61740),
[DataDome: new headless Chrome and the CDP signal (2024)](https://datadome.co/threat-research/how-new-headless-chrome-the-cdp-signal-are-impacting-bot-detection/),
[DataDome: browser vendors making automation harder to detect (2025)](https://datadome.co/threat-research/how-browser-vendors-are-quietly-making-automation-harder-to-detect/),
[Castle: why a classic CDP signal stopped working](https://castle.io/blog/why-a-classic-cdp-bot-detection-signal-suddenly-stopped-working-and-nobody-noticed),
[Castle: from puppeteer-stealth to nodriver (2025-06-11)](https://castle.io/blog/from-puppeteer-stealth-to-nodriver-how-anti-detect-frameworks-evolved-to-evade-bot-detection),
[DEV: V8 DevTools fingerprint patch bypasses](https://dev.to/shuicici/v8s-official-devtools-fingerprint-patch-has-two-live-bypasses-heres-why-the-spec-is-to-blame-5gdn),
[Scrapfly: nodriver](https://scrapfly.io/blog/posts/nodriver-tutorial).
DataDome's pages refused automated fetches, so they are cited through search excerpts.

---

### 12. Egress

**(a)** IP reputation (datacenter or VPN ASN), and IP geography against the timezone
and locale.

**(b) Status:** for `house` egress, no tell: the IP is residential and is the same one
desktop Chrome uses (measured: not walled). For `us-vpn` and `pinned` exits (NordVPN
through gluetun; `live.py:63-82`), the exit is listed as hosting or proxy.
`identity()` records `listedProxy` and `listedHosting` from ip-api (`:243-272`).
Timezone, language and geolocation are already aligned to the exit (`:383-393`, `:488`).

**(c) Fix.** Policy: signed-in profiles run on `house` egress only. Have
`Live.__enter__` refuse any other egress for `kind: standing`, unless the profile is
explicitly pinned.

**(d) Cost and risk.** Trivial. The impact is high for any account that has been run
through a VPN exit.

**What others do.** Kasada is described as weighing IP reputation into a running trust
score. Akamai's own report frames detection as behavior plus device plus network.
Sources: [roundproxies: how Kasada works](https://roundproxies.com/blog/how-kasada-works/),
[Akamai: protecting client-side code (2025-07)](https://www.akamai.com/blog/security-research/2025/jul/protect-client-side-code-certify-authenticity-data-collection).

---

### 13. Already coherent: no action

- **TLS (JA3/JA4) and HTTP/2:** genuine branded `google-chrome-stable`. The proxy
  forwarder is a byte relay over CONNECT (`:137-230`), so the TLS handshake stays
  Chrome's own.
- **`navigator.webdriver`:** false (measured). It is achieved by switching the feature
  off, not by overriding a property, which Scrapfly warns against.
- **Timezone:** America/New_York on the process (Dockerfile `ENV TZ`, plus `TZ` from the
  identity), not an Emulation override. It matches the house IP.
- **Locale:** `--lang` and `--accept-lang` are set from the identity (`:389-393`). The
  image sets no `LANG`, which in practice still gives en-US. Set `LANG=en_US.UTF-8` in
  the Dockerfile to be explicit (trivial).
- **Plugins (5), the UA, and client hints:** consistent with Chrome 156 on Linux.

## Vendor background, 2025-26 (published claims only)

All of these come from vendor marketing or from bypass-seller blogs. None is a primary
technical source, so treat them as directional.

- **Akamai Bot Manager:**
  - An injected script posts an encrypted `sensor_data` payload. Community decoders list
    mouse, keyboard and touch events, screen and timezone, and WebGL and font hashes,
    feeding the `_abck` cookie.
  - The script changes often. Akamai's July 2025 post is about hardening that collection
    against tampering.
  - Drover's own measurement: realism alone did not pass Lowe's deep pages from a
    datacenter exit (`drover_worker.py:880-884`).
- **Kasada:**
  - A polymorphic, VM-obfuscated `ips.js`/`p.js` mints the `x-kpsdk-ct` token and an
    `x-kpsdk-cd` proof of work.
  - It reportedly combines IP reputation, VM output, TLS/HTTP2 fingerprints and
    behavior into a running trust score.
- **HUMAN (PerimeterX):**
  - A script collects "100+" signals (canvas, WebGL strings, navigator), producing the
    `_px3` and `_pxhd` cookies, with Press & Hold as the fallback challenge.
  - It reportedly re-scores sessions mid-flow on behavioral drift.
  - Drover already has a press-and-hold with tremor (`drover_worker.py:1638-1653`).
- **Amazon:** no primary or reputable public documentation of its consumer-site bot or
  account-risk signals was found. The AWS WAF bot-control documentation describes AWS
  customer tooling, not amazon.com. Amazon-specific claims in third-party blogs are
  unsourced. This report does not rely on them, which fits Ben's no-Amazon-iteration
  instruction.

Sources:
[Medium: Decoding Akamai 2.0](https://medium.com/@240942649/decoding-akamai-2-0-418e7c7fa0a0),
[xve-e: Analyzing Akamai BMP 4.1.3 part 2 (2026-03)](https://xve-e.github.io/2026/03/23/analyzing-akamai-bmp-part-2.html),
[Scrapfly: Akamai _abck and sensor data](https://scrapfly.io/blog/posts/akamai-bot-manager-understanding-abck-cookies-and-sensor-data),
[lavx: Kasada's VM-based anti-bot system](https://news.lavx.hu/article/the-arms-race-of-web-automation-deconstructing-kasada-s-vm-based-anti-bot-system),
[roundproxies: how Kasada works](https://roundproxies.com/blog/how-kasada-works/),
[Bright Data: Kasada (2026)](https://brightdata.com/blog/how-tos/how-to-bypass-kasada),
[scrappey: how PerimeterX detects bots](https://scrappey.com/qa/web-automation/how-perimeterx-detects-bots),
[send.win: PerimeterX detection of automated browsers (2026)](https://blog.send.win/how-perimeterx-detects-automated-browsers-browser-isolation-guide-2026/),
[ScrapeBadger: PerimeterX/HUMAN 2026](https://scrapebadger.com/blog/how-to-bypass-perimeterx-human-security-complete-2026-guide),
[Scrapfly: anti-detect benchmark 2026 (dev.to)](https://dev.to/ianlpaterson/anti-detect-browser-benchmark-2026-7-stealth-tools-31-cloudflare-targets-651-verdicts-4361),
[Scrapfly: best stealth browsers](https://scrapfly.io/blog/posts/best-stealth-browsers).

## Order of work

1. **No-infra items, together:**
   - item 4: key dwell
   - item 5: calibration
   - item 6: DOM side effects and dialog delay
   - item 12: egress policy
   - item 2: host pinning, fingerprint baseline, CPUs
   - item 8: infobar check
   - item 3: add openbox, a strut, and the p0pp warm-up
   - item 9: fonts
   - item 10: audio source

   Extend `drover/bench/probe.html` first, to record key dwell, `availHeight`,
   `outer - inner`, worker-parallelism timing and the renderer. Each fix then gets a
   before/after reading on the local probe, with no live site involved.
2. **GPU (item 1):** ask Ben to authorize installing `nvidia-container-toolkit` on
   office, through the `servers` seat. Then build the Xorg-on-NVIDIA display path in
   the worker image, and gate standing profiles on a hardware renderer string.
3. **Navigation (item 7):** follow links and type into the omnibox, replacing the forged
   referrer.

## Open questions for Ben

- Install `nvidia-container-toolkit` on office, and let signed-in drover profiles share
  the two GTX 660s with the desktop? This is the main lever. It needs his
  authorization under the host-install rule.
- Should signed-in profiles be pinned to office permanently? Item 2 depends on it.
