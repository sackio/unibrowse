"""A LIVE drover session: one kept-profile browser, held for a whole flow,
driven op by op -- programmatic SENSE, human-mode ACT, every act verified.

Ben, #unibrowse 2026-11-01, after an Amazon return took too long in drover:
"we need to be able to use human mode durably just like macro mode and it
needs to be faster" ... "programmatic to read things and human mode to do
things ... detecting if things are blocking or clicks or whatever and figuring
out ways around that ... making sure that we keep our stealthiness".

Why this and not `drover run`: a run is one container per step list, so state
dies between runs and a flow cannot look at the page before deciding its next
move. Here the browser starts once (the slow part), and each op is one HTTP
call into it.

    from live import Live
    with Live("amazon", seat="thread-unibrowse-2") as s:
        s.nav("https://www.amazon.com/gp/css/order-history")
        print(s.sense("#ordersContainer"))
        r = s.act("click", sel="a", text="Return or replace items")
        assert r["ok"], r

`act` returns {"ok", "tries":[{effect...}]}; ok means the page CHANGED the way
`expect` says (or, without expect, changed at all). A failed act carries a final
`sense` naming the blocker, so the caller never has to guess why.
"""
import json, os, socket, subprocess, sys, time, urllib.request, pathlib

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _drover, _lock, navpolicy  # noqa: E402

PROFILES_DIR = _lock.PROFILES_DIR


def _free_port():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close()
    return p


