"""wexp.py <k> <title> <company> <location> <from_cal_nth> <FromMonth> <FromYear> <ToMonth|current> [ToYear] -- desc from stdin
Fill Workday Work Experience entry k (0-based); calendar nths count across the page."""
import json,subprocess,sys,urllib.request
API="http://127.0.0.1:8765"
def call(p,b):
    r=urllib.request.Request(API+p,data=json.dumps(b).encode(),headers={"Content-Type":"application/json"},method="POST"); return json.loads(urllib.request.urlopen(r,timeout=120).read())
k,title,comp,loc,cn,fm,fy,tm=int(sys.argv[1]),*sys.argv[2:5],int(sys.argv[5]),sys.argv[6],sys.argv[7],sys.argv[8]
desc=sys.stdin.read().strip()
for name,val in (("Job Title",title),("Company",comp),("Location",loc)):
    call("/api/agent/type_role",{"role":"textbox","name":name,"text":val,"exact":True,"nth":k})
D=__import__("os").path.join(__import__("os").path.abspath(__import__("os").path.join(__import__("os").path.dirname(__import__("os").path.abspath(__file__)), "..", "..")), "operator_tools/apply/cal2.py")
if tm=="current":
    call("/api/agent/click_role",{"role":"checkbox","name":"I currently work here","exact":True,"nth":k})
    subprocess.run(["python3",D,str(cn),fm,fy])
else:
    subprocess.run(["python3",D,str(cn),fm,fy]); subprocess.run(["python3",D,str(cn+1),tm,sys.argv[9]])
if desc:
    d=call("/api/agent/type_role",{"role":"textbox","name":"Role Description","text":desc,"exact":True,"nth":k})
