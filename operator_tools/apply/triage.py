"""triage.py <job_id>...: open each saved careers link, print required years + stack keywords."""
import json,re,sqlite3,sys,time,urllib.request
API="http://127.0.0.1:8765"; DB=__import__("os").path.join(__import__("os").environ.get("JOBHUNTER_DATA") or __import__("os").path.join(__import__("os").path.dirname(__import__("os").path.abspath(__file__)), "..", "..", "data"), "jobhunter.db")
def call(p,b=None,get=False):
    r=urllib.request.Request(API+p,data=None if get else json.dumps(b or {}).encode(),headers={"Content-Type":"application/json"},method="GET" if get else "POST")
    return json.loads(urllib.request.urlopen(r,timeout=200).read())
KW=r"(?i)\b(java|spring|c\+\+|c#|\.net|golang|go\b|python|react|node\.?js|typescript|angular|llm|rag|genai|gen ai|langchain|fastapi|django|snowflake|power bi|databricks|scala|kotlin|php|salesforce|sap)\b"
for jid in sys.argv[1:]:
    url=sqlite3.connect(DB).execute("SELECT coalesce(json_extract(meta,'$.careers_direct'),apply_url,url) FROM jobs WHERE id=?",(jid,)).fetchone()[0]
    for _ in range(3):
        try: call("/api/agent/close")
        except Exception: break
    try: call("/api/agent/open",{"url":url})
    except Exception: time.sleep(4)
    try: a=call("/api/agent/aria?max_chars=150000",get=True)["aria"]
    except Exception as e: print(jid,"ERR",e); continue
    yrs=[l.strip()[:160] for l in a.split("\n") if re.search(r"(?i)\d+\s*(\+|-|–|to)?\s*\d*\s*\+?\s*(years|yrs)|years of experience",l)]
    kws={}
    for m in re.findall(KW,a): kws[m.lower()]=kws.get(m.lower(),0)+1
    closed=bool(re.search(r"(?i)no longer (accepting|available)|position (has been )?(filled|closed)|job (is )?(not found|expired)",a))
    print(f"\n== {jid} {'CLOSED ' if closed else ''}| {url[:70]}")
    for y in yrs[:4]: print("   YRS:",y)
    print("   KW:",dict(sorted(kws.items(),key=lambda x:-x[1])[:10]))
