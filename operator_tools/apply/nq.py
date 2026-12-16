"""Answer the current Naukri chatbot question (text box or chip) and show the next one."""
import json, sys, subprocess, re
AG = ["python3", __import__("os").path.join(__import__("os").path.abspath(__import__("os").path.join(__import__("os").path.dirname(__import__("os").path.abspath(__file__)), "..", "..")), "operator_tools/apply/ag.py")]
ans = sys.argv[1]
last = json.load(open(__import__("os").path.join(__import__("os").path.abspath(__import__("os").path.join(__import__("os").path.dirname(__import__("os").path.abspath(__file__)), "..", "..")), "operator_tools/apply/last.json")))
ed = [f for f in last.get("fields", []) if f.get("type") == "editable"]
chips = [b for b in last.get("buttons", []) if b["t"].lower() == ans.lower()]
if chips:
    out = subprocess.run(AG + ["click", chips[0]["t"]], capture_output=True, text=True).stdout
elif ed:
    subprocess.run(AG + ["fill", json.dumps({ed[0]["id"]: ans})], capture_output=True, text=True)
    out = subprocess.run(AG + ["click", "Save"], capture_output=True, text=True).stdout
else:
    out = subprocess.run(AG + ["click", ans], capture_output=True, text=True).stdout
out = subprocess.run(AG + ["state"], capture_output=True, text=True).stdout
for l in out.splitlines():
    if l.startswith(("TEXT", "BUTTONS")) or "[jh" in l: print(l[:600])
