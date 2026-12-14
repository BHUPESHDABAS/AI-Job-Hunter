"""Fill LinkedIn's standard India screening fields (notice/CTC/experience/links) by label, then print the page.
Values come from config/profile.yaml (linkedin_numeric_answers, links). Run with the project venv:
  .venv/bin/python operator_tools/apply/std.py
"""
import json, os, re, subprocess, sys
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, ROOT)
from jobhunter import config  # noqa: E402

p = config.profile()
num = p.get("linkedin_numeric_answers", {})
links = p.get("links", {})
AG = ["python3", os.path.join(HERE, "ag.py")]
d = json.load(open(os.path.join(HERE, "last.json")))
rules = [(r"notice period in days", str(num.get("notice_days", 30))),
         (r"current ctc", str(num.get("current_ctc", ""))),
         (r"expected ctc", str(num.get("expected_ctc", ""))),
         (r"linkedin profile", links.get("linkedin", "")),
         (r"portfolio|github|website", links.get("github", ""))]
v = {}
for f in d.get("fields", []):
    if f.get("value"): continue
    for rx, val in rules:
        if val and re.search(rx, f.get("label", ""), re.I): v[f["id"]] = val; break
print("filling", v)
if v: print(subprocess.run(AG + ["fill", json.dumps(v)], capture_output=True, text=True).stdout[:2500])
