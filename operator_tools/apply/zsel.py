"""zsel.py <combobox nth> <value>: open a Zoho dropdown, type into its search, press Enter"""
import json,urllib.request,re,sys
def call(p,b):
    r=urllib.request.Request("http://127.0.0.1:8765"+p,data=json.dumps(b).encode(),headers={"Content-Type":"application/json"},method="POST"); return json.loads(urllib.request.urlopen(r,timeout=60).read())
nth,val=int(sys.argv[1]),sys.argv[2]
a=call("/api/agent/type_role",{"role":"combobox","name":"","nth":nth,"text":val,"press":"Enter"})["aria"]
cb=re.findall(r'combobox[^\n]*',a)
print(nth, val, "->", cb[nth] if len(cb)>nth else cb)
