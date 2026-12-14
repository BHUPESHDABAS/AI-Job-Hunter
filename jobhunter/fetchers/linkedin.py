"""LinkedIn public (logged-out) job search. Slow and polite by design."""
import asyncio
import random
import re
from urllib.parse import urlencode

from bs4 import BeautifulSoup

from ..scoring import quick_pass
from ..textutil import BROWSER_UA, company_key, html_to_text, parse_any_date

SEARCH_URL = "https://www.linkedin.com/jobs/search"
MORE_URL = "https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search"
DETAIL_URL = "https://www.linkedin.com/jobs-guest/jobs/api/jobPosting/{}"
HEADERS = {"User-Agent": BROWSER_UA, "Accept-Language": "en-US,en;q=0.9",
           "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"}


class RateLimited(Exception):
    pass


def _parse_cards(html: str):
    soup = BeautifulSoup(html, "html.parser")
    out = []
    for card in soup.select("div.base-card, div.base-search-card"):
        urn = card.get("data-entity-urn") or ""
        m = re.search(r"jobPosting:(\d+)", urn)
        link = card.select_one("a.base-card__full-link")
        if not m and link:
            m = re.search(r"-(\d{8,})\?", link.get("href", "") + "?")
        if not m:
            continue
        t = card.select_one(".base-search-card__title")
        c = card.select_one(".base-search-card__subtitle")
        l = card.select_one(".job-search-card__location")
        d = card.select_one("time")
        out.append({
            "ext_id": m.group(1),
            "title": t.get_text(strip=True) if t else "",
            "company": c.get_text(strip=True) if c else "",
            "location": l.get_text(strip=True) if l else "",
            "posted_at": parse_any_date(d.get("datetime") if d else None),
            "url": f"https://www.linkedin.com/jobs/view/{m.group(1)}/",
        })
    return out


def _parse_detail(html: str):
    soup = BeautifulSoup(html, "html.parser")
    desc = soup.select_one(".show-more-less-html__markup") or soup.select_one(".description__text")
    criteria = {}
    for li in soup.select("li.description__job-criteria-item"):
        h = li.select_one("h3")
        v = li.select_one("span")
        if h and v:
            criteria[h.get_text(strip=True).lower()] = v.get_text(strip=True)
    applicants = soup.select_one(".num-applicants__caption")
    apply_url = None
    code = soup.select_one("code#applyUrl")
    if code:
        m = re.search(r'"(https?://[^"]+)"', code.decode_contents())
        if m:
            apply_url = m.group(1).replace("&amp;", "&")
    org = soup.select_one("a.topcard__org-name-link")
    return {
        "description": html_to_text(desc.decode_contents()) if desc else "",
        "meta": {
            "seniority": criteria.get("seniority level"),
            "employment_type": criteria.get("employment type"),
            "job_function": criteria.get("job function"),
            "industries": criteria.get("industries"),
            "applicants": applicants.get_text(strip=True) if applicants else None,
            "company_url": (org.get("href") or "").split("?")[0] if org else None,
            "easy_apply": apply_url is None,
        },
        "apply_url": apply_url,
    }


async def _get(client, url, delay):
    # LinkedIn allows short bursts then blocks for several minutes; on 429 we stop and resume next run.
    await asyncio.sleep(random.uniform(*delay))
    r = await client.get(url, headers=HEADERS)
    if r.status_code == 429:
        raise RateLimited()
    return r


def all_searches(cfg):
    searches = []
    for kw in cfg.get("keywords", []):
        for loc in cfg.get("locations", []):
            searches.append({"keywords": kw, "location": loc})
        if cfg.get("remote_india"):
            searches.append({"keywords": kw, "location": "India", "f_WT": "2"})
    return searches


async def fetch(client, cfg: dict, known: set, log=print, cursor: int = 0, backfill: list | None = None):
    """Returns (jobs, next_cursor). Runs a rotating slice of searches, then fetches descriptions for
    new cards plus `backfill` (stored jobs still missing a description)."""
    delay = tuple(cfg.get("delay_seconds") or (5, 9))
    pages = int(cfg.get("pages_per_query") or 1)
    max_details = int(cfg.get("max_detail_fetches_per_run") or 60)
    every = all_searches(cfg)
    n = min(len(every), int(cfg.get("max_searches_per_run") or 8))
    start = cursor % max(1, len(every))
    searches = [every[(start + i) % len(every)] for i in range(n)]
    done_searches = 0

    cards: dict[str, dict] = {}
    rate_limited = False
    try:
        for s in searches:
            params = {**s, "f_TPR": cfg.get("posted_within", "r604800")}
            if cfg.get("experience_levels"):
                params["f_E"] = cfg["experience_levels"]
            got = 0
            for p in range(pages):
                url = f"{SEARCH_URL}?{urlencode(params)}" if p == 0 else f"{MORE_URL}?{urlencode({**params, 'start': got})}"
                r = await _get(client, url, delay)
                if r.status_code != 200:
                    break
                batch = _parse_cards(r.text)
                if not batch:
                    break
                got += len(batch)
                for c in batch:
                    cards.setdefault(c["ext_id"], c)
            done_searches += 1
            log(f"  linkedin: '{s['keywords']}' @ {s['location']}{' (remote)' if s.get('f_WT') else ''} → {got} cards")
    except RateLimited:
        rate_limited = True
        log("  linkedin: rate-limited — stopping searches; the next run continues from here")
    next_cursor = start + done_searches

    candidates = [c for c in cards.values() if quick_pass(c["title"], c["location"])]
    log(f"  linkedin: {len(cards)} unique cards, {len(candidates)} pass title/location filter "
        f"(searches {done_searches}/{len(every)} this run)")

    jobs = []
    for c in candidates:
        jobs.append({"id": f"linkedin:{c['ext_id']}", "source": "linkedin", "source_kind": "portal", "ext_id": c["ext_id"],
                     "company": c["company"], "company_key": company_key(c["company"]), "title": c["title"],
                     "location": c["location"], "url": c["url"], "posted_at": c["posted_at"],
                     "remote": 1 if "remote" in c["location"].lower() else None})
    in_run = {j["id"] for j in jobs}
    need = [j for j in jobs if j["id"] not in known] + [b for b in (backfill or []) if b["id"] not in in_run]

    fetched = 0
    if not rate_limited:
        for job in need[:max_details]:
            try:
                r = await _get(client, DETAIL_URL.format(job["ext_id"]), delay)
            except RateLimited:
                log("  linkedin: rate-limited on descriptions — the rest are fetched next run")
                break
            if r.status_code == 200:
                job.update(_parse_detail(r.text))
                fetched += 1
            if job["id"] not in in_run:
                jobs.append(job)
    log(f"  linkedin: fetched {fetched} job descriptions ({max(0, len(need) - fetched)} still pending)")
    return jobs, next_cursor
