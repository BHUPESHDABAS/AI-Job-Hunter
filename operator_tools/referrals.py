"""Referral finder: who at the company can refer Bhupesh, plus a drafted message for each.

For a job (or a company) it searches LinkedIn people in the dashboard's Chrome (read-only, human pace):
  1. 1st-degree connections who currently work there      -> direct referral ask (message)
  2. DTU alumni who currently work there (2nd/3rd degree)  -> connection request with a short note
  3. if fewer than 3 found: 2nd-degree engineers there      -> connection request with a short note
People are ranked: 1st-degree > DTU alumni > others; engineering titles > recruiters/HR > other roles; more mutual
connections first. Results go to the `referrals` table and data/referrals.md.

It NEVER clicks Connect or Send: the user reviews and sends every message.

Usage:
  python operator_tools/referrals.py --job <job_id> [--job <job_id> ...]
  python operator_tools/referrals.py --company "Paisabazaar" [--title "Software Engineer"]
  python operator_tools/referrals.py --top 5        # the top 5 jobs of fresh_queue (company check pass) that have no leads yet
  python operator_tools/referrals.py --list         # print stored leads and their status
  python operator_tools/referrals.py --mark <referral id> sent|replied|referred|declined
"""
import os
import re
import sqlite3
import sys
import time
import urllib.parse
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "operator_tools"))
import company_check as cc  # noqa: E402
from jobhunter import config, db  # noqa: E402
from jobhunter.textutil import company_key  # noqa: E402

OUT = (Path(os.environ["JOBHUNTER_DATA"]) if os.environ.get("JOBHUNTER_DATA") else ROOT / "data") / "referrals.md"
DTU = "Delhi Technological University"
ENG = re.compile(r"(?i)\b(software|engineer|developer|sde|swe|backend|frontend|full[- ]?stack|tech lead|architect|ml|ai|"
                 r"data scientist|devops|platform|engineering manager|cto)\b")
HR = re.compile(r"(?i)\b(recruit|talent|hr\b|human resources|people partner|hiring|acquisition)")
NOTE_LIMIT = 200  # LinkedIn's limit for a connection-request note on a free account


def people_search(company_id, **params):
    q = {"currentCompany": f'["{company_id}"]', **params}
    url = "https://www.linkedin.com/search/results/people/?" + urllib.parse.urlencode(q)
    a = cc.read_page(url)
    people = []
    for m in re.finditer(r"link \"([^\"•]+?) (?:Verified )?• (1st|2nd|3rd\+?) ([^\"]+)\"'?: - /url: (https://www\.linkedin\.com/in/[^/\s]+/)", a):
        name, degree, rest, url = m.group(1).strip(), m.group(2), m.group(3), m.group(4)
        headline = re.split(r" (?:Invite|Message|Follow|Send a message to|Education:) ", rest)[0]
        # headline is followed by the location; keep the part before a trailing "City, Region" if present
        headline = re.sub(r"\s+[A-Z][\w .]+, [A-Z][\w .]+$", "", headline).strip()
        mm = re.search(r"& (\d+) other mutual connections?", rest)
        named = len(re.findall(r"mutual connection", rest))
        mutuals = (int(mm.group(1)) + 2) if mm else (1 if named else 0)
        people.append({"name": name, "degree": degree, "headline": headline[:160], "profile_url": url,
                       "mutuals": mutuals, "dtu": DTU.lower() in rest.lower() or "dtu" in rest.lower()})
    return people


def score(p):
    s = {"1st": 100, "2nd": 40, "3rd": 10, "3rd+": 10}.get(p["degree"], 0)
    s += 50 if p["dtu"] else 0
    s += 30 if ENG.search(p["headline"]) else 15 if HR.search(p["headline"]) else 0
    s += min(p["mutuals"], 50) * 0.4
    return round(s, 1)


def draft(p, company, title, job_url):
    first = p["name"].split()[0]
    prof = config.profile()
    me = "Full Stack AI Developer at DIRO (~1.4 yrs: Python/FastAPI, Node.js, LLM apps)"
    if p["degree"] == "1st":
        return (f"Hi {first}, hope you're doing well! I'm applying for the {title} role at {company}"
                + (f" ({job_url})" if job_url else "") + f". I'm a {me}; I've built bank-statement extraction services "
                f"at 96-98% accuracy across 100+ banks and an NL-to-SQL chatbot. Would you be open to referring me? "
                f"I can send my resume and anything else you need. Thanks a lot! - {prof.get('name', 'Bhupesh')}")
    hello = f"Hi {first}, fellow DTU alum (B.Tech IT '25) here." if p["dtu"] else f"Hi {first},"
    short = title if len(title) <= 40 else title[:37] + "..."
    note = f"{hello} I'm applying for {short} at {company} and would love to connect and ask about a referral. Thanks!"
    if len(note) > NOTE_LIMIT:
        note = f"{hello} Applying for {short} at {company}; would love to connect and ask about a referral."
    return note[:NOTE_LIMIT]


