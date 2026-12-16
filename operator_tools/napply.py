"""Open a Naukri job page (id) in the live browser, click its Apply button, report the outcome or the chatbot questions."""
import json, re, sys, time, urllib.request
API="http://127.0.0.1:8765"
LAST=__import__("os").path.join(__import__("os").path.abspath(__import__("os").path.join(__import__("os").path.dirname(__import__("os").path.abspath(__file__)), "..")), "operator_tools/apply/last.json")
LOG=__import__("os").path.join(__import__("os").path.abspath(__import__("os").path.join(__import__("os").path.dirname(__import__("os").path.abspath(__file__)), "..")), "operator_tools/operator_log.jsonl")
def call(p,b=None,get=False):
    r=urllib.request.Request(API+p,data=None if get else json.dumps(b or {}).encode(),headers={"Content-Type":"application/json"},method="GET" if get else "POST")
    return json.loads(urllib.request.urlopen(r,timeout=300).read())
jid=sys.argv[1]
try: call("/api/agent/close")
except Exception: pass
d=call("/api/agent/open",{"url":f"https://www.naukri.com/job-listings-{jid}"})
t=d["text"]; title=re.sub(r"\s+"," ",t[t.find("Search jobs here")+16:][:160]).strip()
btn=[b for b in d["buttons"] if b["t"] in ("Apply","Applied","I am interested","Apply on company site")]
kinds=[b["t"] for b in btn]
def log(res): open(LOG,"a").write(json.dumps({"id":jid,"title":title[:120],"result":res,"ts":time.strftime("%H:%M")})+"\n")
if "Applied" in kinds or re.search(r"\bApplied\b(?! Job highlights)",t[:600]) and "Apply" not in kinds:
    print("ALREADY APPLIED:", title[:100]); log("already"); sys.exit()
if "Apply on company site" in kinds and "Apply" not in kinds:
    print("COMPANY SITE:", title[:100]); log("company_site"); sys.exit()
if "Apply" not in kinds and "I am interested" not in kinds:
    print("NO APPLY BUTTON:", title[:100], kinds); log("none"); sys.exit()
b=next(x for x in btn if x["t"] in ("Apply","I am interested"))
d=call("/api/agent/click",{"bid":b["b"]}); json.dump(d,open(LAST,"w"))
txt=d["text"].replace("\n"," | ")
if re.search(r'Applied to "|successfully applied|You have applied|application has been submitted',txt,re.I):
    print("✅ APPLIED:", title[:100]); log("applied")
else:
    print("⏸ QUESTIONS:", title[:100]); log("questions")
    i=txt.find("Thank you for showing interest"); print("BOT:", txt[max(0,i):max(0,i)+900] if i>=0 else txt[:900])
    for f in d["fields"]: print(f"  [{f['id']}] {f.get('type')} :: {f.get('label','')[:100]}" + (f" opts={f['options'][:8]}" if f.get("options") else ""))
