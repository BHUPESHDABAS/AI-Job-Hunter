"""Company registry: curated YAML → DB, alias matching, ATS discovery."""
import asyncio
import json
import re

import httpx

from . import config, db
from .fetchers import ats as ats_mod
from .textutil import BROWSER_UA, company_key

ATS_KEYS = ("greenhouse", "lever", "ashby", "smartrecruiters", "workday", "keka", "zoho", "workable", "recruitee", "eightfold")


def sync_curated(conn) -> int:
    n = 0
    for c in config.companies():
        _ALIASES[company_key(c['name'])] = list(c.get('aliases') or [])
        key = company_key(c["name"])
        hint = next(((k, c[k]) for k in ATS_KEYS if c.get(k)), (None, None))
        row = conn.execute("SELECT key, ats, ats_id, tier_source FROM companies WHERE key=?", (key,)).fetchone()
        aliases = json.dumps(c.get("aliases") or [])
        if row:
            # a tier you changed in the dashboard wins over the YAML
            tier_sql = "tier" if row["tier_source"] == "manual" else "?"
            tier_args = () if row["tier_source"] == "manual" else (c.get("tier"),)
            conn.execute(
                f"""UPDATE companies SET name=?, tier={tier_sql}, tier_source=CASE WHEN tier_source='manual' THEN 'manual' ELSE 'curated' END,
                     type=?, aliases=?, curated=1, updated_at=? WHERE key=?""",
                (c["name"], *tier_args, c.get("type"), aliases, db.now_iso(), key))
            if hint[0] and (hint[0], hint[1]) != (row["ats"], row["ats_id"]):
                # new/changed hint in companies.yaml → needs verification by `discover`
                conn.execute("UPDATE companies SET ats=?, ats_id=?, discovered_at=NULL, discover_tried_at=NULL WHERE key=?",
                             (hint[0], hint[1], key))
        else:
            conn.execute(
                """INSERT INTO companies(key, name, tier, tier_source, type, ats, ats_id, aliases, curated, updated_at)
                   VALUES(?,?,?,?,?,?,?,?,1,?)""",
                (key, c["name"], c.get("tier"), "curated", c.get("type"), hint[0], hint[1], aliases, db.now_iso()))
        n += 1
    conn.commit()
    return n


def alias_index(conn) -> dict[str, str]:
    """Maps every known name/alias key → canonical company key."""
    idx = {}
    for r in conn.execute("SELECT key, name, aliases FROM companies"):
        idx[r["key"]] = r["key"]
        for a in json.loads(r["aliases"] or "[]"):
            idx.setdefault(company_key(a), r["key"])
    return idx


def ensure_company(conn, key: str, name: str):
    conn.execute("INSERT OR IGNORE INTO companies(key, name, curated, updated_at) VALUES(?,?,0,?)", (key, name, db.now_iso()))


# ---------------- discovery ----------------
_COMMON = {"the", "group", "india", "global", "digital", "times", "urban", "info", "pine", "square", "park", "tower",
           "bain", "arm", "ey", "ibm", "zs", "oyo", "pw", "cred", "zeta"}


def slug_candidates(c: dict) -> list[str]:
    name = re.sub(r"\(.*?\)", "", c["name"]).lower().replace("&", "and")
    words = re.findall(r"[a-z0-9]+", name)
    joined = "".join(words)
    cands = [joined, "-".join(words)]
    if words and len(words[0]) >= 5 and words[0] not in _COMMON:
        cands += [words[0]]
    first = words[0] if words else joined
    cands += [joined + "india", first + "india", joined + "careers", joined + "hq", joined + "technologies", joined + "tech"]
    for a in c.get("aliases") or []:
        aw = re.findall(r"[a-z0-9]+", a.lower().replace("&", "and"))
        if aw:
            cands.append("".join(aw))
    cands += list(c.get("slugs") or [])
    seen, out = set(), []
    for s in cands:
        if s and s not in seen and len(s) >= 3:
            seen.add(s)
            out.append(s)
    return out


