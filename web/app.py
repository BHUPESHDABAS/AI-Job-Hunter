"""Local dashboard API + static frontend."""
import json
import threading
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from jobhunter import config, db, ledger, llm
from jobhunter.pipeline import RunLog, run as run_pipeline

STATIC = Path(__file__).parent / "static"
STATUSES = ["new", "shortlisted", "applied", "recruiter_call", "interviewing", "offer", "rejected", "skipped"]

app = FastAPI(title="Job Hunter")
app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.middleware("http")
async def no_cache(request, call_next):
    """Always serve the latest dashboard files (no stale UI after an update)."""
    resp = await call_next(request)
    if request.url.path == "/" or request.url.path.startswith("/static"):
        resp.headers["Cache-Control"] = "no-store"
    return resp
db.init()

_run = {"thread": None, "log": None}


def conn():
    return db.connect()


def _row(r):
    d = dict(r)
    for k in ("rule_breakdown", "flags", "llm", "meta"):
        if d.get(k):
            try:
                d[k] = json.loads(d[k])
            except (TypeError, ValueError):
                pass
    return d


APPLIED_STATES = ("applied", "recruiter_call", "interviewing", "offer", "rejected")
APPLIED_SQL = "j.status IN ('applied','recruiter_call','interviewing','offer','rejected')"
# Pending = still yours to act on (never applied, not skipped, passed the filters — or shortlisted by you).
PENDING_SQL = "(j.status='shortlisted' OR (j.status='new' AND j.hidden=0))"
# Filtered out = not applied, but removed by the filters or skipped after review.
FILTERED_ALL_SQL = "(j.status='skipped' OR (j.status='new' AND j.hidden=1))"
# The Filtered out tab only lists what was filtered/skipped since the last clear (kv 'filtered_since',
# reset whenever a run starts from the dashboard). Older rows stay in the DB for de-duplication and the ledger.
FILTERED_SINCE_KEY = "filtered_since"
FILTERED_KEEP_KEY = "filtered_keep_ids"  # rows kept on the tab by a "clear but keep the latest N"
_FILTERED_AT = "(CASE WHEN j.status='skipped' THEN COALESCE(j.status_at, j.first_seen) ELSE j.first_seen END)"
FILTERED_SQL = ("(" + FILTERED_ALL_SQL + " AND (" + _FILTERED_AT + " > COALESCE((SELECT json_extract(v,'$') FROM kv WHERE k='"
                + FILTERED_SINCE_KEY + "'), '') OR j.id IN (SELECT value FROM kv, json_each(kv.v) WHERE kv.k='"
                + FILTERED_KEEP_KEY + "')))")


def clear_filtered(keep: int = 0) -> str:
    """Clear the Filtered out tab, keeping the `keep` most recently filtered jobs. Returns the new cutoff."""
    c = conn()
    cutoff = db.now_iso()
    ids = [r["id"] for r in c.execute(f"SELECT j.id FROM jobs j WHERE {FILTERED_ALL_SQL} ORDER BY {_FILTERED_AT} DESC, j.rowid DESC LIMIT ?",
                                      (keep,))] if keep > 0 else []
    db.kv_set(c, FILTERED_KEEP_KEY, ids)
    db.kv_set(c, FILTERED_SINCE_KEY, cutoff)
    return cutoff


REASON_SQL = """CASE
  WHEN j.status='skipped' AND COALESCE(j.notes,'') LIKE '%CLOSED%' THEN 'Closed / expired'
  WHEN j.status='skipped' AND COALESCE(j.notes,'') LIKE 'Claude review:%' THEN 'Skipped after reading the JD'
  WHEN j.status='skipped' THEN 'Skipped by you'
  WHEN j.hide_reason='duplicate' THEN 'Duplicate / already considered'
  WHEN j.hide_reason='closed' OR j.hide_reason LIKE 'Application deadline passed%' THEN 'Closed / expired'
  WHEN j.hide_reason LIKE 'Stale%' THEN 'Too old'
  WHEN j.hide_reason LIKE 'Not in this run''s top%' THEN 'Below the run''s top 50'
  WHEN j.hide_reason LIKE 'Title%' THEN 'Not a target role'
  WHEN j.hide_reason LIKE 'Asks %' OR j.hide_reason LIKE 'Seniority%' THEN 'Needs more experience'
  WHEN j.hide_reason='Outside India' THEN 'Outside India'
  WHEN j.hide_reason LIKE 'Multi-city%' OR j.hide_reason LIKE 'Job aggregator%' OR j.hide_reason LIKE 'Scam%' THEN 'Spam / agency / aggregator'
  WHEN j.hide_reason='Your current employer' THEN 'Your current employer'
  ELSE 'Other' END"""

