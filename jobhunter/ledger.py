"""Job ledger: a spreadsheet (CSV) of every job the system has ever considered and what happened to it.

The database stays the source of truth; this sheet mirrors it after each run and each status change so you can
open it in Excel/Numbers/Google Sheets. A job already in the ledger is never shown to you as new again:
re-fetches update the same row, and reposts of a job you applied to or skipped are hidden as "already considered".
"""
import csv

from . import db
from .config import DATA_DIR

LEDGER = DATA_DIR / "job_ledger.csv"
APPLIED_STATES = ("applied", "recruiter_call", "interviewing", "offer", "rejected")
COLS = ["job_id", "source", "company", "title", "location", "posted_at", "first_seen", "decision", "status",
        "status_at", "priority", "score", "reason", "url"]


def decision(r) -> tuple[str, str]:
    st = r["status"]
    if st in APPLIED_STATES:
        return "Applied", ""
    if st == "skipped":
        return "Skipped", (r["notes"] or "").split("\n")[0][:160]
    if st == "shortlisted":
        return "Pending (shortlisted)", (r["notes"] or "").split("\n")[-1][:160]
    if r["hidden"]:
        return "Filtered out", r["hide_reason"] or ""
    return "Pending", ""


def export(conn=None) -> int:
    own = conn is None
    conn = conn or db.connect()
    rows = conn.execute(
        """SELECT id, source, company, title, location, posted_at, first_seen, status, status_at, priority,
                  final_score, hidden, hide_reason, notes, url FROM jobs ORDER BY first_seen DESC, id""").fetchall()
    tmp = LEDGER.with_suffix(".tmp")
    with open(tmp, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(COLS)
        for r in rows:
            dec, why = decision(r)
            w.writerow([r["id"], r["source"], r["company"], r["title"], r["location"], (r["posted_at"] or "")[:10],
                        (r["first_seen"] or "")[:10], dec, r["status"], (r["status_at"] or "")[:10], r["priority"] or "",
                        round(r["final_score"] or 0), why, r["url"]])
    tmp.replace(LEDGER)
    if own:
        conn.close()
    return len(rows)
