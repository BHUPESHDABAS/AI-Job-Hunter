"""Open a LinkedIn job: print key JD lines (experience/stack) and whether it's Easy Apply or a redirect (saved)."""
import json, re, sys, subprocess, urllib.request
jid = sys.argv[1]
D = __import__("os").path.join(__import__("os").path.abspath(__import__("os").path.join(__import__("os").path.dirname(__import__("os").path.abspath(__file__)), "..", "..")), "operator_tools/apply/")
subprocess.run(["python3", D + "ag.py", "open", jid], capture_output=True)
a = json.loads(urllib.request.urlopen("http://127.0.0.1:8765/api/agent/aria?max_chars=60000" if False else "http://127.0.0.1:8765/api/agent/aria").read())["aria"]
txt = json.loads(urllib.request.urlopen("http://127.0.0.1:8765/api/agent/state").read())
body = txt["text"]
exp = re.findall(r"[^.|]{0,60}\b\d+\s*\+?\s*(?:-|–|to)?\s*\d*\s*\+?\s*(?:years|yrs)[^.|]{0,60}", body, re.I)[:3]
print("EXP:", exp)
kw = [k for k in ["python","react","node","java","typescript","aws","gcp","llm","genai","c++","golang","angular",".net","kotlin","go "] if k in body.lower()]
print("STACK:", kw)
if "accepting applications" in body: print("STATUS: CLOSED")
elif re.search(r'link "Apply on company website"|button "Apply on company website"', a) or "Responses managed off LinkedIn" in body:
    print("STATUS: REDIRECT", subprocess.run(["python3", D + "redir.py", jid], capture_output=True, text=True).stdout.strip())
elif "Easy Apply" in body: print("STATUS: EASY APPLY")
else: print("STATUS: UNKNOWN")