LIST_COLS = """j.id, j.source, j.source_kind, j.company, j.company_key, j.title, j.location, j.loc_class, j.url, j.apply_url,
  j.posted_at, j.first_seen, j.rule_score, j.llm_score, j.final_score, j.status, j.status_at, j.hidden, j.hide_reason,
  j.flags, j.exp_min, j.salary_text, json_extract(j.llm,'$.verdict') AS verdict, json_extract(j.llm,'$.why[0]') AS why,
  json_extract(j.llm,'$.est_base_lpa') AS est_base, json_extract(j.meta,'$.careers_match.job_id') AS cm_id,
  json_extract(j.meta,'$.careers_direct') AS cm_direct, j.apply_by, c.tier AS tier, c.tier_source AS tier_source, c.salary_band AS company_band,
  c.gate AS gate, c.gate_why AS gate_why, c.gate_score AS gate_score, c.li_size AS li_size, c.li_members AS li_members, c.ab_rating AS ab_rating,
  c.ab_reviews AS ab_reviews, c.gd_rating AS gd_rating, c.li_dtu AS li_dtu, json_extract(j.meta,'$.applicants') AS applicants,
  j.priority, j.notes, j.duplicate_of, (SELECT d.status FROM jobs d WHERE d.id=j.duplicate_of) AS dup_status,
  """ + "(" + REASON_SQL + ") AS reason_cat"


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


@app.get("/api/summary")
def summary():
    c = conn()
    one = lambda sql, *a: c.execute(sql, a).fetchone()[0]
    counts = {r["status"]: r["n"] for r in c.execute("SELECT status, COUNT(*) n FROM jobs j GROUP BY status")}
    by_source = {r["k"]: r["n"] for r in c.execute(
        f"""SELECT CASE WHEN source_kind='ats' THEN 'careers' ELSE source END k, COUNT(*) n
           FROM jobs j WHERE {PENDING_SQL} GROUP BY k""")}
    applied_by = {r["k"]: r["n"] for r in c.execute(
        f"""SELECT CASE WHEN source_kind='ats' THEN 'careers' ELSE source END k, COUNT(DISTINCT COALESCE(j.dedupe_key, j.id)) n
           FROM jobs j WHERE {APPLIED_SQL} GROUP BY k""")}
    counts["pending"] = one(f"SELECT COUNT(*) FROM jobs j WHERE {PENDING_SQL}")
    counts["top_priority"] = one(f"SELECT COUNT(*) FROM jobs j WHERE {PENDING_SQL} AND j.priority=1")
    counts["today"] = one(f"SELECT COUNT(*) FROM jobs j WHERE {PENDING_SQL} AND date(j.first_seen,'localtime')=date('now','localtime')")
    counts["filtered"] = one(f"SELECT COUNT(*) FROM jobs j WHERE {FILTERED_SQL}")
    counts["applied_total"] = one(f"SELECT COUNT(*) FROM jobs j WHERE {APPLIED_SQL}")
    # the same opening applied to twice (reposted under a new id) counts once
    counts["applied_unique"] = one(f"SELECT COUNT(DISTINCT COALESCE(j.dedupe_key, j.id)) FROM jobs j WHERE {APPLIED_SQL}")
    counts["applied_today"] = one(f"SELECT COUNT(DISTINCT COALESCE(j.dedupe_key, j.id)) FROM jobs j WHERE {APPLIED_SQL} AND date(j.status_at,'localtime')=date('now','localtime')")
    counts["applied_week"] = one(f"SELECT COUNT(DISTINCT COALESCE(j.dedupe_key, j.id)) FROM jobs j WHERE {APPLIED_SQL} AND date(j.status_at,'localtime')>=date('now','localtime','-6 days')")
    counts["needs_you"] = one("SELECT COUNT(*) FROM jobs j WHERE j.status='shortlisted'")
    last = c.execute("SELECT * FROM runs ORDER BY id DESC LIMIT 1").fetchone()
    s = config.settings().get("llm", {})
    budget = llm.budget_status(c, float(s.get("daily_budget_usd_equiv", 1.0)))
    prof = config.profile()
    return {"counts": counts, "by_source": by_source, "applied_by_source": applied_by, "budget": budget,
            "me": {"name": prof.get("name", ""), "title": prof.get("current_title", "")},
            "last_run": _row(last) if last else None,
            "running": bool(_run["thread"] and _run["thread"].is_alive())}


