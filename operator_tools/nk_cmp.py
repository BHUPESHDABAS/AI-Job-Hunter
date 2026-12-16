import json, re, sqlite3, sys, urllib.request
API="http://127.0.0.1:8765"
def call(p,b): 
    r=urllib.request.Request(API+p,data=json.dumps(b).encode(),headers={"Content-Type":"application/json"},method="POST"); return json.loads(urllib.request.urlopen(r,timeout=300).read())
con=sqlite3.connect(__import__("os").path.join(__import__("os").environ.get("JOBHUNTER_DATA") or __import__("os").path.join(__import__("os").path.dirname(__import__("os").path.abspath(__file__)), "..", "data"), "jobhunter.db"))
norm=lambda s: re.sub(r"[^a-z0-9]","",(s or "").lower())
db={(norm(c),norm(t)) for c,t in con.execute("SELECT company,title FROM jobs WHERE source='naukri'")}
dbt={norm(t) for (c,t) in db}
for url in sys.argv[1:]:
    t=call("/api/agent/page_text",{"url":url}).get("text","")
    lines=[l.strip() for l in t.split("\n") if l.strip()]
    tot=re.search(r"\d+ - \d+ of (\d+)",t)
    cards=[]
    for i,l in enumerate(lines):
        if re.match(r"^\d+-\d+ Yrs$",l) and i>=2: cards.append((lines[i-2],lines[i-1],l))
    # card layout: title, company[, rating...], exp  -> fallback: title 2 lines before company
    miss=[c for c in cards if norm(c[0]) not in dbt]
    print(f"\n{url.split('?')[0].split('/')[-1]} {url.split('?')[1]} | total {tot.group(1) if tot else '?'} | cards {len(cards)} | title not in DB {len(miss)}")
    for c in miss[:12]: print("   MISSING:", c[0][:50], "|", c[1][:30], "|", c[2])
