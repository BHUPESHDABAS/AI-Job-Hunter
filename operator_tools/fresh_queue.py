"""Freshness queue: what to apply to next, right after a pipeline run.

Order (user rules, 16 Dec 2026):
  1. jobs with UNDER 100 applicants first (unknown counts are treated as under 100 until probed)
  2. posted in the last 24 h before 1-3 days old (older ones only with --days)
  3. company score: pass (>= 60) before maybe (45-59) before unchecked; failed companies are left out (--all shows them)
  4. company tier, then fit score, then newest posting
Jobs past 100 applicants are kept, just after all the under-100 ones.

Usage:
  python operator_tools/fresh_queue.py [--days 3] [--all] [--probe 15] [--csv data/fresh_queue.csv]
    --probe N : open the top N jobs (LinkedIn / Naukri) in the dashboard's Chrome and read the live applicant count
                (stored in jobs.meta.applicants; 101 means "100+"). Re-probe after each run: counts change fast.
Run operator_tools/company_check.py --pending first so companies have a gate result.
"""
import csv
import json
import os
import re
import sqlite3
import sys
import time
import urllib.request
from datetime import date
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
ROOT = Path(__file__).resolve().parents[1]
DB = (Path(os.environ["JOBHUNTER_DATA"]) if os.environ.get("JOBHUNTER_DATA") else ROOT / "data") / "jobhunter.db"
API = "http://127.0.0.1:8765"
PENDING = "(j.status='shortlisted' OR (j.status='new' AND j.hidden=0))"
BIG_TECH = re.compile(r"(?i)\b(google|alphabet|meta|facebook|amazon|aws|apple|netflix|microsoft|nvidia)\b")


def call(path, body=None, get=False):
    req = urllib.request.Request(API + path, data=None if get else json.dumps(body or {}).encode(),
                                 headers={"Content-Type": "application/json"}, method="GET" if get else "POST")
    return json.loads(urllib.request.urlopen(req, timeout=150).read())


def applicants_from_text(t: str):
    """LinkedIn: 'Over 100 people clicked apply' / '45 people clicked apply' / '23 applicants'. Naukri: 'Applicants: 100+'."""
    if re.search(r"(?i)over 100 (people clicked apply|applicants)|Applicants:\s*100\+", t):
        return 101
    m = re.search(r"(?i)(\d+) (?:people clicked apply|applicants)", t) or re.search(r"Applicants:\s*(\d+)", t)
    return int(m.group(1)) if m else None


def probe(conn, job):
    url = job["url"] if job["source"] in ("linkedin", "naukri") else None
    if not url:
        return None
    call("/api/agent/open", {"url": url})
    time.sleep(3)
    st = call("/api/agent/state", get=True)
    n = applicants_from_text(st.get("text", ""))
    closed = bool(re.search(r"No longer accepting applications|Not currently accepting|This job (has )?expired", st.get("text", "")))
    if st.get("tabs", 1) > 1:
        call("/api/agent/close")
    meta = json.loads(job["meta"] or "{}")
    meta.update({"applicants": n, "applicants_at": time.strftime("%Y-%m-%dT%H:%M"), "closed_seen": closed or None})
    conn.execute("UPDATE jobs SET meta=? WHERE id=?", (json.dumps(meta), job["id"]))
    conn.commit()
    return n, closed


def load(conn, days, include_failed):
    rows = conn.execute(f"""
        SELECT j.id, j.source, j.company, j.title, j.location, j.url, j.posted_at, j.final_score, j.exp_min, j.meta,
               c.tier, c.gate, c.gate_why, c.gate_score, c.li_dtu
        FROM jobs j LEFT JOIN companies c ON c.key=j.company_key
        WHERE {PENDING} AND j.posted_at >= date('now', ?)""", (f"-{days} days",)).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        if d["gate"] == "fail" and not include_failed:
            continue
        meta = json.loads(d["meta"] or "{}")
        d["applicants"] = meta.get("applicants")
        d["closed_seen"] = meta.get("closed_seen")
        age = (date.today() - date.fromisoformat(d["posted_at"][:10])).days if d["posted_at"] else 9
        d["age"] = age
        tier = 0 if BIG_TECH.search(d["company"] or "") else (d["tier"] or 4)
        gate_rank = {"pass": 0, "maybe": 1, None: 2, "unknown": 2, "fail": 3}.get(d["gate"], 2)
        over = 1 if (d["applicants"] or 0) > 100 else 0
        d["key"] = (1 if d["closed_seen"] else 0, over, 0 if age <= 1 else 1, gate_rank, tier, -(d["final_score"] or 0), -age)
        d["tier_label"] = "BigTech" if tier == 0 else ("Unrated" if tier == 4 else f"Tier {tier}")
        out.append(d)
    return sorted(out, key=lambda d: d["key"])


def main(argv):
    days = int(argv[argv.index("--days") + 1]) if "--days" in argv else 3
    n_probe = int(argv[argv.index("--probe") + 1]) if "--probe" in argv else 0
    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row
    jobs = load(conn, days, "--all" in argv)
    if n_probe:
        for j in [j for j in jobs if j["source"] in ("linkedin", "naukri")][:n_probe]:
            try:
                n, closed = probe(conn, j)
                print(f"  probed {j['company'][:24]:24} -> {'CLOSED' if closed else ('100+' if n == 101 else n)}")
            except Exception as e:
                print(f"  probe failed {j['id']}: {e}")
        jobs = load(conn, days, "--all" in argv)
    print(f"{len(jobs)} pending jobs posted in the last {days} days\n")
    print(f"  # {'applicants':10} {'age':4} {'company':10} {'tier':8} {'score':5} {'company':24} {'title':40} id")
    for i, j in enumerate(jobs, 1):
        a = "closed" if j["closed_seen"] else ("100+" if j["applicants"] == 101 else ("?" if j["applicants"] is None else j["applicants"]))
        print(f"{i:3} {str(a):10} {str(j['age'])+'d':4} {(str(j['gate'] or '-') + (f" {j['gate_score']:.0f}" if j.get('gate_score') is not None else '')):10} {j['tier_label']:8} {j['final_score'] or 0:5.0f} "
              f"{(j['company'] or '')[:24]:24} {(j['title'] or '')[:40]:40} {j['id']}"
              + (f"  [DTU alumni {j['li_dtu']}]" if j.get("li_dtu") else ""))
    if "--csv" in argv:
        path = argv[argv.index("--csv") + 1]
        with open(path, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["id", "company", "title", "location", "posted", "age", "applicants", "gate", "gate_why", "tier", "score", "dtu_alumni", "url"])
            for j in jobs:
                w.writerow([j["id"], j["company"], j["title"], j["location"], j["posted_at"], j["age"], j["applicants"], j["gate"],
                            j["gate_why"], j["tier_label"], j["final_score"], j.get("li_dtu"), j["url"]])


if __name__ == "__main__":
    main(sys.argv[1:])