@app.get("/api/filtered/reasons")
def filtered_reasons(source: str = ""):
    where, args = [FILTERED_SQL], []
    if source:
        where.append("j.source_kind = ?" if source in ("ats", "portal") else "j.source = ?")
        args.append(source)
    rows = conn().execute(f"SELECT ({REASON_SQL}) r, COUNT(*) n FROM jobs j WHERE {' AND '.join(where)} GROUP BY r ORDER BY n DESC", args)
    return [{"reason": r["r"], "n": r["n"]} for r in rows]


@app.post("/api/filtered/clear")
def filtered_clear(keep: int = 0):
    return {"ok": True, "since": clear_filtered(keep)}


@app.get("/api/ledger.csv")
def ledger_csv():
    ledger.export()
    return FileResponse(ledger.LEDGER, filename="job_ledger.csv", media_type="text/csv")


@app.get("/api/jobs")
def jobs(view: str = "today", q: str = "", min_score: float = 0, loc: str = "", tier: str = "", status: str = "",
         source: str = "", posted: str = "", reason: str = "", sort: str = "priority", limit: int = 200, offset: int = 0):
    where, args = [], []
    if posted.isdigit():  # 0 = posted today, N = within the last N days
        where.append("j.posted_at >= date('now', ?)")
        args.append(f"-{int(posted)} days")
    if view == "today":  # pending jobs discovered today
        where.append(f"{PENDING_SQL} AND date(j.first_seen, 'localtime') = date('now', 'localtime')")
    elif view == "hidden":
        where.append(FILTERED_SQL)
    elif view == "applied":
        where.append(APPLIED_SQL)
    else:  # "pending" / "all" / source tabs: only jobs you haven't applied to or dropped
        where.append(PENDING_SQL)
    if reason:
        where.append(f"({REASON_SQL}) = ?")
        args.append(reason)
    if q:
        where.append("(j.title LIKE ? OR j.company LIKE ? OR j.description LIKE ?)")
        args += [f"%{q}%"] * 3
    if min_score:
        where.append("COALESCE(j.final_score,0) >= ?")
        args.append(min_score)
    if loc:
        where.append("j.loc_class = ?")
        args.append(loc)
    if tier:
        if tier == "unknown":
            where.append("c.tier IS NULL")
        else:
            where.append("c.tier = ?")
            args.append(int(tier))
    if status:
        where.append("j.status = ?")
        args.append(status)
    if source:
        where.append("j.source_kind = ?" if source in ("ats", "portal") else "j.source = ?")
        args.append(source)
    if view == "applied":
        order = "j.status_at DESC"
    elif sort == "newest":
        order = "COALESCE(j.posted_at, j.first_seen) DESC, COALESCE(j.final_score,0) DESC"
    else:  # priority bucket → apply-by deadline → best match → newest
        order = """COALESCE(j.priority, 3) ASC,
                   (j.apply_by IS NOT NULL AND j.apply_by >= date('now','localtime')) DESC, j.apply_by ASC,
                   COALESCE(j.final_score,0) DESC, COALESCE(j.posted_at, j.first_seen) DESC"""
    sql = f"""SELECT {LIST_COLS} FROM jobs j LEFT JOIN companies c ON c.key=j.company_key
              WHERE {' AND '.join(where)} ORDER BY {order} LIMIT ? OFFSET ?"""
    c = conn()
    rows = [_row(r) for r in c.execute(sql, (*args, limit, offset))]
    total = c.execute(f"SELECT COUNT(*) n FROM jobs j LEFT JOIN companies c ON c.key=j.company_key WHERE {' AND '.join(where)}", args).fetchone()["n"]
    return {"total": total, "jobs": rows}


@app.get("/api/jobs/{job_id:path}/detail")
def job_detail(job_id: str):
    c = conn()
    r = c.execute("SELECT j.*, c.tier AS tier, c.tier_source AS tier_source, c.note AS company_note, c.salary_band AS company_band, c.type AS company_type "
                  "FROM jobs j LEFT JOIN companies c ON c.key=j.company_key WHERE j.id=?", (job_id,)).fetchone()
    if not r:
        raise HTTPException(404)
    d = _row(r)
    d["events"] = [dict(e) for e in c.execute("SELECT ts, type, data FROM events WHERE job_id=? ORDER BY id DESC", (job_id,))]
    return d


class StatusIn(BaseModel):
    status: str


class NotesIn(BaseModel):
    notes: str


