"""Operator sweep: open Naukri searches in the live browser, collect every job card, show what's new vs the DB."""
import json, re, sqlite3, sys, time, urllib.request, urllib.parse
API="http://127.0.0.1:8765"
OUT=__import__("os").path.join(__import__("os").path.abspath(__import__("os").path.join(__import__("os").path.dirname(__import__("os").path.abspath(__file__)), "..")), "operator_tools/nk_sweep.json")
def call(p,b=None,get=False):
    r=urllib.request.Request(API+p,data=None if get else json.dumps(b or {}).encode(),headers={"Content-Type":"application/json"},method="GET" if get else "POST")
    return json.loads(urllib.request.urlopen(r,timeout=300).read())
con=sqlite3.connect(__import__("os").path.join(__import__("os").environ.get("JOBHUNTER_DATA") or __import__("os").path.join(__import__("os").path.dirname(__import__("os").path.abspath(__file__)), "..", "data"), "jobhunter.db"))
st={r[0]:(r[1],r[2]) for r in con.execute("SELECT ext_id,status,dedupe_key FROM jobs WHERE source='naukri'")}
applied_keys={r[0] for r in con.execute("SELECT dedupe_key FROM jobs WHERE status IN ('applied','recruiter_call','interviewing','offer','rejected') AND dedupe_key IS NOT NULL")}
try: allj=json.load(open(OUT))
except Exception: allj={}
pages=int(sys.argv[1]); urls=sys.argv[2:]
for base in urls:
    for pg in range(1,pages+1):
        u=re.sub(r"(-jobs(?:-in-[a-z-]+)?)(\?|$)", lambda m: m.group(1)+("" if pg==1 else f"-{pg}")+m.group(2), base, count=1)
        try: call("/api/agent/close")
        except Exception: pass
        call("/api/agent/open",{"url":u}); time.sleep(2)
        d=call("/api/agent/links?"+urllib.parse.urlencode({"pattern":r"naukri\.com/job-listings-","scrolls":3}),get=True)
        n=0
        for l in d["links"]:
            m=re.search(r"-(\d{12})(?:\?|$)",l["href"])
            if not m or m.group(1) in allj: continue
            allj[m.group(1)]={"href":l["href"].split("?")[0],"card":l["card"],"from":base}; n+=1
        print(f"{u[:95]} → {len(d['links'])} cards, {n} new")
        if len(d["links"])<15: break
json.dump(allj,open(OUT,"w"))
print("total unique:",len(allj))
