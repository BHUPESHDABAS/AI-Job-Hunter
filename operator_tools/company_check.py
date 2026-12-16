"""Company check: is this employer big and stable enough to apply to?

Reads public pages in the dashboard's Chrome (server on :8765 must be running, LinkedIn logged in), at a human pace:
  - LinkedIn About page   -> official size band, associated members, founded year, type
  - LinkedIn People page  -> members in the Engineering function, and how many attended DTU (referral leads)
  - AmbitionBox           -> overall rating, review count, job-security and work-life-balance ratings
  - Glassdoor             -> rating and review count (needs the user's Glassdoor login; stops at any bot check)
Results are cached in the `companies` table (one check per company; --recheck to refresh).

Company score (user rule, 16 Dec 2026), see gate(): 35% review-adjusted rating, 35% real size, 20% stability,
10% engineering depth. >= 60 pass, 45-59 maybe (apply if strong fit or < 100 applicants), < 45 fail.
Hard floors: official size <= 10, under 30 real employees, adjusted rating < 2.7.

Usage:
  python operator_tools/company_check.py "Paisabazaar" "Tolication" ...   # check named companies
  python operator_tools/company_check.py --pending [--limit 20]           # companies with pending jobs, unchecked first
  python operator_tools/company_check.py --show "Paisabazaar"             # print cached result
  python operator_tools/company_check.py --rescore                        # re-score every checked company from saved data
"""
import json
import math
import re
import sqlite3
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from jobhunter import db  # noqa: E402
from jobhunter.textutil import company_key  # noqa: E402

API = "http://127.0.0.1:8765"
PAUSE = 3  # seconds between page loads (human pace on LinkedIn)


def call(path, body=None, get=False, timeout=150):
    req = urllib.request.Request(API + path, data=None if get else json.dumps(body or {}).encode(),
                                 headers={"Content-Type": "application/json"}, method="GET" if get else "POST")
    return json.loads(urllib.request.urlopen(req, timeout=timeout).read())


def read_page(url) -> str:
    """Open url in a new tab, return its aria text (whitespace-collapsed), close the tab if others remain."""
    for attempt in range(2):
        try:
            call("/api/agent/open", {"url": url})
            break
        except Exception:
            if attempt:
                raise
            time.sleep(2)
    time.sleep(PAUSE)
    a = call("/api/agent/aria?max_chars=150000", get=True)
    if a.get("tabs", 1) > 1:
        call("/api/agent/close")
    return re.sub(r"\s+", " ", a.get("aria", ""))


def num(s):
    """'3,835' -> 3835, '2.3k' -> 2300, '1.2L' -> 120000."""
    if s is None:
        return None
    s = s.replace(",", "").strip().lower()
    mult = 1000 if s.endswith("k") else 100000 if s.endswith("l") else 1
    try:
        return int(float(s.rstrip("kl")) * mult)
    except ValueError:
        return None


def band_bounds(band):
    """'1,001-5,000 employees' -> (1001, 5000); '10,001+ employees' -> (10001, None)."""
    if not band:
        return None, None
    m = re.search(r"([\d,]+)\s*-\s*([\d,]+)", band)
    if m:
        return num(m.group(1)), num(m.group(2))
    m = re.search(r"([\d,]+)\+", band)
    return (num(m.group(1)), None) if m else (None, None)


# ---------------- LinkedIn ----------------
def linkedin_find(name):
    a = read_page("https://www.linkedin.com/search/results/companies/?keywords=" + urllib.parse.quote(name))
    slugs = []
    for m in re.finditer(r'link "([^"]+)": - /url: https://www\.linkedin\.com/company/([^/\s"]+)/', a):
        if m.group(2) not in [s for _, s in slugs]:
            slugs.append((m.group(1), m.group(2)))
    want = company_key(name)
    for label, slug in slugs:  # prefer an exact name match, else the first result
        if company_key(label) == want:
            return slug
    return slugs[0][1] if slugs else None


