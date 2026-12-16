import json
import sqlite3
from datetime import datetime, timezone

from .config import DATA_DIR, SYNCED

DB_PATH = DATA_DIR / "jobhunter.db"
LOCK_PATH = DATA_DIR / "in_use.json"

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
  id TEXT PRIMARY KEY,
  source TEXT NOT NULL,
  source_kind TEXT NOT NULL,          -- ats | portal
  ext_id TEXT,
  company TEXT, company_key TEXT,
  title TEXT, location TEXT, loc_class TEXT, remote INTEGER,
  url TEXT, apply_url TEXT,
  description TEXT,
  posted_at TEXT, first_seen TEXT, last_seen TEXT,
  salary_text TEXT,
  meta TEXT,
  exp_min REAL, exp_max REAL,
  rule_score REAL, rule_breakdown TEXT, flags TEXT,
  hidden INTEGER DEFAULT 0, hide_reason TEXT,
  dedupe_key TEXT, duplicate_of TEXT,
  llm_score REAL, llm TEXT, llm_at TEXT,
  final_score REAL,
  status TEXT DEFAULT 'new', status_at TEXT, notes TEXT
);
CREATE INDEX IF NOT EXISTS ix_jobs_status ON jobs(status);
CREATE INDEX IF NOT EXISTS ix_jobs_dedupe ON jobs(dedupe_key);
CREATE INDEX IF NOT EXISTS ix_jobs_company ON jobs(company_key);

CREATE TABLE IF NOT EXISTS companies (
  key TEXT PRIMARY KEY,
  name TEXT, tier INTEGER, tier_source TEXT, type TEXT,
  ats TEXT, ats_id TEXT, careers_url TEXT,
  salary_band TEXT, note TEXT, aliases TEXT,
  curated INTEGER DEFAULT 0,
  discovered_at TEXT, updated_at TEXT
);

CREATE TABLE IF NOT EXISTS runs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  started TEXT, finished TEXT, status TEXT, stats TEXT, log TEXT
);

CREATE TABLE IF NOT EXISTS llm_usage (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts TEXT, day TEXT, model TEXT, purpose TEXT,
  input_tokens INTEGER, output_tokens INTEGER, cache_tokens INTEGER,
  cost_usd REAL, ok INTEGER
);

CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  job_id TEXT, ts TEXT, type TEXT, data TEXT
);

CREATE TABLE IF NOT EXISTS kv (k TEXT PRIMARY KEY, v TEXT);

