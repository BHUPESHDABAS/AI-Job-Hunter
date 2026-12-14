"""Type an answer into the Naukri chatbot and press Enter (<=100 chars); or click a chip. Shows the next question."""
import json, sys, urllib.request
API = "http://127.0.0.1:8765"
def call(p, b=None, get=False):
    r = urllib.request.Request(API + p, data=None if get else json.dumps(b or {}).encode(), headers={"Content-Type": "application/json"})
    return json.loads(urllib.request.urlopen(r, timeout=120).read())
ans = sys.argv[1]
st = call("/api/agent/state", get=True)
chip = [b for b in st["buttons"] if b["t"].strip().lower() == ans.lower()]
if chip:
    d = call("/api/agent/click", {"bid": chip[0]["b"]})
else:
    assert len(ans) <= 100, f"too long ({len(ans)})"
    ed = [f for f in st["fields"] if f["id"].startswith("jhe")]
    d = call("/api/agent/fill", {"values": {ed[0]["id"]: ans + "\n"}})
t = d["text"].replace("\n", " | ")
print(t[-500:]); print("CHIPS:", [b["t"] for b in d["buttons"]][:12]); print("BOX:", [f["id"] for f in d["fields"] if f["id"].startswith("jhe")])