def linkedin_facts(slug):
    out = {"li_url": f"https://www.linkedin.com/company/{slug}/"}
    a = read_page(out["li_url"] + "about/")
    m = re.search(r"Company size - paragraph: ([^-][^\"]*?employees)", a)
    out["li_size"] = m.group(1).strip() if m else None
    m = re.search(r"currentCompany=%5B%22(\d+)%22%5D", a)  # numeric id, used by referrals.py people searches
    out["li_id"] = m.group(1) if m else None
    m = re.search(r'link "([\d,]+) associated members?"', a)
    out["li_members"] = num(m.group(1)) if m else None
    m = re.search(r'Founded - paragraph: "?(\d{4})', a)
    out["li_founded"] = int(m.group(1)) if m else None
    m = re.search(r"Type - paragraph: ([A-Za-z ]+?) - ", a)
    out["li_type"] = m.group(1).strip() if m else None
    time.sleep(PAUSE)
    p = read_page(out["li_url"] + "people/?facetCurrentFunction=8")  # 8 = Engineering
    m = re.search(r"([\d,]+) associated members?", p)
    out["li_engineers"] = num(m.group(1)) if m else None
    m = re.search(r"([\d,]+) employees? attended Delhi Technological University", p)
    out["li_dtu"] = num(m.group(1)) if m else 0
    return out


# ---------------- AmbitionBox ----------------
def ambitionbox_facts(name):
    url = "https://www.ambitionbox.com/api/v2/search?query=" + urllib.parse.quote(name) + "&category=company"
    m = None
    for _ in range(2):  # the JSON sometimes isn't rendered on the first read
        m = re.search(r'text: "(\{.*\})"', read_page(url))
        if m:
            break
        time.sleep(PAUSE)
    data = []
    if m:
        try:
            data = json.loads(m.group(1).encode().decode("unicode_escape")).get("data", [])
        except ValueError:
            data = []
    if not data:
        return {}
    want = company_key(name)
    exact = [d for d in data if company_key(d["name"]) == want or company_key(d["name"]).startswith(want)
             or (len(company_key(d["name"])) >= 4 and want.startswith(company_key(d["name"])))]
    if not exact:  # never borrow another company's rating
        return {}
    best = max(exact, key=lambda d: d.get("reviewCount") or 0)
    out = {"ab_url": f"https://www.ambitionbox.com/reviews/{best['url']}-reviews",
           "ab_rating": best.get("rating"), "ab_reviews": best.get("reviewCount"), "ab_name": best["name"]}
    time.sleep(PAUSE)
    r = read_page(out["ab_url"])
    m = re.search(r"([\d.]+) based on ([\d.,]+[kKlL]?) Reviews", r)
    if m:
        out["ab_rating"], out["ab_reviews"] = float(m.group(1)), num(m.group(2))
    for key, label in (("ab_job_security", "Job Security"), ("ab_wlb", "Work-Life Balance")):
        m = re.search(r"([\d.]+) - (?:\w+: )?" + label, r) or re.search(r"([\d.]+)\s*" + label, r)
        out[key] = float(m.group(1)) if m else None
    return out


# ---------------- Glassdoor (needs the user's Glassdoor login in this Chrome) ----------------
def glassdoor_facts(name):
    a = read_page("https://www.glassdoor.co.in/Reviews/index.htm?employerName=" + urllib.parse.quote(name))
    if re.search(r"(?i)verify you are human|are you a robot|cloudflare", a):
        return {}  # never try to get past a bot check
    want = company_key(name)
    for m in re.finditer(r'heading "([^"]+)" \[level=2\]: - link "[^"]+": - /url: (/Overview/[^\s]+) - text: Rated ([\d.]+) out of 5'
                         r'.*?link "([\d,.]+[kK]?) reviews"', a):
        if company_key(m.group(1)).startswith(want) or want.startswith(company_key(m.group(1))):
            return {"gd_url": "https://www.glassdoor.co.in" + m.group(2), "gd_rating": float(m.group(3)), "gd_reviews": num(m.group(4))}
    return {}


# ---------------- gate ----------------
def _curve(x, pts):
    """Piecewise-linear score over (x, score) points; clamps at both ends."""
    if x <= pts[0][0]:
        return pts[0][1]
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        if x <= x1:
            return y0 + (y1 - y0) * (x - x0) / (x1 - x0)
    return pts[-1][1]


