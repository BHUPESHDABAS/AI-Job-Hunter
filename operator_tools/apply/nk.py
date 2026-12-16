"""Apply to one Naukri job: open → click Apply → report success or the questionnaire."""
import json, sqlite3, sys, urllib.request, urllib.parse, re
API = "http://127.0.0.1:8765"
LAST = __import__("os").path.join(__import__("os").path.abspath(__import__("os").path.join(__import__("os").path.dirname(__import__("os").path.abspath(__file__)), "..", "..")), "operator_tools/apply/last.json")
def call(path, body=None):
    req = urllib.request.Request(API + path, data=json.dumps(body or {}).encode(), headers={"Content-Type": "application/json"})
    return json.loads(urllib.request.urlopen(req, timeout=180).read())
jid = sys.argv[1]
con = sqlite3.connect(__import__("os").path.join(__import__("os").environ.get("JOBHUNTER_DATA") or __import__("os").path.join(__import__("os").path.dirname(__import__("os").path.abspath(__file__)), "..", "..", "data"), "jobhunter.db"))
url, comp, title = con.execute("SELECT url, company, title FROM jobs WHERE id=?", (jid,)).fetchone()
try: call("/api/agent/close")
except Exception: pass
d = call("/api/agent/open", {"url": url})
b = [x for x in d["buttons"] if x["t"] == "Apply"]
if not b:
    print(f"{comp} | {title}: no Apply button →", [x["t"] for x in d["buttons"] if "appl" in x["t"].lower() or "company" in x["t"].lower()]); sys.exit(0)
d = call("/api/agent/click", {"bid": b[0]["b"]})
json.dump(d, open(LAST, "w"))
txt = d["text"].replace("\n", " | ")
if re.search(r"Applied to \"|successfully applied|You have applied", txt, re.I):
    call(f"/api/jobs/{urllib.parse.quote(jid, safe='')}/status", {"status": "applied"})
    print(f"✅ APPLIED: {comp} | {title}")
else:
    print(f"⏸ QUESTIONS: {comp} | {title}\nURL: {d['url'][:120]}\nTEXT: {txt[:1200]}")
    for f in d["fields"]:
        print(f"  [{f['id']}] {f.get('type')}{' *' if f.get('required') else ''} :: {f.get('label','')[:90]}" + (f" opts={f['options'][:10]}" if f.get("options") else ""))
    print("BUTTONS" + (" (dialog)" if d.get("buttons_in_dialog") else "") + ":", " · ".join(x["t"][:40] for x in d["buttons"][:40]))
