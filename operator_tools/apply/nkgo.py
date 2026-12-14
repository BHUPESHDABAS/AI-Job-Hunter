"""nkgo.py <naukri id>: open a Naukri job, click 'Apply on company site', land on the company tab and show it."""
import json,sys,urllib.request,subprocess
API="http://127.0.0.1:8765"; LAST=__file__.rsplit("/",1)[0]+"/last.json"
def call(p,b=None,get=False):
    r=urllib.request.Request(API+p,data=None if get else json.dumps(b or {}).encode(),headers={"Content-Type":"application/json"},method="GET" if get else "POST")
    return json.loads(urllib.request.urlopen(r,timeout=200).read())
for _ in range(4):
    try: call("/api/agent/close")
    except Exception: break
d=call("/api/agent/open",{"url":f"https://www.naukri.com/job-listings-{sys.argv[1]}"})
t=d["text"]; i=t.find("Search jobs here"); print("NAUKRI:", t[i+16:i+260].replace("\n"," | "))
b=[x for x in d["buttons"] if x["t"]=="Apply on company site"]
if not b: print("NO COMPANY-SITE BUTTON:", [x["t"] for x in d["buttons"] if "ppl" in x["t"]]); sys.exit()
call("/api/agent/click",{"bid":b[0]["b"]})
d=call("/api/agent/switch"); json.dump(d,open(LAST,"w"))
print("URL:", d["url"][:160], "| tabs:", d["tabs"]); print("TEXT:", d["text"][:1500].replace("\n"," | "))
for f in d["fields"]: print(f"  [{f['id']}] {f.get('type')}{' *' if f.get('required') else ''} :: {f.get('label','')[:80]}")
print("BUTTONS:", " · ".join(x["t"][:40] for x in d["buttons"][:40]))
