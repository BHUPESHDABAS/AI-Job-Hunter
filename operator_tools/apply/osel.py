"""osel.py '<combobox name>' '<option>' [typed text] [nth]: pick an option in an Oracle combobox"""
import json,urllib.request,re,sys
def call(p,b):
    r=urllib.request.Request("http://127.0.0.1:8765"+p,data=json.dumps(b).encode(),headers={"Content-Type":"application/json"},method="POST"); return json.loads(urllib.request.urlopen(r,timeout=60).read())
name,opt=sys.argv[1],sys.argv[2]; t=sys.argv[3] if len(sys.argv)>3 else ""; nth=int(sys.argv[4]) if len(sys.argv)>4 else 0
call("/api/agent/type_role",{"role":"combobox","name":name,"exact":True,"text":t,"nth":nth})
try:
    a=call("/api/agent/click_role",{"role":"option","name":opt,"exact":True})["aria"]; print("ok", name, "=", opt)
except Exception as e:
    print("FAIL", name, opt); call("/api/agent/type_role",{"role":"keyboard","name":"","text":"","press":"Escape"})
