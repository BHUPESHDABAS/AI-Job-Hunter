"""yrs.py: print every line of the open page that states an experience requirement (years)."""
import json,re,urllib.request
a=json.loads(urllib.request.urlopen("http://127.0.0.1:8765/api/agent/aria?max_chars=120000",timeout=120).read())["aria"]
lines=[l.strip() for l in a.split("\n")]
for i,l in enumerate(lines):
    if re.search(r"(?i)\d+\s*(\+|-|–|to)?\s*\d*\s*\+?\s*(years|yrs)|years of experience|experience:|minimum.*experience",l):
        print("YRS:", (l+" "+(lines[i+1] if i+1<len(lines) else ""))[:220])
