"""Fetchers for company career pages hosted on public ATS platforms.

Every fetcher returns normalized job dicts and only fetches full descriptions
for jobs that pass the cheap title/location pre-filter and aren't cached yet.
"""
import asyncio

import httpx

from ..scoring import quick_pass
from ..textutil import html_to_text, parse_any_date


def _job(source, slug, ext_id, comp, title, location, url, **kw):
    return {
        "id": f"{source}:{slug}:{ext_id}",
        "source": source,
        "source_kind": "ats",
        "ext_id": str(ext_id),
        "company": comp["name"],
        "company_key": comp["key"],
        "title": (title or "").strip(),
        "location": location,
        "url": url,
        **kw,
    }


async def _gather_limited(coros, limit=4):
    sem = asyncio.Semaphore(limit)

    async def run(c):
        async with sem:
            try:
                return await c
            except Exception:
                return None

    return await asyncio.gather(*(run(c) for c in coros))


# ---------------- Greenhouse ----------------
def greenhouse_cover_letter(detail: dict):
    for q in detail.get("questions") or []:
        names = " ".join(f.get("name", "") for f in q.get("fields") or [])
        if "cover_letter" in names or "cover letter" in (q.get("label") or "").lower():
            return "required" if q.get("required") else "optional"
    return None


async def greenhouse(client: httpx.AsyncClient, comp, known: set):
    slug = comp["ats_id"]
    r = await client.get(f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs")
    r.raise_for_status()
    jobs = []
    for j in r.json().get("jobs", []):
        loc = (j.get("location") or {}).get("name") or ""
        if not quick_pass(j.get("title", ""), loc):
            continue
        jobs.append(_job("greenhouse", slug, j["id"], comp, j["title"], loc, j.get("absolute_url"),
                         posted_at=parse_any_date(j.get("first_published") or j.get("updated_at"))))

    async def detail(job):
        rr = await client.get(f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs/{job['ext_id']}", params={"questions": "true"})
        if rr.status_code == 200:
            d = rr.json()
            job["description"] = html_to_text(d.get("content"))
            job["meta"] = {"cover_letter": greenhouse_cover_letter(d)}

    await _gather_limited([detail(j) for j in jobs if j["id"] not in known])
    return jobs


# ---------------- Lever ----------------
async def lever(client, comp, known: set):
    slug = comp["ats_id"]
    r = await client.get(f"https://api.lever.co/v0/postings/{slug}", params={"mode": "json"})
    r.raise_for_status()
    jobs = []
    for j in r.json():
        cat = j.get("categories") or {}
        locs = [cat.get("location") or ""] + [l for l in (cat.get("allLocations") or []) if l != cat.get("location")]
        loc = ", ".join(l for l in locs if l)
        if j.get("country") == "IN" and "india" not in loc.lower():
            loc = f"{loc} (India)".strip()
        if not quick_pass(j.get("text", ""), loc):
            continue
        parts = [j.get("descriptionPlain") or ""]
        for lst in j.get("lists") or []:
            parts.append(f"{lst.get('text', '')}\n{html_to_text(lst.get('content'))}")
        parts.append(j.get("additionalPlain") or "")
        sal = j.get("salaryRange") or {}
        salary = f"{sal.get('currency', '')} {sal.get('min')}-{sal.get('max')} {sal.get('interval', '')}".strip() if sal.get("min") else None
        jobs.append(_job("lever", slug, j["id"], comp, j.get("text"), loc, j.get("hostedUrl"),
                         apply_url=j.get("applyUrl"), remote=1 if j.get("workplaceType") == "remote" else None,
                         description="\n\n".join(p for p in parts if p).strip(),
                         posted_at=parse_any_date(j.get("createdAt")), salary_text=salary,
                         meta={"workplace": j.get("workplaceType"), "commitment": cat.get("commitment")}))
    return jobs


# ---------------- Ashby ----------------
async def ashby(client, comp, known: set):
    slug = comp["ats_id"]
    r = await client.get(f"https://api.ashbyhq.com/posting-api/job-board/{slug}", params={"includeCompensation": "true"})
    r.raise_for_status()
    jobs = []
    for j in r.json().get("jobs", []):
        if j.get("isListed") is False:
            continue
        locs = [j.get("location") or ""] + [s.get("location", "") for s in (j.get("secondaryLocations") or [])]
        country = (((j.get("address") or {}).get("postalAddress") or {}).get("addressCountry") or "")
        loc = ", ".join(l for l in locs if l)
        if country and country.lower() not in loc.lower():
            loc = f"{loc} ({country})"
        if not quick_pass(j.get("title", ""), loc):
            continue
        comp_sum = (j.get("compensation") or {}).get("compensationTierSummary")
        jobs.append(_job("ashby", slug, j["id"], comp, j.get("title"), loc, j.get("jobUrl"),
                         apply_url=j.get("applyUrl"), remote=1 if j.get("isRemote") else None,
                         description=j.get("descriptionPlain") or html_to_text(j.get("descriptionHtml")),
                         posted_at=parse_any_date(j.get("publishedAt")), salary_text=comp_sum,
                         meta={"workplace": j.get("workplaceType"), "employment": j.get("employmentType")}))
    return jobs


# ---------------- SmartRecruiters ----------------
async def smartrecruiters(client, comp, known: set):
    slug = comp["ats_id"]
    jobs, offset = [], 0
    while offset < 500:
        r = await client.get(f"https://api.smartrecruiters.com/v1/companies/{slug}/postings",
                             params={"limit": 100, "offset": offset, "country": "in"})
        r.raise_for_status()
        data = r.json()
        for j in data.get("content", []):
            l = j.get("location") or {}
            loc = l.get("fullLocation") or ", ".join(x for x in [l.get("city"), l.get("region"), l.get("country")] if x)
            if (l.get("country") or "").lower() == "in" and "india" not in loc.lower():
                loc += ", India"
            if not quick_pass(j.get("name", ""), loc):
                continue
            jobs.append(_job("smartrecruiters", slug, j["id"], comp, j.get("name"), loc,
                             f"https://jobs.smartrecruiters.com/{slug}/{j['id']}",
                             remote=1 if l.get("remote") else None,
                             posted_at=parse_any_date(j.get("releasedDate")), meta={"ref": j.get("ref")}))
        offset += 100
        if offset >= data.get("totalFound", 0):
            break

    async def detail(job):
        rr = await client.get(job["meta"]["ref"])
        if rr.status_code == 200:
            d = rr.json()
            secs = ((d.get("jobAd") or {}).get("sections") or {})
            job["description"] = "\n\n".join(
                f"{(secs[k] or {}).get('title', '')}\n{html_to_text((secs[k] or {}).get('text'))}"
                for k in ("jobDescription", "qualifications", "additionalInformation") if secs.get(k))
            job["apply_url"] = d.get("applyUrl")

    await _gather_limited([detail(j) for j in jobs if j["id"] not in known])
    return jobs


# ---------------- Workday ----------------
def parse_workday(spec: str):
    host, site = spec.strip().replace("https://", "").split("/", 1)
    tenant = host.split(".")[0]
    return host, tenant, site.strip("/")


async def workday(client, comp, known: set, terms=None, pages=3):
    host, tenant, site = parse_workday(comp["ats_id"])
    base = f"https://{host}/wday/cxs/{tenant}/{site}"
    seen, jobs = set(), []
    for term in terms or ["software engineer India"]:
        for page in range(pages):
            r = await client.post(f"{base}/jobs", json={"appliedFacets": {}, "limit": 20, "offset": page * 20, "searchText": term},
                                  headers={"Accept": "application/json", "Content-Type": "application/json"})
            if r.status_code != 200:
                break
            data = r.json()
            posts = data.get("jobPostings") or []
            for p in posts:
                path = p.get("externalPath")
                if not path or path in seen:
                    continue
                seen.add(path)
                loc = p.get("locationsText") or ""
                if not quick_pass(p.get("title", ""), loc):
                    continue
                jobs.append(_job("workday", tenant, path.rsplit("_", 1)[-1] if "_" in path else path, comp, p.get("title"), loc,
                                 f"https://{host}/en-US/{site}{path}", posted_at=parse_any_date(p.get("postedOn")),
                                 meta={"path": path}))
            if len(posts) < 20:
                break

    async def detail(job):
        rr = await client.get(f"{base}{job['meta']['path']}", headers={"Accept": "application/json"})
        if rr.status_code == 200:
            info = rr.json().get("jobPostingInfo") or {}
            job["description"] = html_to_text(info.get("jobDescription"))
            locs = [info.get("location") or ""] + list(info.get("additionalLocations") or [])
            job["location"] = ", ".join(l for l in locs if l) or job["location"]
            job["url"] = info.get("externalUrl") or job["url"]
            if info.get("remoteType") and "remote" in str(info.get("remoteType")).lower():
                job["remote"] = 1

    await _gather_limited([detail(j) for j in jobs if j["id"] not in known])
    return jobs


FETCHERS = {"greenhouse": greenhouse, "lever": lever, "ashby": ashby, "smartrecruiters": smartrecruiters, "workday": workday}


# ======================= Indian / SMB careers platforms (verified 2026-12) =======================
import html as _html_mod
import json as _json
import re as _re


async def keka_raw(client, tenant):
    r = await client.get(f"https://{tenant}.keka.com/careers/")
    if "TenantNotFound" in str(r.url):
        return None
    m = _re.search(r"ats/documents/([0-9a-f-]{36})", r.text)
    if not m:
        return None
    rr = await client.get(f"https://{tenant}.keka.com/careers/api/embedjobs/default/active/{m.group(1)}")
    rr.raise_for_status()
    return rr.json() or []


def _keka_loc(j):
    return "; ".join(", ".join(x for x in [l.get("city"), l.get("state"), l.get("countryName")] if x) for l in j.get("jobLocations") or [])


async def keka(client, comp, known: set):
    t = comp["ats_id"]
    out = []
    for j in await keka_raw(client, t) or []:
        loc = _keka_loc(j)
        if not quick_pass(j.get("title", ""), loc):
            continue
        out.append(_job("keka", t, j["id"], comp, j.get("title"), loc, f"https://{t}.keka.com/careers/jobdetails/{j['id']}",
                        description=html_to_text(j.get("description")), posted_at=parse_any_date(j.get("publishedOn")),
                        meta={"experience": j.get("experience"), "department": j.get("departmentName")}))
    return out


def _zoho_host(t):
    return t if "." in t else f"{t}.zohorecruit.in"


async def zoho_raw(client, t):
    host = _zoho_host(t)
    r = await client.get(f"https://{host}/jobs/Careers")
    if r.status_code != 200 or "Page does not exist" in r.text[:3000]:
        return None
    m = _re.search(r'<input[^>]*id="jobs"[^>]*value="([^"]*)"', r.text) or _re.search(r'<input[^>]*value="([^"]*)"[^>]*id="jobs"', r.text)
    if not m:
        return None
    try:
        return _json.loads(_html_mod.unescape(m.group(1))) or []
    except ValueError:
        return None


def _zoho_loc(j):
    return ", ".join(x for x in [j.get("City"), j.get("State"), j.get("Country")] if x)


async def zoho(client, comp, known: set):
    t = comp["ats_id"]
    host = _zoho_host(t)
    out = []
    for j in await zoho_raw(client, t) or []:
        title = j.get("Posting_Title") or j.get("Job_Opening_Name") or ""
        loc = _zoho_loc(j)
        if not quick_pass(title, loc):
            continue
        out.append(_job("zoho", host.split(".")[0], j["id"], comp, title, loc, f"https://{host}/jobs/Careers/{j['id']}",
                        description=html_to_text(j.get("Job_Description")), posted_at=parse_any_date(j.get("Date_Opened")),
                        meta={"experience": j.get("Work_Experience"), "job_type": j.get("Job_Type")}))
    return out


async def workable_raw(client, acct):
    r = await client.get(f"https://apply.workable.com/api/v1/widget/accounts/{acct}", params={"details": "true"})
    if r.status_code != 200:
        return None
    return r.json().get("jobs") or []


def _workable_loc(j):
    locs = ["; ".join(", ".join(x for x in [l.get("city"), l.get("region"), l.get("country")] if x) for l in j.get("locations") or [])]
    base = ", ".join(x for x in [j.get("city"), j.get("state"), j.get("country")] if x)
    return "; ".join(x for x in [base] + locs if x)


async def workable(client, comp, known: set):
    acct = comp["ats_id"]
    out = []
    for j in await workable_raw(client, acct) or []:
        loc = _workable_loc(j)
        if not quick_pass(j.get("title", ""), loc):
            continue
        out.append(_job("workable", acct, j.get("shortcode"), comp, j.get("title"), loc, j.get("url"),
                        apply_url=j.get("application_url"), description=html_to_text(j.get("description")),
                        posted_at=parse_any_date(j.get("published_on")), remote=1 if j.get("telecommuting") else None))
    return out


async def recruitee_raw(client, slug):
    r = await client.get(f"https://{slug}.recruitee.com/api/offers/")
    if r.status_code != 200:
        return None
    return r.json().get("offers") or []


def _recruitee_loc(j):
    return j.get("location") or ", ".join(x for x in [j.get("city"), j.get("country_code")] if x)


async def recruitee(client, comp, known: set):
    slug = comp["ats_id"]
    out = []
    for j in await recruitee_raw(client, slug) or []:
        loc = _recruitee_loc(j)
        if j.get("country_code") == "IN" and "india" not in loc.lower():
            loc += ", India"
        if not quick_pass(j.get("title", ""), loc):
            continue
        desc = html_to_text((j.get("description") or "") + (j.get("requirements") or ""))
        out.append(_job("recruitee", slug, j["id"], comp, j.get("title"), loc, j.get("careers_url"),
                        apply_url=j.get("careers_apply_url"), description=desc, posted_at=parse_any_date(j.get("published_at")),
                        remote=1 if j.get("remote") else None))
    return out


async def eightfold(client, comp, known: set, terms=("software", "developer", "AI engineer"), pages=3):
    """ats_id = "<careers host>|<domain>", e.g. "careers.qualcomm.com|qualcomm.com". Throttles fast → slow & small."""
    host, domain = comp["ats_id"].split("|", 1)
    seen, out = set(), []
    for term in terms:
        for pg in range(pages):
            await asyncio.sleep(2.5)
            r = await client.get(f"https://{host}/api/pcsx/search",
                                 params={"domain": domain, "query": term, "location": "India", "start": pg * 10})
            if r.status_code == 429:
                return out
            if r.status_code != 200:
                break
            data = (r.json() or {}).get("data") or {}
            pos = data.get("positions") or []
            for p in pos:
                if p["id"] in seen:
                    continue
                seen.add(p["id"])
                loc = "; ".join(p.get("standardizedLocations") or p.get("locations") or [])
                if not quick_pass(p.get("name", ""), loc):
                    continue
                url = p.get("positionUrl") or f"/careers/job/{p['id']}"
                out.append(_job("eightfold", domain.split(".")[0], p["id"], comp, p.get("name"), loc,
                                url if url.startswith("http") else f"https://{host}{url}",
                                posted_at=parse_any_date(p.get("postedTs")), meta={"pid": p["id"], "host": host, "domain": domain}))
            if len(pos) < 10:
                break

    async def detail(job):
        await asyncio.sleep(2.5)
        rr = await client.get(f"https://{host}/api/pcsx/position_details",
                              params={"position_id": job["meta"]["pid"], "domain": domain, "hl": "en"})
        if rr.status_code == 200:
            d = (rr.json() or {}).get("data") or {}
            job["description"] = html_to_text(d.get("jobDescription"))

    for j in [j for j in out if j["id"] not in known][:15]:
        try:
            await detail(j)
        except Exception:
            pass
    return out


FETCHERS.update({"keka": keka, "zoho": zoho, "workable": workable, "recruitee": recruitee, "eightfold": eightfold})

# raw listers + location extractors used by discovery validation
RAW = {"keka": (keka_raw, _keka_loc, lambda j: j.get("title")),
       "zoho": (zoho_raw, _zoho_loc, lambda j: j.get("Posting_Title") or j.get("Job_Opening_Name")),
       "workable": (workable_raw, _workable_loc, lambda j: j.get("title")),
       "recruitee": (recruitee_raw, _recruitee_loc, lambda j: j.get("title"))}