class Live:
    def __init__(self, profile, seat, egress="house", ttl_min=60, env=()):
        self.name = profile
        self.path = profile if "/" in profile else os.path.join(PROFILES_DIR, profile)
        self.seat, self.egress, self.ttl, self.env = seat, egress, ttl_min, list(env)
        self.proc = self.cname = self.port = None
        self._lockcm = self.pinned = self.network = None

    # ---------------------------------------------------------------- life --
    def __enter__(self):
        if not os.path.isdir(self.path):
            raise SystemExit("no profile %s" % self.path)
        if _lock.reserved_by_other(self.name, self.seat):
            raise SystemExit("%s is reserved by %s" % (self.name, (_lock.reservation(self.name) or {}).get("seat")))
        ok, msg = _lock.reserve(self.name, self.seat, ttl_min=self.ttl, steal=False)
        if not ok:
            raise SystemExit(msg)
        self._lockcm = _lock.chrome_lock(self.path)
        self._lockcm.__enter__()
        import importlib.machinery
        drv = importlib.machinery.SourceFileLoader("drover_cli", os.path.join(os.path.dirname(__file__), "drover")).load_module()
        meta = json.load(open(drv.REGISTRY)).get(self.name) or {}
        # A profile pinned to its own exit runs on that exit or not at all (same rule as `drover run`).
        if meta.get("egress") == "pinned":
            if self.egress not in ("house", "pinned"):
                raise SystemExit("⛔ %s is pinned to %s; --egress %s refused" % (self.name, meta.get("vpn_host"), self.egress))
            self.egress = "pinned"
        if self.egress == "pinned":
            if not meta.get("vpn_host"):
                raise SystemExit("⛔ egress pinned needs \"vpn_host\" on %s in profiles.json" % self.name)
            self.pinned, os.environ["DROVER_PROXY"] = drv.pinned_exit_up(self.name, meta["vpn_host"], self.seat)
            self._drv = drv
            # The default bridge cannot use a same-host pinned exit (see DROVER_NETWORK in _drover.py).
            if subprocess.run(["docker", "network", "inspect", drv.PINNED_NET], capture_output=True).returncode != 0:
                subprocess.run(["docker", "network", "create", drv.PINNED_NET], capture_output=True)
            self.network = drv.PINNED_NET
        elif self.egress == "us-vpn":
            os.environ["DROVER_PROXY"] = drv.lease_us_exit(self.seat, self.ttl + 5)
            # 12-01: the shared us lease can live on THIS host (office 192.168.1.199:18888); from the default
            # bridge that times out exactly like a same-host pinned exit (forum sweep read 0 posts). Same fix.
            if subprocess.run(["docker", "network", "inspect", drv.PINNED_NET], capture_output=True).returncode != 0:
                subprocess.run(["docker", "network", "create", drv.PINNED_NET], capture_output=True)
            self.network = drv.PINNED_NET
        out = self.path + "-shots"
        os.makedirs(out, exist_ok=True)
        os.chmod(out, 0o777)
        self.port = _free_port()
        self.cname = "drover-live-%s-%d" % (self.name, self.port)
        cmd = ["docker", "run", "--rm", "--init", "--name", self.cname, "--shm-size=512m",
               "--security-opt", "seccomp=unconfined",
               "-e", "DROVER_PROFILE=/prof", "-e", "DROVER_SERVE_HOST=0.0.0.0",
               "-v", f"{self.path}:/prof", "-v", f"{out}:/out",
               "-p", f"127.0.0.1:{self.port}:8790"] + _drover.bounds(self.path) + _drover.pace_env(self.path)
        if self.network:
            cmd += ["--network", self.network]
        for v in ["DROVER_PROXY", "DROVER_PROXY_BYPASS", "DROVER_CHROME_ARGS", "DROVER_WM", "DROVER_SCREEN", "DROVER_VIEWPORT"] + self.env:
            if os.environ.get(v):
                cmd += ["-e", v]               # by NAME: the value never reaches argv
        worker = pathlib.Path(__file__).resolve().parent.parent / "worker" / "drover_worker.py"
        if worker.is_file():
            cmd += ["-v", f"{worker}:/opt/drover/worker/drover_worker.py:ro"]
        cmd += [_drover.IMAGE, "serve", "--port", "8790", "--out", "/out"]
        self.proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        t0 = time.time()
        while time.time() - t0 < 90:
            line = self.proc.stdout.readline()
            if line.startswith("{") and "serving" in line:
                self.info = json.loads(line)
                return self
            if self.proc.poll() is not None:
                raise SystemExit("live: browser exited: " + (self.proc.stderr.read() or "")[-400:])
        raise SystemExit("live: browser did not start in 90s")

    def __exit__(self, *exc):
        try:
            self.op("close")
        except Exception:
            pass
        if self.proc:
            try:
                self.proc.wait(timeout=20)
            except subprocess.TimeoutExpired:
                subprocess.run(["docker", "rm", "-f", self.cname], capture_output=True)
        if self._lockcm:
            self._lockcm.__exit__(None, None, None)
        _lock.release(self.name, seat=self.seat)
        if self.pinned:
            self._drv._vpn("stop", self.pinned, env={"VPN_REASON": "drover live ended"}, timeout=60)
        os.environ.pop("DROVER_PROXY", None)

    # ----------------------------------------------------------------- ops --
    # ------------------------------------------------------------ recording --
    # Ben, #unibrowse-v2 2026-11-01: "make sure drover knows to save human mode
    # macros". Every successful nav / act / read is recorded; save() writes them
    # as a human-mode macro beside the converted ones (convert/human/), runnable
    # with `humanize.py run`. Secrets are recorded by env NAME only, never value.
    recorded = None

    def _record(self, op, kw, r):
        if self.recorded is None:
            self.recorded = []
        if op == "navigate":
            self.recorded.append({"do": "nav", "url": kw["url"]})
        elif op == "act" and r.get("ok"):
            do, st = kw.get("do"), {k: v for k, v in kw.items() if k in ("sel", "text") and v}
            if do in ("click", "check"):
                self.recorded.append({"do": "click", **st})
            elif do == "type":
                self.recorded.append({"do": "type", **st, **({"env": kw["env_name"]} if kw.get("sensitive") and kw.get("env_name")
                                                            else {"text": "{{secret}}" if kw.get("sensitive") else kw.get("value", "")})})
            elif do == "select":
                self.recorded.append({"do": "select", **st, "value": kw.get("value")})
            elif do == "key":
                self.recorded.append({"do": "press", "key": kw.get("key"), **st})
        elif op == "eval":
            self.recorded.append({"do": "eval", "js": kw["expr"], "as": "read%d" % len(self.recorded)})

    def save(self, site, name, note=""):
        import re as _re
        d = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "convert", "human",
                         _re.sub(r"[^A-Za-z0-9._-]+", "-", site))
        os.makedirs(d, exist_ok=True)
        path = os.path.join(d, _re.sub(r"[^A-Za-z0-9._-]+", "-", name) + ".json")
        with open(path, "w") as fh:
            json.dump({"macro": {"id": None, "name": name, "site": site, "version": "recorded", "kind": "recorded"},
                       "converter": "live-recorder 1", "status": "clean", "note": note, "params": {},
                       "steps": self.recorded or [], "flags": [],
                       "recorded_at": time.strftime("%Y-%m-%dT%H:%M:%S%z")}, fh, indent=1)
        return path

    def op(self, op, timeout=120, **kw):
        r = self._op(op, timeout, **kw)
        try:
            self._record(op, kw, r)
        except Exception:
            pass
        return r

    def _op(self, op, timeout=120, **kw):
        if op == "navigate":
            why = navpolicy.refuse(kw.get("url"))
            if why:
                return {"ok": False, "error": why}
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}/", json.dumps({"op": op, **kw}).encode(),
                                     {"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            return json.loads(e.read() or b"{}")

    def nav(self, url, settle=2.0):          return self.op("navigate", url=url, settle=settle)
    def sense(self, sel=None, text=None):    return self.op("sense", sel={"sel": sel, "text": text} if text else sel)
    def read(self, expr):                    return self.op("eval", expr=expr).get("value")
    def text(self, n=6000):                  return self.op("text", max=n).get("text")
    def dismiss(self):                       return self.op("dismiss")

    def shot(self, name="live.png"):
        self.op("shot")
        return os.path.join(self.path + "-shots", "shot.png")

    def act(self, do, sel=None, text=None, **kw):
        # A human-cadence type runs ~1 char/s; a flat 120s op timeout cut off
        # anything over ~100 chars mid-word (p92). Scale it with the text.
        t = 120 + (1.2 * len(kw.get("value") or "") if do == "type" else 0)
        return self.op("act", timeout=t, do=do, sel=sel, text=text, **kw)

    def wait_for(self, sel, seconds=20, text=None):
        """Poll SENSE until the element exists and is visible (or `seconds` pass)."""
        dl = time.time() + seconds
        while time.time() < dl:
            t = (self.sense(sel, text) or {}).get("target") or {}
            if t.get("exists") and (t.get("visible") or t.get("zeroSize")):
                return t
            time.sleep(0.6)
        return None


def main():
    """drover live <profile> --seat S [--egress house|us-vpn] -- then ops on stdin, one JSON per line."""
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("profile"); ap.add_argument("--seat", required=True)
    ap.add_argument("--egress", choices=["house", "us-vpn", "pinned"], default="house")
    a = ap.parse_args()
    with Live(a.profile, a.seat, a.egress) as s:
        print(json.dumps({"live": True, "port": s.port, "exitIp": s.info.get("exitIp")}), flush=True)
        for line in sys.stdin:
            line = line.strip()
            if not line:
                continue
            c = json.loads(line)
            print(json.dumps(s.op(c.pop("op"), **c)), flush=True)


if __name__ == "__main__":
    main()
