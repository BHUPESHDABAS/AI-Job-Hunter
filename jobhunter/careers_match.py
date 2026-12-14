"""For jobs found on LinkedIn/Naukri, find the same role on the company's own careers page.

Applying direct usually means a far smaller applicant pile than LinkedIn/Naukri one-click applies.
Order: (1) the portal's own off-site apply link, (2) careers-page jobs we already fetched,
(3) discover the company's careers platform now and fetch its jobs, (4) a careers search link.
"""
import asyncio
import difflib
import json
import re
from urllib.parse import quote_plus, urlparse

import httpx

from . import db
from .companies import PROBES, _validate, slug_candidates
from .fetchers import ats as ats_mod
from .formfill import merge_meta
from .textutil import BROWSER_UA, title_key

NOISE = re.compile(r"\b(i{1,3}|iv|1|2|3|sr|senior|junior|jr|associate|level|l\d|remote|hybrid|onsite|on-site|"
                   r"india|gurugram|gurgaon|noida|delhi|bengaluru|bangalore|mumbai|pune|hyderabad|immediate joiner|"
                   r"wfo|wfh|f2f|interview|urgent|hiring)\b")


SYNONYMS = [(r"generative ai|gen ai|gen-ai", "genai"), (r"full[\s-]?stack", "fullstack"), (r"back[\s-]?end", "backend"),
            (r"front[\s-]?end", "frontend"), (r"software development engineer|software engineer|\bswe\b", "sde"),
            (r"machine learning", "ml"), (r"artificial intelligence", "ai"), (r"node\.?js", "node"), (r"react\.?js", "react"), (r"\bdeveloper\b|\bprogrammer\b", "engineer")]
GENERIC = {"engineer", "developer", "sde", "software", "and", "the", "of", "for", "with", "-", "&", "programmer"}


def _norm(t):
    s = NOISE.sub(" ", title_key(t))
    for rx, rep in SYNONYMS:
        s = re.sub(rx, rep, s)
    return re.sub(r"\s+", " ", s).strip()


def similarity(a, b) -> float:
    na, nb = _norm(a), _norm(b)
    if not na or not nb:
        return 0.0
    ta, tb = set(na.split()), set(nb.split())
    da, dbb = ta - GENERIC, tb - GENERIC
    if (da or dbb) and not (da & dbb):  # the role-defining words must overlap ("ai" vs "data" → no)
        return 0.0
    jacc = len(ta & tb) / max(1, len(ta | tb))
    return max(jacc, difflib.SequenceMatcher(None, na, nb).ratio() if jacc >= 0.4 else 0.0)


def _offsite(url):
    if not url:
        return None
    host = urlparse(url).netloc.lower()
    return url if host and "linkedin.com" not in host and "naukri.com" not in host else None


def best_ats_match(conn, company_key, title):
    rows = conn.execute("SELECT id, title, url FROM jobs WHERE source_kind='ats' AND company_key=?", (company_key,)).fetchall()
    best = max(rows, key=lambda r: similarity(title, r["title"]), default=None)
    if best is not None:
        s = similarity(title, best["title"])
        if s >= 0.72:
            return {"job_id": best["id"], "title": best["title"], "url": best["url"], "score": round(s, 2)}
    return None


async def _discover_company(client, conn, key, name, log):
    """Try to find this company's careers platform (no Workday probing: too many guesses)."""
    for slug in slug_candidates({"name": name})[:8]:
        results = await asyncio.gather(*(fn(client, slug) for _, fn in PROBES), return_exceptions=True)
        for (ats, _), ok in zip(PROBES, results):
            sid = ok if isinstance(ok, str) else slug
            if (ok is True or isinstance(ok, str)) and await _validate(client, ats, sid, name):
                conn.execute("UPDATE companies SET ats=?, ats_id=?, discovered_at=?, discover_tried_at=? WHERE key=?",
                             (ats, sid, db.now_iso(), db.now_iso(), key))
                conn.commit()
                log(f"  careers match: found {name}'s careers page ({ats}: {sid})")
                return ats, sid
    conn.execute("UPDATE companies SET discover_tried_at=? WHERE key=?", (db.now_iso(), key))
    conn.commit()
    return None


async def match_portal_jobs(conn, log, max_jobs=40, max_discover=15):
    rows = conn.execute(
        """SELECT j.id, j.title, j.company, j.company_key, j.apply_url, j.meta, c.ats, c.ats_id, c.discovered_at, c.discover_tried_at, c.name AS cname
           FROM jobs j LEFT JOIN companies c ON c.key=j.company_key
           WHERE j.source IN ('linkedin','naukri') AND j.hidden=0 AND j.status IN ('new','shortlisted')
             AND (j.meta IS NULL OR j.meta NOT LIKE '%"careers_checked": true%')
           ORDER BY COALESCE(j.final_score, j.rule_score, 0) DESC LIMIT ?""", (max_jobs,)).fetchall()
    if not rows:
        return {"checked": 0}
    stats = {"checked": 0, "on_careers_page": 0, "direct_link": 0, "search_link": 0, "companies_discovered": 0}
    discovered = 0
    fetched_companies = set()
    async with httpx.AsyncClient(timeout=20, headers={"User-Agent": BROWSER_UA}, follow_redirects=True) as client:
        for r in rows:
            stats["checked"] += 1
            patch = {"careers_checked": True}
            match = best_ats_match(conn, r["company_key"], r["title"])
            ats, ats_id = r["ats"], r["ats_id"]
            if not match and not r["discovered_at"] and not r["discover_tried_at"] and discovered < max_discover and r["company_key"]:
                discovered += 1
                found = await _discover_company(client, conn, r["company_key"], r["cname"] or r["company"], log)
                if found:
                    ats, ats_id = found
                    stats["companies_discovered"] += 1
            if not match and ats and ats_id and ats != "workday" and r["company_key"] not in fetched_companies:
                fetched_companies.add(r["company_key"])
                try:
                    comp = {"key": r["company_key"], "name": r["cname"] or r["company"], "ats_id": ats_id}
                    jobs = await ats_mod.FETCHERS[ats](client, comp, set())
                    now = db.now_iso()
                    for j in jobs:
                        db.upsert_job(conn, j, now)
                    conn.commit()
                    match = best_ats_match(conn, r["company_key"], r["title"])
                except Exception as e:
                    log(f"  careers match: couldn't fetch {r['company']} ({type(e).__name__})")
            direct = _offsite(r["apply_url"])
            if match:
                patch["careers_match"] = match
                stats["on_careers_page"] += 1
            elif direct:
                patch["careers_direct"] = direct
                stats["direct_link"] += 1
            else:
                patch["careers_search"] = ("https://www.google.com/search?q=" +
                                           quote_plus(f'"{r["company"]}" careers "{_norm(r["title"]) or r["title"]}"'))
                stats["search_link"] += 1
            merge_meta(conn, r["id"], patch)
    log(f"  careers match: {stats}")
    return stats
