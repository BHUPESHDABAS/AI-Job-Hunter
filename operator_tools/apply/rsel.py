"""rsel.py <nth> [option]: open combobox "Select" #nth; list options, or click the option"""
import json,urllib.request,re,sys
def call(p,b):
    r=urllib.request.Request("http://127.0.0.1:8765"+p,data=json.dumps(b).encode(),headers={"Content-Type":"application/json"},method="POST"); return json.loads(urllib.request.urlopen(r,timeout=60).read())
nth=int(sys.argv[1])
a=call("/api/agent/type_role",{"role":"combobox","name":"Select","exact":True,"nth":nth,"text":""})["aria"]
opts=re.findall(r'option "([^"]*)"',a); print("options:",opts)
if len(sys.argv)>2:
    a=call("/api/agent/click_role",{"role":"option","name":sys.argv[2],"exact":True})["aria"]
    print("set ->", sys.argv[2])
