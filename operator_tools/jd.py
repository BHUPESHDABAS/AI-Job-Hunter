"""Open a Naukri job (id or url) in the live browser; print the JD essentials and the apply buttons."""
import json, re, sys, time, urllib.request
API="http://127.0.0.1:8765"
def call(p,b=None,get=False):
    r=urllib.request.Request(API+p,data=None if get else json.dumps(b or {}).encode(),headers={"Content-Type":"application/json"},method="GET" if get else "POST")
    return json.loads(urllib.request.urlopen(r,timeout=300).read())
a=sys.argv[1]; url=a if a.startswith("http") else f"https://www.naukri.com/job-listings-{a}"
try: call("/api/agent/close")
except Exception: pass
d=call("/api/agent/open",{"url":url})
json.dump(d,open(__import__("os").path.join(__import__("os").path.abspath(__import__("os").path.join(__import__("os").path.dirname(__import__("os").path.abspath(__file__)), "..")), "operator_tools/apply/last.json"),"w"))
t=d.get("text","")
i=t.find("Job description"); head=t[:t.find("Job highlights")] if "Job highlights" in t else t[:600]
print("URL:", d["url"][:110]); print("HEAD:", re.sub(r"\s*\n\s*"," | ",head)[-420:])
print("JD:", re.sub(r"\s*\n\s*"," | ",t[i:i+1500]))
print("APPLY:", [b["t"] for b in d["buttons"] if re.match(r"^(Apply|Applied|Apply on company site|I am interested)",b["t"])])