def _log_curve(n, pts):
    return _curve(math.log10(max(n, 1)), [(math.log10(a), b) for a, b in pts])


PRIOR_RATING, PRIOR_WEIGHT = 3.4, 30  # few reviews -> pulled toward a typical 3.4


def gate(tier, f, today_year=None):
    """Company score 0-100 (user rule, 16 Dec 2026), replacing the old hard cut-offs:
         35% rating  : AmbitionBox + Glassdoor weighted by review count, then shrunk toward 3.4 when reviews are few
         35% size    : real employees (LinkedIn members capped by the official band; ex/stale profiles can inflate members)
         20% stability: company age, public/MNC, tier, AmbitionBox job security
         10% eng depth: LinkedIn members in Engineering
       >= 60 pass (apply) | 45-59 maybe (apply if strong fit or < 100 applicants) | < 45 fail.
       Hard floors (fail whatever the score): official size <= 10, under 30 real employees, adjusted rating < 2.7."""
    today_year = today_year or datetime.now().year
    why, floors = [], []
    lo, hi = band_bounds(f.get("li_size"))
    members, eng = f.get("li_members"), f.get("li_engineers")

    # size: members, but never above 1.5x the official band's top (stale profiles); the band's bottom if no members
    est = None
    if members is not None:  # 0 members listed is a real signal (nobody works there per LinkedIn), not missing data
        est = min(members, int(hi * 1.5)) if hi else members
    elif lo:
        est = lo
    if tier == 1 and not est:
        size_s, size_note = 100.0, "tier 1"
    elif est is not None:
        size_s, size_note = _log_curve(est, [(20, 0), (60, 40), (200, 70), (1000, 100)]), f"~{est} employees"
    else:  # no LinkedIn company page found: usually a very small company; verify before applying
        size_s, size_note = 15.0, "size unknown (no LinkedIn page found: verify)"
    if hi is not None and hi <= 10:
        floors.append(f"official size {f.get('li_size')}")
    elif est is not None and est < 30 and tier != 1:
        floors.append(f"only ~{est} employees")

    # rating: both sites weighted by review count, then Bayesian shrink toward the prior
    pairs = [(f.get("ab_rating"), f.get("ab_reviews") or 0, "AB"), (f.get("gd_rating"), f.get("gd_reviews") or 0, "GD")]
    pairs = [(r, n, src) for r, n, src in pairs if r is not None and n > 0]
    n_tot = sum(n for _, n, _ in pairs)
    if pairs:
        raw = sum(r * n for r, n, _ in pairs) / n_tot
        adj = (raw * n_tot + PRIOR_RATING * PRIOR_WEIGHT) / (n_tot + PRIOR_WEIGHT)
        rating_s = _curve(adj, [(2.5, 0), (3.0, 40), (3.5, 70), (4.0, 100)])
        rating_note = f"rating {adj:.2f} (" + ", ".join(f"{src} {r} on {n}" for r, n, src in pairs) + ")"
        if adj < 2.7 and n_tot >= 20:
            floors.append(f"rating {adj:.2f}")
    else:
        rating_s, rating_note = 35.0, "no reviews"

    # stability
    stab = 50.0
    founded = f.get("li_founded")
    if founded:
        age = today_year - int(founded)
        stab += 25 if age >= 10 else 15 if age >= 5 else -25 if age <= 2 else 0
    if (f.get("li_type") or "").lower().startswith("public"):
        stab += 20
    stab += {1: 25, 2: 10, 3: -10}.get(tier, 0)
    js = f.get("ab_job_security")
    if js is not None:
        stab += -15 if js < 3.0 else 10 if js >= 3.5 else 0
    stab = max(0.0, min(100.0, stab))

    # engineering depth
    if eng:
        eng_s = _log_curve(eng, [(5, 0), (15, 40), (50, 70), (200, 100)])
    else:
        eng_s = 60.0 if tier == 1 else 30.0

    score = round(0.35 * rating_s + 0.35 * size_s + 0.20 * stab + 0.10 * eng_s)
    verdict = "fail" if floors else "pass" if score >= 60 else "maybe" if score >= 45 else "fail"
    why.append(f"score {score} (size {size_s:.0f} · rating {rating_s:.0f} · stability {stab:.0f} · eng {eng_s:.0f})")
    why += [size_note, rating_note]
    if founded:
        why.append(f"founded {founded}")
    if js is not None and js < 3.0:
        why.append(f"⚠ job security {js}")
    if floors:
        why.append("floor: " + ", ".join(floors))
    return verdict, "; ".join(why), est, score