async def _probe_greenhouse(client, slug):
    r = await client.get(f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs")
    return r.status_code == 200 and len(r.json().get("jobs", [])) > 0


async def _probe_lever(client, slug):
    r = await client.get(f"https://api.lever.co/v0/postings/{slug}", params={"mode": "json", "limit": 1})
    return r.status_code == 200 and isinstance(r.json(), list) and len(r.json()) > 0


async def _probe_ashby(client, slug):
    r = await client.get(f"https://api.ashbyhq.com/posting-api/job-board/{slug}")
    return r.status_code == 200 and len(r.json().get("jobs", [])) > 0


async def _probe_smartrecruiters(client, slug):
    r = await client.get(f"https://api.smartrecruiters.com/v1/companies/{slug}/postings", params={"limit": 1})
    return r.status_code == 200 and r.json().get("totalFound", 0) > 0


async def _probe_eightfold(client, spec):
    host, domain = spec.split("|", 1)
    r = await client.get(f"https://{host}/api/pcsx/search", params={"domain": domain, "query": "", "location": "India", "start": 0})
    return r.status_code == 200 and "positions" in r.text


async def _probe_workday(client, spec):
    host, site = spec.split("/", 1)
    tenant = host.split(".")[0]
    r = await client.post(f"https://{host}/wday/cxs/{tenant}/{site}/jobs",
                          json={"appliedFacets": {}, "limit": 1, "offset": 0, "searchText": ""},
                          headers={"Accept": "application/json", "Content-Type": "application/json"})
    return r.status_code == 200 and "jobPostings" in r.text


_INDIA_RX = re.compile(r"india|delhi|gurgaon|gurugram|noida|bengaluru|bangalore|mumbai|pune|hyderabad|chennai", re.I)


async def _name_on_page(client, ats, sid, company_name) -> bool:
    """Indian platforms (Keka/Zoho): every board 'has India jobs', so verify the board's own title names the company
    ("Jobs at X" / "Careers at X"). Keka pages without a title: accept only an exact full-name tenant."""
    words = [w for w in re.findall(r"[a-z0-9]+", re.sub(r"\(.*?\)", "", company_name.lower()))
             if w not in ("pvt", "ltd", "private", "limited", "inc", "india", "the", "technologies", "technology",
                          "services", "solutions", "group", "systems")]
    if not words:
        return False
    tenant = sid.split(".")[0].lower()
    alias_names = [company_name] + _ALIASES.get(company_key(company_name), [])
    url = f"https://{sid}.keka.com/careers/" if ats == "keka" else f"https://{sid}/jobs/Careers"
    try:
        r = await client.get(url)
    except Exception:
        return False
    m = re.search(r"<title[^>]*>(.*?)</title>", r.text, re.S | re.I)
    title = re.sub(r"[^a-z0-9]", "", (m.group(1) if m else "").lower())
    if not re.search(r"^(jobsat|careersat)", title):
        # no org title (Keka SPA / redirected): only an exact full-name tenant is trusted
        return tenant == "".join(words) or any(tenant == re.sub(r"[^a-z0-9]", "", a.lower()) for a in alias_names)
    org = re.sub(r"^(jobsat|careersat)", "", title)
    for nm in alias_names:
        w = [x for x in re.findall(r"[a-z0-9]+", nm.lower()) if x not in ("pvt", "ltd", "private", "limited", "inc", "india", "the")]
        core = "".join(w[:2]) if len(w) >= 2 else "".join(w)
        if len(core) >= 4 and (org.startswith(core) or core in org[:len(core) + 6]):
            return True
    return False


_ALIASES: dict = {}


async def _validate(client, ats, slug, company_name) -> bool:
    if ats in ("keka", "zoho") and not await _name_on_page(client, ats, slug, company_name):
        return False
    """Reject slug collisions (e.g. 'nucleus' → an unrelated US firm): the board must either carry the
    company's name or list at least one India location."""
    strict = lambda s: re.sub(r"[^a-z0-9]", "", (s or "").lower())  # no suffix stripping: "Nucleus Global" ≠ "Nucleus Software"
    want = strict(company_name)
    try:
        if ats == "greenhouse":
            b = (await client.get(f"https://boards-api.greenhouse.io/v1/boards/{slug}")).json()
            if want and strict(b.get("name")) == want:
                return True
            jobs = (await client.get(f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs")).json().get("jobs", [])
            locs = [(j.get("location") or {}).get("name", "") for j in jobs]
        elif ats == "lever":
            jobs = (await client.get(f"https://api.lever.co/v0/postings/{slug}", params={"mode": "json"})).json()
            locs = [" ".join([(j.get("categories") or {}).get("location") or "", j.get("country") or ""]) for j in jobs]
            locs = [l.replace(" IN", " India") for l in locs]
        elif ats == "ashby":
            jobs = (await client.get(f"https://api.ashbyhq.com/posting-api/job-board/{slug}")).json().get("jobs", [])
            locs = [j.get("location") or "" for j in jobs]
        elif ats in ats_mod.RAW:
            lister, loc_of, _ = ats_mod.RAW[ats]
            jobs = await lister(client, slug) or []
            locs = [loc_of(j) for j in jobs]
        elif ats == "smartrecruiters":
            d = (await client.get(f"https://api.smartrecruiters.com/v1/companies/{slug}/postings", params={"limit": 100})).json()
            locs = [((j.get("location") or {}).get("country") or "").replace("in", "India") for j in d.get("content", [])]
            if any(strict((j.get("company") or {}).get("name")) == want for j in d.get("content", [])):
                return True
        else:
            return True
    except Exception:
        return False
    return any(_INDIA_RX.search(l or "") for l in locs)


def _probe_raw(ats):
    async def fn(client, slug):
        if ats == "zoho":  # tenants live on .in or .com; return the host that works
            for host in (f"{slug}.zohorecruit.in", f"{slug}.zohorecruit.com"):
                if await ats_mod.RAW["zoho"][0](client, host):
                    return host
            return False
        return bool(await ats_mod.RAW[ats][0](client, slug))
    return fn


PROBES = [("greenhouse", _probe_greenhouse), ("lever", _probe_lever), ("ashby", _probe_ashby),
          ("smartrecruiters", _probe_smartrecruiters), ("keka", _probe_raw("keka")), ("zoho", _probe_raw("zoho")),
          ("workable", _probe_raw("workable")), ("recruitee", _probe_raw("recruitee"))]


def workday_candidates(c: dict) -> list[str]:
    words = re.findall(r"[a-z0-9]+", re.sub(r"\(.*?\)", "", c["name"]).lower())
    tenants = list(dict.fromkeys(["".join(words)] + ([words[0]] if words else [])))
    out = []
    for t in tenants:
        T = t.capitalize()
        for wd in (1, 3, 5, 12, 103):
            for site in ("External", "Careers", "External_Careers", f"{T}_Careers", f"{T}Careers", "External_Career_Site", "careers", "jobs"):
                out.append(f"{t}.wd{wd}.myworkdayjobs.com/{site}")
    return out


async def discover(log=print, only_missing=True, workday_for_mnc=True, retry_missing=False, portal_companies=False, limit=400):
    db.init()
    conn = db.connect()
    sync_curated(conn)
    curated = {company_key(c["name"]): c for c in config.companies()}
    rows = conn.execute("SELECT key, ats, ats_id, type, discovered_at, discover_tried_at FROM companies WHERE curated=1").fetchall()
    todo = [r for r in rows if not (only_missing and r["discover_tried_at"])]
    if retry_missing:  # e.g. after adding new careers platforms: re-probe every company without a source
        todo += [r for r in rows if r["discover_tried_at"] and not r["discovered_at"] and r not in todo]
        workday_for_mnc = False  # Workday was already probed for these
    if portal_companies:  # employers seen on LinkedIn/Naukri that aren't in companies.yaml
        extra = conn.execute(
            """SELECT c.key, c.name, c.ats, c.ats_id, c.type, c.discovered_at, c.discover_tried_at, COUNT(j.id) n
               FROM companies c JOIN jobs j ON j.company_key=c.key
               WHERE c.curated=0 AND c.discovered_at IS NULL AND j.source IN ('linkedin','naukri')
               GROUP BY c.key ORDER BY n DESC LIMIT ?""", (limit,)).fetchall()
        for r in extra:
            curated.setdefault(r["key"], {"name": r["name"]})
        todo += list(extra)
    failed_hints = []
    log(f"Discovering ATS for {len(todo)} companies (of {len(rows)} curated)…")
    sem = asyncio.Semaphore(16)
    found = {}

    async with httpx.AsyncClient(timeout=15, headers={"User-Agent": BROWSER_UA}, follow_redirects=True) as client:

        async def safe(fn, arg):
            async with sem:
                try:
                    return await fn(client, arg)
                except Exception:
                    return False

        async def one(r):
            c = curated.get(r["key"])
            if not c:
                return
            if r["ats"]:  # verify the hint from companies.yaml first
                probe = dict(PROBES).get(r["ats"]) or {"workday": _probe_workday, "eightfold": _probe_eightfold}.get(r["ats"])
                if probe and await safe(probe, r["ats_id"]):
                    found[r["key"]] = (r["ats"], r["ats_id"])
                    return
                failed_hints.append(f"{c['name']} ({r['ats']}: {r['ats_id']})")
            for slug in slug_candidates(c)[:6]:
                results = await asyncio.gather(*(safe(fn, slug) for _, fn in PROBES))
                for (ats, _), ok in zip(PROBES, results):
                    sid = ok if isinstance(ok, str) else slug  # zoho returns the working host
                    if ok and await _validate(client, ats, sid, c["name"]):
                        found[r["key"]] = (ats, sid)
                        return
            if workday_for_mnc and r["type"] in ("mnc", "consulting"):
                cands = workday_candidates(c)
                for i in range(0, len(cands), 8):
                    chunk = cands[i:i + 8]
                    results = await asyncio.gather(*(safe(_probe_workday, s) for s in chunk))
                    for spec, ok in zip(chunk, results):
                        if ok:
                            found[r["key"]] = ("workday", spec)
                            return

        await asyncio.gather(*(one(r) for r in todo))

    for name in failed_hints:
        log(f"  ✗ hint did not verify: {name}")
    hinted_failed_keys = [r["key"] for r in todo if r["ats"] and r["key"] not in found]
    for key in hinted_failed_keys:
        conn.execute("UPDATE companies SET ats=NULL, ats_id=NULL WHERE key=?", (key,))
    for r in todo:
        conn.execute("UPDATE companies SET discover_tried_at=? WHERE key=?", (db.now_iso(), r["key"]))
    for key, (ats, ats_id) in found.items():
        conn.execute("UPDATE companies SET ats=?, ats_id=?, discovered_at=? WHERE key=?", (ats, ats_id, db.now_iso(), key))
        log(f"  ✓ {curated[key]['name']}: {ats} ({ats_id})")
    conn.commit()
    total = conn.execute("SELECT COUNT(*) n FROM companies WHERE curated=1 AND ats IS NOT NULL").fetchone()["n"]
    log(f"Done. {len(found)} newly discovered; {total}/{len(rows)} curated companies have a fetchable careers source. "
        "The rest are still covered through LinkedIn.")
    conn.close()
    return found
