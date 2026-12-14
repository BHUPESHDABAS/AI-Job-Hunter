"""One-off LinkedIn-only fetch: last 24h, newest first, then the normal scoring/cut/ledger steps."""
import asyncio, json
from playwright.sync_api import sync_playwright
from jobhunter import config, db, ledger, portals
from jobhunter.pipeline import RunLog, rescore_all, dedupe, cut_portal_jobs, llm_score

log = RunLog()
base = portals._cfg
def cfg():
    c = json.loads(json.dumps(base()))
    c["linkedin"].update({"recommended": False, "special_passes": False, "searches_per_run": 16, "details_per_run": 40})
    return c
portals._cfg = cfg

class W:  # minimal stand-in for the browser worker
    def __init__(self, ctx): self.ctx = ctx
    def new_page(self): return self.ctx.new_page()

conn = db.connect()
started = db.now_iso()
run_id = conn.execute("INSERT INTO runs(started, status) VALUES(?, 'running')", (started,)).lastrowid; conn.commit()
known = {r["id"] for r in conn.execute("SELECT id FROM jobs WHERE description IS NOT NULL AND length(description) > 200")}
from jobhunter import browser
with sync_playwright() as pw:
    ctx = browser.launch(pw)
    try:
        jobs = portals.linkedin_fetch(W(ctx), conn, known, log)
    finally:
        ctx.close()
seen_at = db.now_iso()
new = sum(1 for j in jobs if db.upsert_job(conn, j, seen_at)); conn.commit()
log(f"Stored {len(jobs)} LinkedIn jobs ({new} new)")
s, prof = config.settings(), config.profile()
rescore_all(conn, prof, s); dedupe(conn)
cut = cut_portal_jobs(conn, seen_at, {"linkedin": 50}, log)
scored = llm_score(conn, prof, s, log); rescore_all(conn, prof, s); dedupe(conn)
stats = {"linkedin_jobs": len(jobs), "new_jobs": new, "linkedin_kept": cut.get("linkedin", (0, 0))[0], "llm_scored": scored,
         "posted_today_new": conn.execute("SELECT COUNT(*) FROM jobs WHERE source='linkedin' AND first_seen>=? AND posted_at>=date('now','localtime')", (seen_at,)).fetchone()[0],
         "ledger_rows": ledger.export(conn)}
conn.execute("UPDATE runs SET finished=?, status='ok', stats=?, log=? WHERE id=?", (db.now_iso(), json.dumps(stats), "\n".join(log.lines), run_id)); conn.commit()
log(f"Done: {stats}")
