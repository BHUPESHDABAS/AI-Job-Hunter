"""Compact CLI over the dashboard's agent API (server must be running: .venv/bin/python -m jobhunter serve). Usage:
  ag.py open <job_id|linkedin numeric id>   ag.py go <job_id>  (opens saved careers link)   ag.py state [shot]
  ag.py click "<button text>" [nth]          ag.py fill '{"jh3":"value"}'   ag.py upload <field_id>   ag.py uploadany
  ag.py role <role> "<name>" [exact]         ag.py label '[{"label":"First name","value":"..."}]'
  ag.py type <role> "<name>" "<text>" [Key] [nth]   ag.py aria [chars]   ag.py switch   ag.py mark <job_id> <status>
"""
import json, os, sqlite3, sys, urllib.request, urllib.parse
sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # Windows consoles default to cp1252
API = "http://127.0.0.1:8765"
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DB = os.path.join(os.environ.get("JOBHUNTER_DATA") or os.path.join(ROOT, "data"), "jobhunter.db")
LAST = os.path.join(os.path.dirname(os.path.abspath(__file__)), "last.json")

def call(path, body=None, method="POST"):
    req = urllib.request.Request(API + path, data=json.dumps(body or {}).encode() if method == "POST" else None,
                                 headers={"Content-Type": "application/json"}, method=method)
    with urllib.request.urlopen(req, timeout=180) as r:
        return json.loads(r.read())

def open_url(url):
    # On Windows, closing the last tab closes Chrome; the server relaunches it on the next call.
    try:
        return call("/api/agent/open", {"url": url})
    except Exception:
        return call("/api/agent/open", {"url": url})

def show(d):
    json.dump(d, open(LAST, "w", encoding="utf-8"))
    print("URL:", d.get("url", "")[:140], "| tabs:", d.get("tabs"))
    if d.get("error"): print("ERROR:", d["error"])
    if d.get("filled") is not None: print("FILLED:", d.get("filled"), "FAILED:", d.get("failed"))
    print("TEXT:", (d.get("text") or "")[:900].replace("\n", " | "))
    for f in d.get("fields", []):
        print(f"  [{f['id']}] {f.get('type')}{'/'+f['role'] if f.get('role') else ''}{' *' if f.get('required') else ''} :: {f.get('label','')[:80]}"
              + (f" = {f['value'][:40]!r}" if f.get("value") else "") + (f" opts={f['options'][:8]}" if f.get("options") else ""))
    print("BUTTONS" + (" (dialog)" if d.get("buttons_in_dialog") else "") + ":", " · ".join(b["t"][:40] for b in d.get("buttons", [])[:45]))
    if d.get("shot"): print("SHOT:", d["shot"])

cmd, args = sys.argv[1], sys.argv[2:]
if cmd == "open":
    if args[0].isdigit():  # bare LinkedIn job id found while browsing live
        url = f"https://www.linkedin.com/jobs/view/{args[0]}/"
    else:
        url = sqlite3.connect(DB).execute("SELECT url FROM jobs WHERE id=?", (args[0],)).fetchone()[0]
    try: call("/api/agent/close")
    except Exception: pass
    show(open_url(url))
elif cmd == "go":   # open the saved direct careers link (falls back to apply_url, then the job URL)
    con = sqlite3.connect(DB)
    url = con.execute("SELECT coalesce(json_extract(meta,'$.careers_direct'), json_extract(meta,'$.apply_url'), url) FROM jobs WHERE id=?", (args[0],)).fetchone()[0]
    for _ in range(3):
        try: call("/api/agent/close")
        except Exception: break
    show(open_url(url))
elif cmd == "state":
    show(call("/api/agent/state" + ("?shot=true" if args else ""), method="GET"))
elif cmd == "click":
    last = json.load(open(LAST, encoding="utf-8")); want = args[0].lower(); nth = int(args[1]) if len(args) > 1 else 0
    hits = [b for b in last.get("buttons", []) if b["t"].lower() == want] or [b for b in last.get("buttons", []) if want in b["t"].lower()]
    if len(hits) <= nth: print("NO BUTTON matching", args[0]); sys.exit(1)
    show(call("/api/agent/click", {"bid": hits[nth]["b"]}))
elif cmd == "fill":
    show(call("/api/agent/fill", {"values": json.loads(args[0])}))
elif cmd == "upload":
    show(call("/api/agent/upload", {"fid": args[0]}))
elif cmd == "switch":
    show(call("/api/agent/switch"))
elif cmd == "mark":
    print(call(f"/api/jobs/{urllib.parse.quote(args[0], safe='')}/status", {"status": args[1]}))
elif cmd == "aria":
    d = call("/api/agent/aria", method="GET"); print("URL:", d["url"][:140], "| tabs:", d["tabs"]); print(d["aria"][: int(args[0]) if args else 4000])
elif cmd == "role":   # ag.py role button "Apply Now" [exact]
    d = call("/api/agent/click_role", {"role": args[0], "name": args[1], "exact": len(args) > 2}); print("URL:", d["url"][:140], "| tabs:", d["tabs"]); print(d["aria"][:3500])
elif cmd == "label":  # ag.py label '[{"label":"First name","value":"..."}]'
    d = call("/api/agent/fill_label", {"items": json.loads(args[0])}); print("RESULTS:", d["results"]); print(d["aria"][:2500])
elif cmd == "type":   # ag.py type textbox "School or University" "Delhi Technological" [Enter] [nth]
    d = call("/api/agent/type_role", {"role": args[0], "name": args[1], "text": args[2],
                                      "press": (args[3] or None) if len(args) > 3 else None, "exact": True,
                                      "nth": int(args[4]) if len(args) > 4 else 0})
    print("URL:", d["url"][:140], "| tabs:", d["tabs"]); print(d["aria"][-6000:])
elif cmd == "uploadany":
    d = call("/api/agent/upload_any"); print("UPLOADED:", d.get("uploaded")); print(d["aria"][:2000])
