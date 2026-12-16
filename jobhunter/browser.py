"""One visible Chrome window (dedicated profile) driven by a single worker thread.

Safety rules baked in:
  * Real Google Chrome, headed, persistent profile → looks like a normal browser session.
  * Human pacing between every navigation, and hard daily page-view caps per site.
  * Nothing here ever clicks a final Submit on application forms (Naukri "Apply" only runs
    when you click Apply on Naukri in the dashboard).
"""
import queue
import random
import threading
import time
import traceback
import uuid

from . import config, db
from .config import ROOT

PROFILE_DIR = ROOT / "browser_profiles" / "main"
PROFILE_DIR.parent.mkdir(exist_ok=True)

DEFAULT_CAPS = {"linkedin": 60, "naukri": 80, "instahyre": 40}


class CapReached(Exception):
    pass


def human_pause(a=2.5, b=6.0):
    time.sleep(random.uniform(a, b))


def settings():
    return config.settings().get("browser", {}) or {}


def views_today(conn, site):
    return int(db.kv_get(conn, f"views:{site}:{db.today()}", 0))


def views_left(conn, site):
    cap = int((settings().get("daily_page_views") or {}).get(site, DEFAULT_CAPS.get(site, 50)))
    return cap - views_today(conn, site)


def count_view(conn, site):
    """Call before each page load on a logged-in site; raises CapReached past the daily cap."""
    cap = int((settings().get("daily_page_views") or {}).get(site, DEFAULT_CAPS.get(site, 50)))
    n = views_today(conn, site)
    if n >= cap:
        raise CapReached(f"{site}: daily cap of {cap} page views reached — resumes tomorrow")
    db.kv_set(conn, f"views:{site}:{db.today()}", n + 1)


def launch(pw):
    return pw.chromium.launch_persistent_context(
        str(PROFILE_DIR),
        channel="chrome",
        headless=False,
        no_viewport=True,
        accept_downloads=False,
        args=["--disable-blink-features=AutomationControlled", "--start-maximized"],
        ignore_default_args=["--enable-automation"],
    )


class BrowserWorker:
    """Runs browser tasks sequentially on its own thread (Playwright objects are thread-bound)."""

    def __init__(self):
        self.q: queue.Queue = queue.Queue()
        self.tasks: dict[str, dict] = {}
        self.watches: list[dict] = []   # open application tabs we watch for a confirmation page
        self.ctx = None
        self._pw = None
        self._thread = threading.Thread(target=self._run, daemon=True, name="browser-worker")
        self._thread.start()

    # ---- public ----
    def submit(self, label: str, fn, *args, **kw) -> str:
        tid = uuid.uuid4().hex[:8]
        self.tasks[tid] = {"id": tid, "label": label, "status": "queued", "message": "", "ts": time.time()}
        self.q.put((tid, fn, args, kw))
        return tid

    def recent(self, n=10):
        return sorted(self.tasks.values(), key=lambda t: -t["ts"])[:n]

    def context(self):
        if self.ctx is not None:
            try:
                _ = self.ctx.pages  # raises if closed
                return self.ctx
            except Exception:
                self.ctx = None
        self.ctx = launch(self._pw)
        self.ctx.on("close", lambda *_: setattr(self, "ctx", None))
        return self.ctx

    def new_page(self):
        ctx = self.context()
        blank = [p for p in ctx.pages if p.url in ("about:blank", "chrome://newtab/")]
        return blank[0] if blank else ctx.new_page()

    def close_if_idle(self):
        """Close the window after background fetching unless an application tab is open for review."""
        if self.watches or self.ctx is None:
            return
        try:
            self.ctx.close()
        except Exception:
            pass
        self.ctx = None

    def watch(self, job_id, page, check):
        self.watches.append({"job_id": job_id, "page": page, "check": check, "since": time.time()})

    # ---- internals ----
    def _run(self):
        from playwright.sync_api import sync_playwright
        self._pw = sync_playwright().start()
        while True:
            try:
                item = self.q.get(timeout=3)
            except queue.Empty:
                item = None
            if item:
                tid, fn, args, kw = item
                t = self.tasks[tid]
                t["status"] = "running"
                try:
                    t["message"] = fn(self, *args, **kw) or "Done"
                    t["status"] = "done"
                except CapReached as e:
                    t["status"], t["message"] = "blocked", str(e)
                except Exception as e:
                    t["status"], t["message"] = "failed", f"{type(e).__name__}: {e}"
                    traceback.print_exc()
            self._check_watches()

    def _check_watches(self):
        keep = []
        for w in self.watches:
            try:
                if w["page"].is_closed() or time.time() - w["since"] > 3 * 3600:
                    continue
                if w["check"](w["page"]):
                    conn = db.connect()
                    conn.execute("UPDATE jobs SET status='applied', status_at=? WHERE id=? AND status!='applied'",
                                 (db.now_iso(), w["job_id"]))
                    db.log_event(conn, w["job_id"], "status", {"status": "applied", "via": "submission detected"})
                    conn.commit()
                    conn.close()
                    continue
                keep.append(w)
            except Exception:
                continue
        self.watches = keep


_worker: BrowserWorker | None = None
_lock = threading.Lock()


def worker() -> BrowserWorker:
    global _worker
    with _lock:
        if _worker is None:
            _worker = BrowserWorker()
        return _worker
