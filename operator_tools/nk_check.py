"""Open Naukri search pages in the agent browser, pull job IDs from result links, compare with DB."""
import json, re, sqlite3, sys, time, urllib.request
API="http://127.0.0.1:8765"
def call(p,b=None,get=False):
    r=urllib.request.Request(API+p,data=None if get else json.dumps(b or {}).encode(),headers={"Content-Type":"application/json"},method="GET" if get else "POST")
    return json.loads(urllib.request.urlopen(r,timeout=180).read())
con=sqlite3.connect(__import__("os").path.join(__import__("os").environ.get("JOBHUNTER_DATA") or __import__("os").path.join(__import__("os").path.dirname(__import__("os").path.abspath(__file__)), "..", "data"), "jobhunter.db"))
have={r[0]:r[1:] for r in con.execute("SELECT ext_id,status,hidden,coalesce(hide_reason,''),date(first_seen) FROM jobs WHERE source='naukri'")}
def slug(k): return re.sub(r"[^a-z0-9]+","-",k.lower()).strip("-")
out={}
for spec in sys.argv[1:]:
    k,extra=(spec.split("|")+[""])[:2]
    url=f"https://www.naukri.com/{slug(k)}-jobs-in-delhi-ncr?jobAge=1&sort=f{extra}"
    try: call("/api/agent/close")
    except Exception: pass
    call("/api/agent/open",{"url":url}); time.sleep(3)
    ids=[]
    for _ in range(3):
        a=call("/api/agent/type_role",{"role":"keyboard","name":"","text":"","press":"End"})["aria"]
        ids+= re.findall(r'/job-listings-[^\s"]*?-(\d{12})',a)
    st=call("/api/agent/state",get=True)
    cnt=re.search(r'(\d+)\s*-\s*(\d+)\s+of\s+(\d+)',st.get("text",""))
    ids=list(dict.fromkeys(ids))
    miss=[i for i in ids if i not in have]
    print(f"{k}{extra}: page shows {cnt.group(0) if cnt else '?'} | ids read {len(ids)} | in DB {len(ids)-len(miss)} | MISSING {len(miss)} {miss[:8]}")
    out[spec]={"ids":ids,"missing":miss}
json.dump(out,open(__import__("os").path.join(__import__("os").path.abspath(__import__("os").path.join(__import__("os").path.dirname(__import__("os").path.abspath(__file__)), "..")), "operator_tools/nk_check.json"),"w"))
