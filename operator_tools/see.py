"""Open a page in the live browser and print every job card on it so I can read them."""
import json, re, sys, time, urllib.request, urllib.parse
API="http://127.0.0.1:8765"
def call(p,b=None,get=False):
    r=urllib.request.Request(API+p,data=None if get else json.dumps(b or {}).encode(),headers={"Content-Type":"application/json"},method="GET" if get else "POST")
    return json.loads(urllib.request.urlopen(r,timeout=300).read())
url, pat = sys.argv[1], (sys.argv[2] if len(sys.argv)>2 else r"naukri\.com/job-listings-")
try: call("/api/agent/close")
except Exception: pass
call("/api/agent/open",{"url":url}); time.sleep(2)
d=call("/api/agent/links?"+urllib.parse.urlencode({"pattern":pat,"scrolls":4}),get=True)
print(d["url"][:120], "|", len(d["links"]), "cards")
for i,l in enumerate(d["links"]):
    c=re.sub(r"\n+"," | ",l["card"]); c=re.sub(r"\| Save$","",c)
    m=re.search(r"-(\d{12})",l["href"])
    print(f"{i:2} {m.group(1) if m else ''} {c[:330]}")
