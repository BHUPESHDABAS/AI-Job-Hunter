"""cal2.py <calendar nth> <Month> <year> [start_year=2026]: picker opens at start_year when the field is empty"""
import json,re,sys,urllib.request
API="http://127.0.0.1:8765"
def call(p,b):
    r=urllib.request.Request(API+p,data=json.dumps(b).encode(),headers={"Content-Type":"application/json"},method="POST"); return json.loads(urllib.request.urlopen(r,timeout=120).read())
nth,mon,yr=int(sys.argv[1]),sys.argv[2],int(sys.argv[3]); start=int(sys.argv[4]) if len(sys.argv)>4 else 2026
call("/api/agent/click_role",{"role":"button","name":"Calendar","exact":True,"nth":nth})
for _ in range(abs(start-yr)):
    call("/api/agent/click_role",{"role":"button","name":"Previous Year" if yr<start else "Next Year","exact":True})
d=call("/api/agent/click_role",{"role":"button","name":f"{mon} {yr}","exact":True})
print(d.get("error",""), re.findall(r'group "current value is [^"]+"',d["aria"]))
