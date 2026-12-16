import argparse
import asyncio
import json

from . import config, db


def main():
    p = argparse.ArgumentParser(prog="jobhunter", description="Personal job discovery & tracking")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init", help="create the database and load companies.yaml")
    d = sub.add_parser("discover", help="find which careers platform each company uses")
    d.add_argument("--all", action="store_true", help="re-check companies already discovered")
    d.add_argument("--retry-missing", action="store_true", help="re-probe companies with no careers source (new platforms)")
    d.add_argument("--portal-companies", action="store_true", help="also probe employers seen on LinkedIn/Naukri")
    r = sub.add_parser("run", help="fetch, filter and score jobs")
    r.add_argument("--no-ats", action="store_true")
    r.add_argument("--no-linkedin", action="store_true")
    r.add_argument("--no-llm", action="store_true")
    r.add_argument("--no-portals", action="store_true", help="skip logged-in Naukri/LinkedIn")
    sub.add_parser("rescore", help="re-apply filters/scoring to stored jobs (after editing config)")
    lg = sub.add_parser("login", help="open the job sites in the tool's Chrome profile so you can log in once")
    lg.add_argument("sites", nargs="*", help="any of: linkedin naukri instahyre (default: all)")
    fl = sub.add_parser("fill", help="test: Fill & Review one job (never submits)")
    fl.add_argument("job_id")
    sv = sub.add_parser("serve", help="start the dashboard")
    sv.add_argument("--force", action="store_true", help="start even if the shared data folder is marked in use by another machine")
    sub.add_parser("budget", help="show today's Claude usage vs budget")
    a = p.parse_args()

    if a.cmd == "init":
        from .companies import sync_curated
        db.init()
        conn = db.connect()
        print(f"Database ready at {db.DB_PATH}; {sync_curated(conn)} curated companies loaded.")
    elif a.cmd == "discover":
        from .companies import discover
        asyncio.run(discover(only_missing=not a.all, retry_missing=a.retry_missing, portal_companies=a.portal_companies))
    elif a.cmd == "run":
        from .pipeline import run
        run(use_ats=not a.no_ats, use_linkedin=not a.no_linkedin, use_llm=not a.no_llm, use_portals=not a.no_portals)
    elif a.cmd == "rescore":
        from .companies import sync_curated
        from .pipeline import dedupe, rescore_all
        db.init()
        conn = db.connect()
        sync_curated(conn)
        n = rescore_all(conn, config.profile(), config.settings())
        d = dedupe(conn)
        vis = conn.execute("SELECT COUNT(*) n FROM jobs WHERE hidden=0 AND status='new'").fetchone()["n"]
        print(f"Rescored {n} jobs; {d} duplicates hidden; {vis} visible to review.")
    elif a.cmd == "login":
        from .login import SITES, run as login_run
        bad = [s for s in a.sites if s not in SITES]
        if bad:
            p.error(f"unknown site(s): {', '.join(bad)} — choose from {', '.join(SITES)}")
        login_run(a.sites or None)
    elif a.cmd == "fill":
        import time
        from .browser import worker
        from .formfill import fill_and_review
        w = worker()
        tid = w.submit("fill", fill_and_review, a.job_id)
        while w.tasks[tid]["status"] in ("queued", "running"):
            time.sleep(1)
        print(w.tasks[tid]["status"], "—", w.tasks[tid]["message"])
        input("Browser left open for review. Press Enter here to close it… ")
    elif a.cmd == "serve":
        import atexit
        import uvicorn
        other = db.claim(force=a.force)
        if other:
            print(f"The data folder is in use by '{other['host']}' since {other['since']} (UTC).\n"
                  "Stop the server there and let the cloud folder finish syncing, then start again here.\n"
                  "If that machine is already off, use: serve --force")
            return
        atexit.register(db.release)
        if config.SYNCED:
            print(f"Shared data folder: {config.DATA_DIR}")
        s = config.settings().get("server", {})
        print(f"Dashboard: http://{s.get('host', '127.0.0.1')}:{s.get('port', 8765)}")
        uvicorn.run("web.app:app", host=s.get("host", "127.0.0.1"), port=int(s.get("port", 8765)), log_level="warning")
    elif a.cmd == "budget":
        from .llm import budget_status
        db.init()
        conn = db.connect()
        print(json.dumps(budget_status(conn, float(config.settings().get("llm", {}).get("daily_budget_usd_equiv", 1.0))), indent=2))


if __name__ == "__main__":
    main()
