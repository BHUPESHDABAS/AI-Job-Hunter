"""Record the jobs I applied to by hand (operator mode) in the dashboard DB as applied."""
import json, re, sys
sys.path.insert(0, __import__("os").path.abspath(__import__("os").path.join(__import__("os").path.dirname(__import__("os").path.abspath(__file__)), "..")))
from jobhunter import db, ledger
from jobhunter.scoring import company_key
conn = db.connect(); now = db.now_iso()
seen = json.load(open(__import__("os").path.join(__import__("os").path.abspath(__import__("os").path.join(__import__("os").path.dirname(__import__("os").path.abspath(__file__)), "..")), "operator_tools/scan_seen.json")))
n = 0
for line in open(__import__("os").path.join(__import__("os").path.abspath(__import__("os").path.join(__import__("os").path.dirname(__import__("os").path.abspath(__file__)), "..")), "operator_tools/operator_log.jsonl")):
    e = json.loads(line)
    if e["result"] != "applied": continue
    jid = "naukri:" + e["id"]
    card = (seen.get(e["id"], {}).get("card") or "").split(" | ")
    title, company = (card[0], card[1]) if len(card) > 1 else (e["title"].split(" | ")[0], e["title"].split(" | ")[1] if " | " in e["title"] else "")
    loc = next((c for c in card if re.search(r"Noida|Gurugram|Gurgaon|Delhi|Remote|NCR", c)), None)
    db.upsert_job(conn, {"id": jid, "source": "naukri", "source_kind": "portal", "ext_id": e["id"], "company": company,
                         "company_key": company_key(company) if company else None, "title": title, "location": loc,
                         "url": f"https://www.naukri.com/job-listings-{e['id']}", "meta": {"operator": True}}, now)
    conn.execute("UPDATE jobs SET status='applied', status_at=?, notes=coalesce(notes,'')||? WHERE id=? AND status!='applied'",
                 (now, "\nApplied by Claude in operator mode (live Naukri).", jid)); n += 1
conn.commit(); ledger.export(conn)
print("synced", n, "| applied today:", conn.execute("SELECT COUNT(*) FROM jobs WHERE status='applied' AND date(status_at)=date('now','localtime')").fetchone()[0])