def company_id(conn, name):
    r = conn.execute("SELECT li_id, li_url FROM companies WHERE key=?", (company_key(name),)).fetchone()
    if r and r["li_id"]:
        return r["li_id"]
    slug = (r["li_url"].rstrip("/").rsplit("/", 1)[-1] if r and r["li_url"] else None) or cc.linkedin_find(name)
    if not slug:
        return None
    a = cc.read_page(f"https://www.linkedin.com/company/{slug}/about/")
    m = re.search(r"currentCompany=%5B%22(\d+)%22%5D", a)
    if m:
        conn.execute("INSERT OR IGNORE INTO companies(key, name, curated, updated_at) VALUES(?,?,0,?)", (company_key(name), name, db.now_iso()))
        conn.execute("UPDATE companies SET li_id=?, li_url=COALESCE(li_url, ?) WHERE key=?",
                     (m.group(1), f"https://www.linkedin.com/company/{slug}/", company_key(name)))
        conn.commit()
        return m.group(1)
    return None


def find(conn, company, title, job_id=None, job_url=None):
    cid = company_id(conn, company)
    if not cid:
        print(f"  {company}: LinkedIn company page not found")
        return []
    found = {}
    for params in ({"network": '["F"]'}, {"keywords": DTU}):
        time.sleep(cc.PAUSE)
        for p in people_search(cid, **params):
            if params.get("keywords") == DTU:
                p["dtu"] = True
            found.setdefault(p["profile_url"], p)
    if len(found) < 3:
        time.sleep(cc.PAUSE)
        for p in people_search(cid, network='["S"]', keywords="software engineer"):
            found.setdefault(p["profile_url"], p)
    people = sorted(found.values(), key=score, reverse=True)[:8]
    now = db.now_iso()
    for p in people:
        kind = "connection" if p["degree"] == "1st" else ("alumni" if p["dtu"] else "2nd-degree")
        conn.execute("""INSERT INTO referrals(job_id, company_key, name, profile_url, headline, degree, mutuals, kind, score, message, created_at, updated_at)
                        VALUES(?,?,?,?,?,?,?,?,?,?,?,?)
                        ON CONFLICT(job_id, profile_url) DO UPDATE SET headline=excluded.headline, degree=excluded.degree,
                          mutuals=excluded.mutuals, score=excluded.score, updated_at=excluded.updated_at""",
                     (job_id or f"company:{company_key(company)}", company_key(company), p["name"], p["profile_url"], p["headline"],
                      p["degree"], p["mutuals"], kind, score(p), draft(p, company, title, job_url), now, now))
    conn.commit()
    return people


def write_md(conn):
    rows = conn.execute("""SELECT r.*, j.company, j.title, j.url FROM referrals r LEFT JOIN jobs j ON j.id=r.job_id
                           WHERE r.status IN ('drafted','sent') ORDER BY r.job_id, r.score DESC""").fetchall()
    lines, cur = ["# Referral leads (drafts: review, then send them yourself)\n"], None
    for r in rows:
        if r["job_id"] != cur:
            cur = r["job_id"]
            lines.append(f"\n## {r['company'] or r['company_key']}: {r['title'] or ''}\n{r['url'] or ''}\n")
        lines.append(f"- **{r['name']}** ({r['degree']}, {r['kind']}, {r['mutuals']} mutual) [{r['status']}] #{r['id']}  \n"
                     f"  {r['headline']}  \n  {r['profile_url']}  \n  > {r['message']}\n")
    OUT.write_text("\n".join(lines), encoding="utf-8")


def main(argv):
    db.init()
    conn = db.connect()
    if "--mark" in argv:
        i = argv.index("--mark")
        conn.execute("UPDATE referrals SET status=?, updated_at=? WHERE id=?", (argv[i + 2], db.now_iso(), int(argv[i + 1])))
        conn.commit()
        write_md(conn)
        return print("updated")
    if "--list" in argv:
        for r in conn.execute("SELECT id, company_key, name, degree, kind, status, score FROM referrals ORDER BY created_at DESC, score DESC"):
            print(f"#{r['id']:<4} {r['company_key'][:20]:20} {r['name'][:26]:26} {r['degree']:4} {r['kind']:11} {r['status']:9} {r['score']}")
        return
    targets = []  # (company, title, job_id, url)
    for i, a in enumerate(argv):
        if a == "--job":
            j = conn.execute("SELECT id, company, title, url FROM jobs WHERE id=?", (argv[i + 1],)).fetchone()
            if j:
                targets.append((j["company"], j["title"], j["id"], j["url"]))
        if a == "--company":
            t = argv[argv.index("--title") + 1] if "--title" in argv else "Software Engineer"
            targets.append((argv[i + 1], t, None, None))
    if "--top" in argv:
        import fresh_queue
        n = int(argv[argv.index("--top") + 1])
        have = {r["job_id"] for r in conn.execute("SELECT DISTINCT job_id FROM referrals")}
        q = [j for j in fresh_queue.load(conn, 3, False) if j["gate"] == "pass" and j["id"] not in have]
        targets += [(j["company"], j["title"], j["id"], j["url"]) for j in q[:n]]
    for company, title, job_id, url in targets:
        people = find(conn, company, title, job_id, url)
        print(f"\n== {company}: {title}  ({len(people)} leads)")
        for p in people:
            print(f"   {score(p):5.1f}  {p['name'][:26]:26} {p['degree']:4} {'DTU ' if p['dtu'] else '    '}{p['mutuals']:3} mutual  {p['headline'][:70]}")
    write_md(conn)
    print(f"\nDrafts written to {OUT}")


if __name__ == "__main__":
    main(sys.argv[1:])
