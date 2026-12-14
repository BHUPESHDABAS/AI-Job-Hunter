"""cal.py <calendar nth> <month name> <year> : set a Workday MM/YYYY date through its calendar picker"""
import json,re,sys,urllib.request
API="http://127.0.0.1:8765"
def call(p,b):
    r=urllib.request.Request(API+p,data=json.dumps(b).encode(),headers={"Content-Type":"application/json"},method="POST"); return json.loads(urllib.request.urlopen(r,timeout=120).read())
nth,mon,yr=int(sys.argv[1]),sys.argv[2],int(sys.argv[3])
a=call("/api/agent/click_role",{"role":"button","name":"Calendar","exact":True,"nth":nth})["aria"]
for _ in range(40):
    m=re.search(r'button "Previous Year"\n- text: "(\d{4})"',a)
    if not m: print("no picker"); sys.exit(1)
    cur=int(m.group(1))
    if cur==yr: break
    a=call("/api/agent/click_role",{"role":"button","name":"Next Year" if cur<yr else "Previous Year","exact":True})["aria"]
a=call("/api/agent/click_role",{"role":"button","name":f"{mon} {yr}","exact":True})["aria"]
for g in re.findall(r'group "current value is [^"]+"',a): print(g)
