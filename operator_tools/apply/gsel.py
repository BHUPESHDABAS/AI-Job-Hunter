"""gsel.py '<combobox name>' '<typed>' '<regex>' [nth]: Oracle grid dropdown -> pick the first gridcell matching regex"""
import json,urllib.request,re,sys,time
def call(p,b):
    r=urllib.request.Request("http://127.0.0.1:8765"+p,data=json.dumps(b).encode(),headers={"Content-Type":"application/json"},method="POST"); return json.loads(urllib.request.urlopen(r,timeout=60).read())
name,typed,rx=sys.argv[1],sys.argv[2],sys.argv[3]; nth=int(sys.argv[4]) if len(sys.argv)>4 else 0
a=call("/api/agent/type_role",{"role":"combobox","name":name,"exact":True,"text":typed,"nth":nth})["aria"]
cells=re.findall(r'gridcell "([^"]*)"',a)+re.findall(r'option "([^"]*)"',a)
m=[c for c in cells if re.search(rx,c,re.I)]
if not m: print("NO MATCH",name,cells[:15]); call("/api/agent/type_role",{"role":"keyboard","name":"","text":"","press":"Escape"}); sys.exit(1)
try: call("/api/agent/click_role",{"role":"gridcell","name":m[0],"exact":True})
except Exception: call("/api/agent/click_role",{"role":"option","name":m[0],"exact":True})
print("ok",name,"=",m[0])