@app.post("/api/jobs/{job_id:path}/status")
def set_status(job_id: str, body: StatusIn):
    if body.status not in STATUSES:
        raise HTTPException(400, "bad status")
    c = conn()
    cur = c.execute("UPDATE jobs SET status=?, status_at=? WHERE id=?", (body.status, db.now_iso(), job_id))
    if not cur.rowcount:
        raise HTTPException(404)
    db.log_event(c, job_id, "status", {"status": body.status})
    c.commit()
    try:
        ledger.export(c)
    except OSError:
        pass
    return {"ok": True}


@app.post("/api/jobs/{job_id:path}/notes")
def set_notes(job_id: str, body: NotesIn):
    c = conn()
    c.execute("UPDATE jobs SET notes=? WHERE id=?", (body.notes, job_id))
    c.commit()
    return {"ok": True}


@app.get("/api/pipeline")
def pipeline():
    c = conn()
    rows = [_row(r) for r in c.execute(
        f"SELECT {LIST_COLS} FROM jobs j LEFT JOIN companies c ON c.key=j.company_key WHERE j.status NOT IN ('new','skipped') ORDER BY j.status_at DESC")]
    return {s: [r for r in rows if r["status"] == s] for s in STATUSES if s not in ("new", "skipped")}


@app.get("/api/companies")
def companies_list():
    c = conn()
    rows = c.execute("""SELECT c.*, (SELECT COUNT(*) FROM jobs j WHERE j.company_key=c.key AND j.hidden=0 AND j.status='new') AS open_jobs
                        FROM companies c WHERE c.curated=1 OR open_jobs > 0 ORDER BY open_jobs DESC, c.tier IS NULL, c.tier, c.name""").fetchall()
    return [dict(r) for r in rows]


class TierIn(BaseModel):
    tier: int | None


@app.post("/api/companies/{key}/tier")
def set_tier(key: str, body: TierIn):
    c = conn()
    c.execute("UPDATE companies SET tier=?, tier_source='manual' WHERE key=?", (body.tier, key))
    c.commit()
    return {"ok": True}


@app.get("/api/runs")
def runs():
    c = conn()
    rs = [_row(r) for r in c.execute("SELECT id, started, finished, status, stats FROM runs ORDER BY id DESC LIMIT 20")]
    usage = [dict(r) for r in c.execute(
        """SELECT day, COUNT(*) calls, SUM(input_tokens) input_tokens, SUM(output_tokens) output_tokens,
                  ROUND(SUM(cost_usd),4) cost FROM llm_usage GROUP BY day ORDER BY day DESC LIMIT 14""")]
    return {"runs": rs, "usage": usage}


@app.get("/api/runs/{run_id}/log")
def run_log(run_id: int):
    r = conn().execute("SELECT log FROM runs WHERE id=?", (run_id,)).fetchone()
    return {"log": r["log"] if r else ""}


class RunIn(BaseModel):
    ats: bool = True
    linkedin: bool = True
    llm: bool = True
    portals: bool = True


@app.post("/api/run")
def start_run(body: RunIn):
    if _run["thread"] and _run["thread"].is_alive():
        raise HTTPException(409, "A run is already in progress")
    log = RunLog(echo=False)
    clear_filtered()  # Filtered out tab shows only what this run (and later reviews) filter out

    def target():
        try:
            run_pipeline(log=log, use_ats=body.ats, use_linkedin=body.linkedin, use_llm=body.llm, use_portals=body.portals)
        except Exception as e:  # already logged into runs table
            log(f"ERROR: {e}")

    _run["log"] = log
    _run["thread"] = threading.Thread(target=target, daemon=True)
    _run["thread"].start()
    return {"ok": True}


FILLABLE = ("greenhouse", "lever", "ashby", "smartrecruiters", "keka", "zoho", "workable", "recruitee", "external")


@app.post("/api/jobs/{job_id:path}/fill")
def fill_job(job_id: str):
    from jobhunter.browser import worker
    from jobhunter.formfill import fill_and_review
    r = conn().execute("SELECT company, source FROM jobs WHERE id=?", (job_id,)).fetchone()
    if not r:
        raise HTTPException(404)
    tid = worker().submit(f"Fill & Review: {r['company']}", fill_and_review, job_id)
    return {"task": tid}


@app.post("/api/jobs/{job_id:path}/naukri_apply")
def naukri_apply_job(job_id: str):
    from jobhunter.browser import worker
    from jobhunter.portals import naukri_apply
    r = conn().execute("SELECT company, source FROM jobs WHERE id=?", (job_id,)).fetchone()
    if not r or r["source"] != "naukri":
        raise HTTPException(400, "Not a Naukri job")
    tid = worker().submit(f"Apply on Naukri: {r['company']}", naukri_apply, job_id)
    return {"task": tid}


