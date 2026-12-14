"""ksel.py '<textbox name>' '<typed>' [nth] [option regex]: type into a search box, list options, click the first matching one."""
import json,re,sys,urllib.request
def call(p,b):
    r=urllib.request.Request("http://127.0.0.1:8765"+p,data=json.dumps(b).encode(),headers={"Content-Type":"application/json"},method="POST"); return json.loads(urllib.request.urlopen(r,timeout=200).read())
name,typed=sys.argv[1],sys.argv[2]; nth=int(sys.argv[3]) if len(sys.argv)>3 else 0; rx=sys.argv[4] if len(sys.argv)>4 else None
a=call("/api/agent/type_role",{"role":"textbox","name":name,"text":typed,"exact":True,"nth":nth})["aria"]
opts=re.findall(r'option "([^"]+)"',a); print("OPTIONS:",opts[:12])
if rx:
    pick=next((o for o in opts if re.search(rx,o,re.I)),None)
    if pick: call("/api/agent/click_role",{"role":"option","name":pick,"exact":True}); print("PICKED:",pick)
    else: print("NO MATCH")