-- referral leads found by operator_tools/referrals.py; messages are drafts the user sends themselves
CREATE TABLE IF NOT EXISTS referrals (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  job_id TEXT, company_key TEXT, name TEXT, profile_url TEXT, headline TEXT,
  degree TEXT, mutuals INTEGER, kind TEXT, score REAL,
  message TEXT, status TEXT DEFAULT 'drafted', created_at TEXT, updated_at TEXT, notes TEXT,
  UNIQUE(job_id, profile_url)
);
"""


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def today() -> str:
    # local calendar day — budgets reset at local midnight
    return datetime.now().strftime("%Y-%m-%d")


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, timeout=30, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    # In a cloud-synced folder the database must be a single self-contained file: WAL keeps recent writes in
    # side files (-wal/-shm) that sync tools can copy half-written. Locally, WAL lets tools read while the server writes.
    conn.execute("PRAGMA journal_mode=DELETE" if SYNCED else "PRAGMA journal_mode=WAL")
    return conn


def claim(force=False):
    """Mark the shared data folder as in use by this machine. Refuses (returns the other holder) if another
    machine marked it in the last 12 h; a stale or same-machine mark is taken over. Released by release()."""
    import os
    import socket
    host = socket.gethostname()
    if LOCK_PATH.exists() and not force:
        try:
            cur = json.loads(LOCK_PATH.read_text(encoding="utf-8"))
            age_h = (datetime.now(timezone.utc) - datetime.fromisoformat(cur["since"])).total_seconds() / 3600
            if cur.get("host") != host and age_h < 12:
                return cur
        except (ValueError, KeyError, OSError):
            pass
    LOCK_PATH.write_text(json.dumps({"host": host, "pid": os.getpid(), "since": now_iso()}), encoding="utf-8")
    return None


def release():
    import socket
    try:
        if json.loads(LOCK_PATH.read_text(encoding="utf-8")).get("host") == socket.gethostname():
            LOCK_PATH.unlink()
    except (OSError, ValueError):
        pass


def init() -> None:
    conn = connect()
    conn.executescript(SCHEMA)
    jcols = {r["name"] for r in conn.execute("PRAGMA table_info(jobs)")}
    if "apply_by" not in jcols:
        conn.execute("ALTER TABLE jobs ADD COLUMN apply_by TEXT")
    if "priority" not in jcols:
        conn.execute("ALTER TABLE jobs ADD COLUMN priority INTEGER")
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(companies)")}
    if "discover_tried_at" not in cols:
        conn.execute("ALTER TABLE companies ADD COLUMN discover_tried_at TEXT")
        conn.execute("UPDATE companies SET discover_tried_at=COALESCE(discovered_at, updated_at) WHERE curated=1")
    # company check (operator_tools/company_check.py): size / employee reviews / stage → gate pass|fail|unknown
    for col, typ in (("li_size", "TEXT"), ("li_members", "INTEGER"), ("li_engineers", "INTEGER"), ("ab_employees", "TEXT"),
                     ("ab_rating", "REAL"), ("ab_reviews", "INTEGER"), ("ab_job_security", "REAL"), ("ab_wlb", "REAL"),
                     ("emp_est", "INTEGER"), ("stage", "TEXT"), ("gate", "TEXT"), ("gate_why", "TEXT"), ("checked_at", "TEXT"),
                     ("li_url", "TEXT"), ("ab_url", "TEXT"), ("li_founded", "INTEGER"), ("li_type", "TEXT"), ("li_dtu", "INTEGER"),
                     ("gd_url", "TEXT"), ("gd_rating", "REAL"), ("gd_reviews", "INTEGER"), ("li_id", "TEXT"), ("gate_score", "REAL")):
        if col not in cols:
            conn.execute(f"ALTER TABLE companies ADD COLUMN {col} {typ}")
    conn.commit()
    conn.close()


def kv_get(conn, k, default=None):
    row = conn.execute("SELECT v FROM kv WHERE k=?", (k,)).fetchone()
    return json.loads(row["v"]) if row else default


def kv_set(conn, k, v):
    conn.execute("INSERT INTO kv(k,v) VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", (k, json.dumps(v)))
    conn.commit()


def log_event(conn, job_id, type_, data=None):
    conn.execute(
        "INSERT INTO events(job_id, ts, type, data) VALUES(?,?,?,?)",
        (job_id, now_iso(), type_, json.dumps(data) if data is not None else None),
    )


def llm_spent_today(conn) -> float:
    row = conn.execute("SELECT COALESCE(SUM(cost_usd),0) s FROM llm_usage WHERE day=?", (today(),)).fetchone()
    return float(row["s"] or 0)


def upsert_job(conn, job: dict, seen_at: str) -> bool:
    """Insert or refresh a job. Returns True if it is new."""
    row = conn.execute("SELECT id, meta FROM jobs WHERE id=?", (job["id"],)).fetchone()
    if row and job.get("meta"):  # merge, never drop keys learned earlier (cover_letter, full_desc, ...)
        old = json.loads(row["meta"]) if row["meta"] else {}
        meta = json.dumps({**old, **{k: v for k, v in job["meta"].items() if v is not None}})
    else:
        meta = json.dumps(job.get("meta")) if job.get("meta") else None
    if row:
        conn.execute(
            """UPDATE jobs SET last_seen=?, title=?, location=COALESCE(?, location), url=COALESCE(?,url),
                 apply_url=COALESCE(?,apply_url),
                 description=CASE WHEN length(COALESCE(?,'')) > length(COALESCE(description,'')) THEN ? ELSE description END,
                 posted_at=COALESCE(posted_at, ?), salary_text=COALESCE(?, salary_text),
                 meta=COALESCE(?, meta), remote=COALESCE(?, remote),
                 hidden=CASE WHEN hide_reason='closed' THEN 0 ELSE hidden END,
                 hide_reason=CASE WHEN hide_reason='closed' THEN NULL ELSE hide_reason END
               WHERE id=?""",
            # location is only refreshed when we fetched full details (list views can be vague, e.g. "2 Locations")
            (seen_at, job["title"], job.get("location") if job.get("description") else None, job.get("url"), job.get("apply_url"),
             job.get("description"), job.get("description"), job.get("posted_at"), job.get("salary_text"),
             meta, job.get("remote"), job["id"]),
        )
        return False
    conn.execute(
        """INSERT INTO jobs(id, source, source_kind, ext_id, company, company_key, title, location, remote,
             url, apply_url, description, posted_at, first_seen, last_seen, salary_text, meta)
           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (job["id"], job["source"], job["source_kind"], job.get("ext_id"), job.get("company"), job.get("company_key"),
         job["title"], job.get("location"), job.get("remote"), job.get("url"), job.get("apply_url"),
         job.get("description"), job.get("posted_at"), seen_at, seen_at, job.get("salary_text"), meta),
    )
    return True
