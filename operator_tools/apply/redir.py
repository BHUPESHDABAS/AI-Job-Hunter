"""If the open LinkedIn job applies off-site, save the destination on the job (for the redirect round)."""
import json, re, sys, sqlite3, urllib.request, urllib.parse
jid = sys.argv[1]
d = json.loads(urllib.request.urlopen("http://127.0.0.1:8765/api/agent/aria").read())
m = re.search(r'link "Apply on company website":\s*\n\s*- /url: (\S+)', d["aria"])
if not m:
    print("NOT A REDIRECT" if "Easy Apply" in d["aria"] else "UNKNOWN"); sys.exit(0)
q = urllib.parse.parse_qs(urllib.parse.urlparse(m.group(1)).query)
dest = (q.get("url") or [m.group(1)])[0]
c = sqlite3.connect(__import__("os").path.join(__import__("os").environ.get("JOBHUNTER_DATA") or __import__("os").path.join(__import__("os").path.dirname(__import__("os").path.abspath(__file__)), "..", "..", "data"), "jobhunter.db"))
meta = json.loads(c.execute("select meta from jobs where id=?", (jid,)).fetchone()[0] or "{}")
meta.update({"careers_direct": dest, "easy_apply": False})
c.execute("update jobs set meta=?, apply_url=? where id=?", (json.dumps(meta), dest, jid)); c.commit()
print("REDIRECT saved:", dest[:90])