def check(conn, name, recheck=False):
    key = company_key(name)
    row = conn.execute("SELECT * FROM companies WHERE key=?", (key,)).fetchone()
    if row and row["checked_at"] and not recheck:
        return dict(row)
    tier = row["tier"] if row else None
    facts = {}
    if tier != 1:
        slug = linkedin_find(name)
        if slug:
            time.sleep(PAUSE)
            facts.update(linkedin_facts(slug))
    facts.update(ambitionbox_facts(name))
    time.sleep(PAUSE)
    facts.update(glassdoor_facts(name))
    verdict, why, est, score = gate(tier, facts)
    if not row:
        conn.execute("INSERT OR IGNORE INTO companies(key, name, curated, updated_at) VALUES(?,?,0,?)", (key, name, db.now_iso()))
    cols = ["li_url", "li_id", "li_size", "li_members", "li_engineers", "li_founded", "li_type", "li_dtu",
            "ab_url", "ab_rating", "ab_reviews", "ab_job_security", "ab_wlb", "gd_url", "gd_rating", "gd_reviews"]
    conn.execute(f"UPDATE companies SET {', '.join(c + '=?' for c in cols)}, emp_est=?, gate=?, gate_why=?, gate_score=?, checked_at=? WHERE key=?",
                 [facts.get(c) for c in cols] + [est, verdict, why, score, db.now_iso(), key])
    conn.commit()
    return dict(conn.execute("SELECT * FROM companies WHERE key=?", (key,)).fetchone())


def show(r):
    print(f"{r['name'][:30]:30} {str(r.get('gate')).upper():7} | {r.get('gate_why')}"
          + (f" | DTU alumni: {r['li_dtu']}" if r.get("li_dtu") else ""))


def pending_companies(conn, limit):
    return [r["company"] for r in conn.execute(
        """SELECT j.company, MAX(j.first_seen) seen FROM jobs j LEFT JOIN companies c ON c.key=j.company_key
           WHERE (j.status='shortlisted' OR (j.status='new' AND j.hidden=0)) AND c.checked_at IS NULL AND j.company IS NOT NULL
           GROUP BY j.company_key ORDER BY seen DESC LIMIT ?""", (limit,))]


def main(argv):
    db.init()
    conn = db.connect()
    if argv[:1] == ["--show"]:
        for n in argv[1:]:
            r = conn.execute("SELECT * FROM companies WHERE key=?", (company_key(n),)).fetchone()
            show(dict(r)) if r else print(n, ": not checked")
        return
    if "--rescore" in argv:  # no page loads: recompute from the saved facts
        for r in conn.execute("SELECT * FROM companies WHERE checked_at IS NOT NULL").fetchall():
            verdict, why, est, score = gate(r["tier"], dict(r))
            conn.execute("UPDATE companies SET gate=?, gate_why=?, emp_est=?, gate_score=? WHERE key=?", (verdict, why, est, score, r["key"]))
            show({**dict(r), "gate": verdict, "gate_why": why})
        conn.commit()
        return
    recheck = "--recheck" in argv
    names = [a for a in argv if not a.startswith("--")]
    if "--pending" in argv:
        lim = int(argv[argv.index("--limit") + 1]) if "--limit" in argv else 20
        names = [n for n in names if not n.isdigit()] + pending_companies(conn, lim)
    for n in names:
        try:
            show(check(conn, n, recheck))
        except Exception as e:  # keep going; one bad page shouldn't stop the batch
            print(f"{n[:30]:30} ERROR   | {e}")


if __name__ == "__main__":
    main(sys.argv[1:])
