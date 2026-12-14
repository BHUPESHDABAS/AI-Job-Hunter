"""Click a job card on the current LinkedIn results page (by its title) and print the job id + key JD lines."""
import json, re, sys, time, urllib.request, urllib.parse
API="http://127.0.0.1:8765"
def call(p,b=None,get=False):
    r=urllib.request.Request(API+p,data=None if get else json.dumps(b or {}).encode(),headers={"Content-Type":"application/json"},method="GET" if get else "POST")
    return json.loads(urllib.request.urlopen(r,timeout=300).read())
for name in sys.argv[1:]:
    try: d=call("/api/agent/click_role",{"role":"button","name":name,"exact":False})
    except Exception as e: print("NOT FOUND:",name); continue
    time.sleep(1.5)
    st=call("/api/agent/state",get=True); m=re.search(r"currentJobId=(\d+)",st["url"])
    t=st["text"]; exp=re.findall(r"[^.|\n]{0,50}\b\d+\s*\+?\s*(?:-|–|to)?\s*\d*\s*\+?\s*(?:years|yrs)[^.|\n]{0,40}",t,re.I)[:3]
    print(f"{m.group(1) if m else '?'} :: {name[:50]} :: EA={'Easy Apply' in t[:3000]} :: {exp}")
