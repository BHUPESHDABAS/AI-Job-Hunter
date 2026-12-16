"""LinkedIn Easy Apply driver: handles contact + resume steps, stops at questions / review. Usage: ea.py start <job_id> | ea.py next"""
import json, re, sys, urllib.request, subprocess
API = "http://127.0.0.1:8765"
AG = ["python3", __import__("os").path.join(__import__("os").path.abspath(__import__("os").path.join(__import__("os").path.dirname(__import__("os").path.abspath(__file__)), "..", "..")), "operator_tools/apply/ag.py")]
def call(path, body=None, get=False):
    req = urllib.request.Request(API + path, data=None if get else json.dumps(body or {}).encode(), headers={"Content-Type": "application/json"})
    return json.loads(urllib.request.urlopen(req, timeout=180).read())
def state():
    out = subprocess.run(AG + ["state"], capture_output=True, text=True).stdout
    return out
def click(text):
    return subprocess.run(AG + ["click", text], capture_output=True, text=True).stdout
if sys.argv[1] == "start":
    subprocess.run(AG + ["open", sys.argv[2]], capture_output=True)
    try: call("/api/agent/click_role", {"role": "button", "name": "Easy Apply to this job"})
    except Exception: pass
for _ in range(6):
    s = state()
    txt = next((l for l in s.splitlines() if l.startswith("TEXT:")), "")
    page = re.search(r"(\d)/(\d) pages|(\d+)%", txt)
    if re.search(r"Application submitted|application was sent", txt, re.I):
        print("SUBMITTED"); break
    if "Review your application" in txt:
        print("AT REVIEW:", txt[:600]); break
    if "Contact info" in txt and "Additional" not in txt:
        click("Next"); continue
    if re.search(r"Resume\*? \| Select or upload", txt):
        click("BhupeshDabas_AI_SDE_Resume.pdf"); click("Next"); continue
    print("QUESTIONS:", txt[:700])
    for l in s.splitlines():
        if l.strip().startswith("[jh") and "Select language" not in l and ":: Search" not in l: print(l[:220])
    break