@app.get("/api/browser/tasks")
def browser_tasks():
    from jobhunter import browser
    if browser._worker is None:
        return {"tasks": []}
    return {"tasks": browser._worker.recent()}


@app.get("/api/browser/task/{tid}")
def browser_task(tid: str):
    from jobhunter import browser
    t = browser._worker.tasks.get(tid) if browser._worker else None
    if not t:
        raise HTTPException(404)
    return t


@app.get("/api/run/status")
def run_status():
    t = _run["thread"]
    return {"running": bool(t and t.is_alive()), "log": (_run["log"].lines[-200:] if _run["log"] else [])}


# ---------------- assisted applying (driven step by step from the chat) ----------------
class AgentIn(BaseModel):
    url: str | None = None
    bid: str | None = None
    fid: str | None = None
    values: dict | None = None
    path: str | None = None
    shot: bool = False


def _agent(fn, *args, timeout=120):
    import time
    from jobhunter.browser import worker
    w = worker()
    tid = w.submit(f"agent:{fn.__name__}", lambda wk, *a: fn(wk, *a), *args)
    t0 = time.time()
    while w.tasks[tid]["status"] in ("queued", "running") and time.time() - t0 < timeout:
        time.sleep(0.3)
    t = w.tasks[tid]
    if t["status"] != "done":
        raise HTTPException(500, t["message"] or t["status"])
    return t["message"]


@app.post("/api/agent/open")
def agent_open(body: AgentIn):
    from jobhunter import agent
    return _agent(agent.open_url, body.url)


@app.get("/api/agent/state")
def agent_state(shot: bool = False):
    from jobhunter import agent
    return _agent(agent.snapshot, shot)


@app.post("/api/agent/click")
def agent_click(body: AgentIn):
    from jobhunter import agent
    return _agent(agent.click, body.bid)


@app.post("/api/agent/fill")
def agent_fill(body: AgentIn):
    from jobhunter import agent
    return _agent(agent.fill, body.values or {})


@app.post("/api/agent/upload")
def agent_upload(body: AgentIn):
    from jobhunter import agent
    return _agent(agent.upload_resume, body.fid, body.path)


@app.post("/api/agent/switch")
def agent_switch():
    from jobhunter import agent
    return _agent(agent.switch_latest)


@app.post("/api/agent/close")
def agent_close():
    from jobhunter import agent
    return _agent(agent.close_current)


@app.post("/api/agent/page_text")
def agent_page_text(body: AgentIn):
    from jobhunter import agent
    return _agent(agent.page_text, body.url, timeout=180)


class RoleIn(BaseModel):
    role: str | None = None
    name: str | None = None
    exact: bool = False
    nth: int = 0
    items: list | None = None


@app.get("/api/agent/aria")
def agent_aria(max_chars: int = 7000):
    from jobhunter import agent
    return _agent(agent.aria, max_chars)


@app.get("/api/agent/links")
def agent_links(pattern: str = ".", scrolls: int = 0):
    from jobhunter import agent
    return _agent(agent.links, pattern, scrolls)


@app.post("/api/agent/click_role")
def agent_click_role(body: RoleIn):
    from jobhunter import agent
    return _agent(agent.click_role, body.role, body.name, body.exact, body.nth)


class TypeIn(BaseModel):
    role: str
    name: str
    text: str = ""
    press: str | None = None
    exact: bool = False
    nth: int = 0


@app.post("/api/agent/type_role")
def agent_type_role(body: TypeIn):
    from jobhunter import agent
    return _agent(agent.type_role, body.role, body.name, body.text, body.press, body.exact, body.nth)


@app.post("/api/agent/fill_label")
def agent_fill_label(body: RoleIn):
    from jobhunter import agent
    return _agent(agent.fill_label, body.items or [])


@app.get("/api/agent/frames")
def agent_frames():
    from jobhunter import agent
    return _agent(agent.frames)


@app.post("/api/agent/upload_any")
def agent_upload_any():
    from jobhunter import agent
    return _agent(agent.upload_any)


@app.post("/api/agent/li_read")
def agent_li_read(body: RoleIn):
    from jobhunter.browser import worker
    from jobhunter.portals import linkedin_read_jobs
    tid = worker().submit("Read LinkedIn job pages", linkedin_read_jobs, body.items or [])
    return {"task": tid}
