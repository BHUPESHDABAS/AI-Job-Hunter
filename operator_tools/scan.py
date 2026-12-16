"""Open Naukri keyword searches (relevance, Delhi NCR, last N days), pages 1..P; print cards whose min experience <= 3 for me to read."""
import json, re, sys, time, urllib.request, urllib.parse, sqlite3
API="http://127.0.0.1:8765"
def call(p,b=None,get=False):
    r=urllib.request.Request(API+p,data=None if get else json.dumps(b or {}).encode(),headers={"Content-Type":"application/json"},method="GET" if get else "POST")
    return json.loads(urllib.request.urlopen(r,timeout=300).read())
days, pages, kws = sys.argv[1], int(sys.argv[2]), sys.argv[3:]
seenf=__import__("os").path.join(__import__("os").path.abspath(__import__("os").path.join(__import__("os").path.dirname(__import__("os").path.abspath(__file__)), "..")), "operator_tools/scan_seen.json")
try: seen=json.load(open(seenf))
except Exception: seen={}
con=sqlite3.connect(__import__("os").path.join(__import__("os").environ.get("JOBHUNTER_DATA") or __import__("os").path.join(__import__("os").path.dirname(__import__("os").path.abspath(__file__)), "..", "data"), "jobhunter.db"))
done={r[0] for r in con.execute("SELECT ext_id FROM jobs WHERE source='naukri' AND status IN ('applied','skipped')")}
for k in kws:
    slug=re.sub(r"[^a-z0-9]+","-",k.lower()).strip("-")
    for pg in range(1,pages+1):
        u=f"https://www.naukri.com/{slug}-jobs-in-delhi-ncr{'' if pg==1 else '-'+str(pg)}?k={urllib.parse.quote(k)}&l=delhi%20%2F%20ncr&jobAge={days}"
        try: call("/api/agent/close")
        except Exception: pass
        call("/api/agent/open",{"url":u}); time.sleep(1.5)
        d=call("/api/agent/links?"+urllib.parse.urlencode({"pattern":r"naukri\.com/job-listings-","scrolls":3}),get=True)
        shown=0
        for l in d["links"]:
            m=re.search(r"-(\d{12})",l["href"]); 
            if not m: continue
            jid=m.group(1)
            if jid in seen: continue
            c=re.sub(r"\n+"," | ",l["card"]); seen[jid]={"href":l["href"].split("?")[0],"card":c}
            e=re.search(r"(\d+)-(\d+) Yrs",c)
            if e and int(e.group(1))>3: continue
            tag="DONE" if jid in done else ""
            print(f"{jid} {tag} {c[:230]}"); shown+=1
        print(f"--- {k} p{pg}: {len(d['links'])} cards, {shown} shown")
        if len(d["links"])<20: break
json.dump(seen,open(seenf,"w"))
