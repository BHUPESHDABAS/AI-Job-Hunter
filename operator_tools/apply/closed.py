import json, sys, sqlite3, urllib.request
jid, why = sys.argv[1], sys.argv[2]
c = sqlite3.connect(__import__("os").path.join(__import__("os").environ.get("JOBHUNTER_DATA") or __import__("os").path.join(__import__("os").path.dirname(__import__("os").path.abspath(__file__)), "..", "..", "data"), "jobhunter.db"))
n = (c.execute("select notes from jobs where id=?", (jid,)).fetchone()[0] or "")
for path, body in ((f"/api/jobs/{jid}/notes", {"notes": (n + f"\nCLOSED: {why} (2026-12-11)").strip()}), (f"/api/jobs/{jid}/status", {"status": "skipped"})):
    urllib.request.urlopen(urllib.request.Request("http://127.0.0.1:8765" + path, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"}))
print("closed", jid)
