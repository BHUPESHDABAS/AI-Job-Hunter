"""oexp.py employer title smon syear [emon eyear|current] responsibilities: add one Oracle 'Experience' entry"""
import json,subprocess,sys,urllib.request
D=__import__("os").path.join(__import__("os").path.abspath(__import__("os").path.join(__import__("os").path.dirname(__import__("os").path.abspath(__file__)), "..", "..")), "operator_tools/apply/")
def call(p,b):
    r=urllib.request.Request("http://127.0.0.1:8765"+p,data=json.dumps(b).encode(),headers={"Content-Type":"application/json"},method="POST"); return json.loads(urllib.request.urlopen(r,timeout=60).read())
emp,title,sm,sy,em,ey,resp=sys.argv[1:8]
print(call("/api/agent/fill_label",{"items":[{"label":"Employer Name","value":emp,"exact":True},{"label":"Job Title","value":title,"exact":True},{"label":"Responsibilities","value":resp,"exact":True}]})["results"])
for n,t,rx in [("Start Date Month","",f"^{sm}"),("Start Date Year",sy,f"^{sy}$")]:
    print(subprocess.run(["python3",D+"gsel.py",n,t,rx],capture_output=True,text=True).stdout.strip())
if em=="current":
    call("/api/agent/click_role",{"role":"checkbox","name":"Current Job","exact":True}); print("current job ticked")
else:
    for n,t,rx in [("End Date Month","",f"^{em}"),("End Date Year",ey,f"^{ey}$")]:
        print(subprocess.run(["python3",D+"gsel.py",n,t,rx],capture_output=True,text=True).stdout.strip())
a=call("/api/agent/click_role",{"role":"button","name":"Add Experience","exact":True,"nth":0})["aria"]
print("saved" if emp[:15] in a else "check save")
