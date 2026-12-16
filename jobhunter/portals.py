"""Logged-in portals (Naukri search + apply, LinkedIn search) inside the tool's Chrome window.

Account-safety rules:
  * read data the page itself loads (Naukri's own JSON responses, LinkedIn's visible cards),
  * rotate a few searches per run, pause like a human, hard daily caps (browser.count_view),
  * LinkedIn: read only — you apply yourself,
  * Naukri: Apply is clicked only when you press "Apply on Naukri" in the dashboard.
"""
import json
import random
import re
import threading
from urllib.parse import quote

from . import browser, config, db
from .browser import CapReached, count_view, views_left
from .formfill import merge_meta
from .scoring import quick_pass
from .textutil import company_key, days_ago, html_to_text, parse_any_date


def _wait(page, a, b):
    page.wait_for_timeout(random.uniform(a, b) * 1000)


def _cfg():
    return config.settings().get("portals", {}) or {}


def _hours_since_fetch(conn):
    """Hours since the last successful Naukri + LinkedIn fetch (None if never)."""
    from datetime import datetime, timezone
    last = db.kv_get(conn, "portals_last_ok")
    try:
        return (datetime.now(timezone.utc) - datetime.fromisoformat(last)).total_seconds() / 3600 if last else None
    except ValueError:
        return None


def _window_days(conn, first_run_days=7) -> int:
    """Posted-within window sized to the gap since the last fetch, so runs 2-3x a day read only the last 24 h
    (fast, nothing re-read) and a skipped day still misses nothing. Naukri's jobAge takes 1/3/7/15/30 days."""
    if _max_age():
        return 1  # strict mode: only the last 24 h, whatever the gap since the last run
    h = _hours_since_fetch(conn)
    if h is None:
        return first_run_days
    return 1 if h <= 24 else 3 if h <= 72 else first_run_days


def _max_age() -> int:
    """portals.max_posted_age_days: keep only jobs posted within this many days (0 = no limit)."""
    return int(_cfg().get("max_posted_age_days", 0) or 0)


def _too_old(job, unknown_ok=True) -> bool:
    """True if the job was posted before the max-age limit. posted_at is a date, so 1 = today or yesterday.
    unknown_ok: keep jobs with no posted date (searches already filter by date; recommendation lists don't)."""
    lim = _max_age()
    if not lim:
        return False
    d = days_ago(job.get("posted_at"))
    if d is None:
        return not unknown_ok
    return d > lim


def _rotate(conn, key, items, n):
    if not items:
        return []
    start = int(db.kv_get(conn, key, 0)) % len(items)
    db.kv_set(conn, key, start + n)
    return [items[(start + i) % len(items)] for i in range(min(n, len(items)))]


# ======================= Naukri =======================
def _nk_slug(s):
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


def _nk_job(j: dict) -> dict:
    ph = {x.get("type"): x.get("label") for x in j.get("placeholders") or []}
    url = j.get("jdURL") or ""
    if url.startswith("/"):
        url = "https://www.naukri.com" + url
    head = f"Experience required: {ph.get('experience', '')}\nSkills: {j.get('tagsAndSkills', '')}\n\n"
    sal = ph.get("salary")
    amb = j.get("ambitionBoxData") or {}
    return {
        "id": f"naukri:{j['jobId']}", "source": "naukri", "source_kind": "portal", "ext_id": str(j["jobId"]),
        "company": j.get("companyName"), "company_key": company_key(j.get("companyName")),
        "title": (j.get("title") or "").strip(), "location": ph.get("location"), "url": url,
        "apply_url": j.get("companyApplyUrl") or j.get("applyRedirectUrl"),
        "posted_at": parse_any_date(j.get("createdDate")),
        "salary_text": sal if sal and "not disclosed" not in sal.lower() else None,
        "description": head + html_to_text(j.get("jobDescription")),
        "meta": {"consultant": bool(j.get("consultant")), "external_apply": bool(j.get("companyApplyJob")),
                 "questionnaire": bool(j.get("questionnaireIdPresent")), "experience": ph.get("experience"),
                 "ambitionbox_rating": amb.get("AggregateRating")},
    }


def naukri_fetch(w, conn, known: set, log) -> list[dict]:
    c = _cfg().get("naukri", {}) or {}
    if not c.get("enabled", True):
        return []
    page = w.new_page()
    captured: list[dict] = []
    rec_tags: dict[str, str] = {}   # jobId → Naukri recommendation tab it came from
    cur_tab = {"name": None}

    def on_resp(r):
        on_rec_page = cur_tab["name"] is not None
        if r.request.resource_type not in ("xhr", "fetch"):
            return
        if not ("jobapi/v3/search" in r.url or "recom-jobs" in r.url or (on_rec_page and "naukri.com" in r.url)):
            return
        try:
            got = r.json().get("jobDetails") or []
        except Exception:
            return
        if not isinstance(got, list):
            return
        captured.extend(got)
        if on_rec_page:  # every tab of the recommended page (each may use a different endpoint)
            for j in got:
                if j.get("jobId") and rec_tags.get(j["jobId"]) in (None, "Recommended"):
                    rec_tags[j["jobId"]] = cur_tab["name"]
        elif "recom-jobs" in r.url:  # Naukri's "recommended" widget on search pages
            for j in got:
                if j.get("jobId"):
                    rec_tags.setdefault(j["jobId"], "Recommended")

    page.on("response", on_resp)
    searches = _rotate(conn, "naukri_cursor",
                       [(k, l) for k in c.get("keywords", []) for l in c.get("locations", ["delhi-ncr"])],
                       int(c.get("searches_per_run", 8)))
    age = _window_days(conn, int(c.get("job_age_days", 7)))  # 1 day when run daily or more often
    log(f"  naukri: jobs posted in the last {age} day(s)")
    max_pages = int(c.get("max_pages_per_search", 8))
    have = {r["ext_id"] for r in conn.execute("SELECT ext_id FROM jobs WHERE source='naukri'")}
    seen_run: set = set()

    def load(u):
        count_view(conn, "naukri")
        with page.expect_response(lambda r: "jobapi/v3/search" in r.url or "recom-jobs" in r.url, timeout=20000):
            page.goto(u, wait_until="domcontentloaded", timeout=60000)
        _wait(page, 3, 6)
        page.mouse.wheel(0, random.randint(800, 1600))
        _wait(page, 1.2, 2.5)

    try:
        # Incremental crawl: newest first (sort=f), page until a page has nothing we haven't seen.
        # Keep enough of today's Naukri budget for the full descriptions + recommendation tabs.
        reserve = int(c.get("details_per_run", 45)) + 6
        for k, l in searches:
            if views_left(conn, "naukri") <= reserve:
                log(f"  naukri: stopping searches to keep {reserve} page views for descriptions")
                break
            pages, dry = 0, 0
            for pg in range(1, max_pages + 1):
                if pg > 1 and views_left(conn, "naukri") <= reserve:
                    break
                u = (f"https://www.naukri.com/{_nk_slug(k)}-jobs-in-{l}{'' if pg == 1 else f'-{pg}'}"
                     f"?experience={c.get('experience', 2)}&jobAge={age}&sort=f")
                before = len(captured)
                try:
                    load(u)
                except CapReached:
                    raise
                except Exception:
                    log(f"  naukri: no results data for '{k}' page {pg}")
                    break
                pages += 1
                batch = captured[before:]
                # Only jobs we have never stored count as "new". Jobs another keyword already found in this
                # run must not end the crawl: date-sorted Naukri results match loosely, so every keyword's
                # first page is mostly the same newest postings and the relevant ones sit on later pages.
                fresh = [b for b in batch if b.get("jobId") and b["jobId"] not in have]
                novel = [b for b in fresh if b["jobId"] not in seen_run]
                seen_run.update(b.get("jobId") for b in batch)
                if not batch or len(batch) < 20:
                    break  # last page
                if age > 1 and not fresh:
                    break  # wide window: older pages are already stored
                # Daily runs: results match loosely, so pages overlap heavily with other keywords.
                # Stop after two pages in a row that add nothing new (not stored, not seen this run).
                dry = 0 if novel else dry + 1
                if dry >= 2:
                    break
            log(f"  naukri: '{k}' ({l}, last {age}d, newest first) → {pages} page(s), {len(seen_run)} jobs so far")
        if c.get("recommended", True):
            # Naukri's own matches for your profile: every tab (Handpicked / Applies / Preferences / You might like)
            cur_tab["name"] = "Handpicked for you"
            load("https://www.naukri.com/mnjuser/recommendedjobs")
            log(f"  naukri: 'Handpicked for you' → {sum(1 for v in rec_tags.values() if v == 'Handpicked for you')} jobs")
            for tab in ("Applies", "Preferences", "You might like"):
                try:
                    el = page.get_by_text(re.compile(rf"^{tab}\s*\(\d+\)$")).first
                    if not el.count():
                        log(f"  naukri: '{tab}' tab not found on the page")
                        continue
                    cur_tab["name"] = tab
                    el.scroll_into_view_if_needed(timeout=5000)
                    el.click(timeout=8000)
                    _wait(page, 3.5, 5.5)  # the tab's jobs arrive as JSON (endpoint varies by tab)
                    page.mouse.wheel(0, random.randint(800, 1600))
                    _wait(page, 1.5, 2.5)
                    log(f"  naukri: '{tab}' → {sum(1 for v in rec_tags.values() if v == tab)} jobs")
                except Exception as e:
                    log(f"  naukri: couldn't open the '{tab}' recommendations tab ({type(e).__name__})")
            cur_tab["name"] = None
            log(f"  naukri: recommended for your profile → {len(rec_tags)} jobs across tabs")
    except CapReached as e:
        log(f"  naukri: {e}")
    page.remove_listener("response", on_resp)

    jobs, seen, old = [], set(), 0
    for j in captured:
        if not j.get("jobId") or j["jobId"] in seen:
            continue
        seen.add(j["jobId"])
        job = _nk_job(j)
        if j["jobId"] in rec_tags:
            job["meta"]["recommended"] = f"Naukri: {rec_tags[j['jobId']]}"
        if _too_old(job, unknown_ok=j["jobId"] not in rec_tags):
            old += 1
            continue
        if quick_pass(job["title"], job["location"] or ""):
            jobs.append(job)
    jobs.sort(key=lambda x: not x["meta"].get("recommended"))  # profile matches get full descriptions first
    if old:
        log(f"  naukri: dropped {old} job(s) posted more than {_max_age()} day(s) ago")
    log(f"  naukri: {len(seen)} unique jobs, {len(jobs)} pass title/location filter "
        f"({sum(1 for x in jobs if x['meta'].get('recommended'))} recommended for your profile)")

    # full descriptions for new ones (each is a normal job-page visit)
    detail = {"d": None}

    def on_job(r):
        if "jobapi/v4/job/" in r.url:
            try:
                detail["d"] = r.json()
            except Exception:
                pass

    page.on("response", on_job)
    fetched = 0
    have_full = {r["id"] for r in conn.execute("SELECT id FROM jobs WHERE source='naukri' AND meta LIKE '%\"full_desc\": true%'")}
    for job in [j for j in jobs if j["id"] not in have_full][: int(c.get("details_per_run", 20))]:
        try:
            count_view(conn, "naukri")
        except CapReached as e:
            log(f"  naukri: {e}")
            break
        detail["d"] = None
        try:
            with page.expect_response(lambda r: "jobapi/v4/job/" in r.url, timeout=20000) as resp:
                page.goto(job["url"], wait_until="domcontentloaded", timeout=60000)
            detail["d"] = resp.value.json()
        except Exception:
            pass
        _wait(page, 3, 6)
        d = (detail["d"] or {}).get("jobDetails") or {}
        if d.get("description"):
            job["description"] = job["description"].split("\n\n", 1)[0] + "\n\n" + html_to_text(d["description"])
            job["meta"].update({"full_desc": True, "apply_count": d.get("applyCount"), "consultant": bool(d.get("consultant")) or job["meta"]["consultant"]})
            fetched += 1
    page.remove_listener("response", on_job)
    log(f"  naukri: fetched {fetched} full descriptions")
    return jobs


APPLIED_RX = re.compile(r"successfully applied|you have applied|application (sent|submitted)|applied to\b", re.I)


def naukri_apply(w, job_id: str):
    """Runs only when you click "Apply on Naukri" for this job in the dashboard."""
    conn = db.connect()
    job = dict(conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone())
    cap = int((config.settings().get("browser") or {}).get("naukri_applies_per_day", 15))
    done_today = int(db.kv_get(conn, f"naukri_applies:{db.today()}", 0))
    if done_today >= cap:
        return f"Daily Naukri apply limit ({cap}) reached; try tomorrow or raise browser.naukri_applies_per_day."
    page = w.new_page()
    count_view(conn, "naukri")
    page.goto(job["url"], wait_until="domcontentloaded", timeout=60000)
    _wait(page, 3, 6)

    def mark_applied(via):
        conn.execute("UPDATE jobs SET status='applied', status_at=? WHERE id=?", (db.now_iso(), job_id))
        db.log_event(conn, job_id, "status", {"status": "applied", "via": via})
        conn.commit()

    if page.locator("#already-applied").count() or page.get_by_role("button", name=re.compile(r"^\s*applied\s*$", re.I)).count():
        mark_applied("naukri (already applied)")
        return f"{job['company']}: you had already applied on Naukri. Marked as Applied."

    ext = page.locator("#company-site-button")
    if not ext.count():
        ext = page.get_by_role("button", name=re.compile(r"company site", re.I))
    if ext.count():
        url = None
        try:
            with page.expect_popup(timeout=10000) as pop:
                ext.first.click()
            pp = pop.value
            pp.wait_for_load_state("domcontentloaded")
            url = pp.url
        except Exception:
            pass
        merge_meta(conn, job_id, {"external_apply": True})
        if url:
            conn.execute("UPDATE jobs SET apply_url=? WHERE id=?", (url, job_id))
            conn.commit()
        return (f"{job['company']}: this job is applied on the company's own site (opened in a new tab). "
                "Use Fill & Review on the job to fill that form.")

    btn = page.locator("#apply-button").first
    if not btn.count():
        return f"{job['company']}: couldn't find Naukri's Apply button. The tab is open; apply there yourself."
    _wait(page, 1.2, 2.5)
    btn.click()
    page.wait_for_timeout(5000)
    db.kv_set(conn, f"naukri_applies:{db.today()}", done_today + 1)
    body = page.inner_text("body")[:30000]
    if APPLIED_RX.search(body) or page.locator("#already-applied").count():
        mark_applied("naukri apply")
        return f"✓ Applied to {job['company']} on Naukri."
    if page.locator("[class*='chatbot'], [class*='Chatbot']").count() or re.search(r"recruiter.{0,20}question|answer.{0,30}question", body, re.I):
        w.watch(job_id, page, lambda p: bool(APPLIED_RX.search(p.inner_text("body")[:30000])))
        return (f"{job['company']}: Naukri is asking the recruiter's questions. Answer them in the browser tab to finish; "
                "it's marked Applied automatically when done.")
    w.watch(job_id, page, lambda p: bool(APPLIED_RX.search(p.inner_text("body")[:30000])))
    return f"{job['company']}: clicked Apply; Naukri didn't confirm yet. Please check the tab."


# ======================= LinkedIn (read-only) =======================
CARDS_JS = r"""
() => [...document.querySelectorAll('[role="button"][componentkey^="job-card-component-ref-"]')].map(el => ({
  id: el.getAttribute('componentkey').replace('job-card-component-ref-', ''),
  lines: el.innerText.split('\n').map(s => s.trim()).filter(Boolean)
}))
"""
ABOUT_JS = r"""
() => { const h = [...document.querySelectorAll('h2,h3')].find(e => /about the job/i.test(e.innerText)); if (!h) return null;
  let s = h.parentElement; for (let i = 0; i < 4 && s && s.innerText.length < 300; i++) s = s.parentElement;
  return s ? s.innerText.replace(/^About the job\s*/i, '').slice(0, 12000) : null; }
"""


REC_LINKS_JS = r"""
() => [...document.querySelectorAll('a[href]')]
  .filter(a => /^(show all|see the full list)/i.test((a.innerText || '').trim()) && /linkedin\.com\/jobs\/(search-results|collections)/.test(a.href))
  .map(a => ({href: a.href, text: (a.innerText || '').trim()}))
"""
APPLY_HREF_JS = r"""
() => { const a = [...document.querySelectorAll('a[aria-label]')].find(e => /apply on company website/i.test(e.getAttribute('aria-label')));
  return a ? a.getAttribute('href') : null; }
"""


def _li_apply_dest(href):
    """LinkedIn wraps off-site links as /safety/go/?url=<encoded>; return the real destination."""
    from urllib.parse import parse_qs, urlparse
    if not href:
        return None
    q = parse_qs(urlparse(href).query)
    dest = (q.get("url") or [href])[0]
    return dest if dest.startswith("http") and "linkedin.com" not in urlparse(dest).netloc else None


def _li_card(c):
    lines, out = c["lines"], []
    for l in lines:
        l2 = re.sub(r"\s*\(Verified job\)$", "", l)
        if not out or out[-1] != l2:
            out.append(l2)
    title = out[0] if out else ""
    rest = [l for l in out[1:] if l != title and l != "·"]
    company = rest[0] if rest else ""
    location = rest[1] if len(rest) > 1 else ""
    posted = next((l[7:] for l in out if l.lower().startswith("posted ")), None)
    return {"id": f"linkedin:{c['id']}", "source": "linkedin", "source_kind": "portal", "ext_id": c["id"],
            "company": company, "company_key": company_key(company), "title": title, "location": location,
            "url": f"https://www.linkedin.com/jobs/view/{c['id']}/", "posted_at": parse_any_date(posted),
            "remote": 1 if "remote" in location.lower() else None,
            "meta": {"easy_apply": "Easy Apply" in lines, "logged_in_source": True}}


def linkedin_fetch(w, conn, known: set, log) -> list[dict]:
    c = _cfg().get("linkedin", {}) or {}
    if not c.get("enabled", True):
        return []
    # LinkedIn's own filters (verified in the URL): f_TPR = posted within, sortBy=DD = most recent,
    # f_E = experience level, start = paging, f_EA = under 10 applicants, f_JIYN = in your network.
    days = _window_days(conn)
    tpr = f"r{days * 86400}"  # r86400 = 24 h, r259200 = 3 days, r604800 = 7 days
    log(f"  linkedin: jobs posted in the last {days} day(s)")
    common = f"&f_TPR={tpr}&sortBy=DD" + (f"&f_E={c['experience_levels']}" if c.get("experience_levels") else "")
    plan = [(f"{k} jobs in {l}", common, None)
            for k, l in _rotate(conn, "li_auth_cursor", [(k, l) for k in c.get("keywords", []) for l in c.get("locations", [])],
                                int(c.get("searches_per_run", 8)))]
    if c.get("special_passes", True) and db.kv_get(conn, "li_passes_day") != db.today():
        # once a day per location: high-response pools, tagged on the jobs they contain
        for l in c.get("locations", []):
            ptpr = tpr if _max_age() else "r604800"
            plan.append((f"{c.get('pass_keyword', 'software engineer')} jobs in {l}", f"&f_TPR={ptpr}&sortBy=DD&f_EA=true", "under_10"))
            plan.append((f"{c.get('pass_keyword', 'software engineer')} jobs in {l}", f"&f_TPR={ptpr}&sortBy=DD&f_JIYN=true", "in_network"))
        db.kv_set(conn, "li_passes_day", db.today())

    page = w.new_page()
    if c.get("recommended", True):
        # LinkedIn's own matches: "Jobs based on your preferences", "Jobs that match your profile",
        # "You'd be a top applicant" — each section's "Show all" list goes first in the plan.
        try:
            count_view(conn, "linkedin")
            page.goto("https://www.linkedin.com/jobs/", wait_until="domcontentloaded", timeout=60000)
            _wait(page, 4, 7)
            for _ in range(3):
                page.mouse.wheel(0, random.randint(900, 1400))
                _wait(page, 1, 2.2)
            links = page.evaluate(REC_LINKS_JS)
            rec = []
            for l in links[:4]:
                tag = "top_applicant" if "top applicant" in l["text"].lower() else "recommended"
                rec.append((l["href"], "", tag))
            plan = rec + plan
            log(f"  linkedin: {len(rec)} recommendation lists on your Jobs home page")
        except CapReached:
            raise
        except Exception as e:
            log(f"  linkedin: couldn't read recommendation lists — {type(e).__name__}")
    have = {r["ext_id"] for r in conn.execute("SELECT ext_id FROM jobs WHERE source='linkedin'")}
    cards: dict[str, dict] = {}
    tags: dict[str, set] = {}
    details: dict[str, dict] = {}
    budget = int(c.get("details_per_run", 25))
    rec_budget = budget // 3   # recommendation lists may use at most a third, so newest-first searches always get views
    rec_read = 0
    max_pages = int(c.get("max_pages", 3))

    def read_details(card_id):
        loc = page.locator(f'[role="button"][componentkey="job-card-component-ref-{card_id}"]').first
        if not loc.count():
            return None
        count_view(conn, "linkedin")
        loc.scroll_into_view_if_needed()
        _wait(page, 0.8, 1.8)
        loc.click()
        _wait(page, 3, 6)
        return {"about": page.evaluate(ABOUT_JS), "dest": _li_apply_dest(page.evaluate(APPLY_HREF_JS))}

    try:
        for q, params, tag in plan:
            pages = 0
            is_url = q.startswith("http")
            n_pages = 1 if is_url else (max_pages if not tag else 1)
            for pg in range(n_pages):
                count_view(conn, "linkedin")
                url = (q + (f"&start={pg * 25}" if pg else "")) if is_url else \
                    "https://www.linkedin.com/jobs/search-results/?keywords=" + quote(q) + params + (f"&start={pg * 25}" if pg else "")
                page.goto(url, wait_until="domcontentloaded", timeout=60000)
                _wait(page, 5, 9)
                for _ in range(3):  # scroll the results list like a person to load all cards
                    page.mouse.move(random.randint(350, 650), random.randint(500, 900))
                    page.mouse.wheel(0, random.randint(900, 1500))
                    _wait(page, 1.2, 3)
                got = page.evaluate(CARDS_JS)
                pages += 1
                fresh = [g for g in got if g["id"] not in have and g["id"] not in cards]
                for g in got:
                    cards.setdefault(g["id"], g)
                    if tag:
                        tags.setdefault(g["id"], set()).add(tag)
                # read new, relevant jobs while their cards are on screen
                is_rec = tag in ("recommended", "top_applicant")
                for g in fresh:
                    if budget <= 0 or (is_rec and rec_read >= rec_budget):
                        break
                    jj = _li_card(g)
                    if _too_old(jj, unknown_ok=not tag):
                        continue  # don't spend a page view on a job we won't keep
                    if quick_pass(jj["title"], jj["location"]):
                        d = read_details(g["id"])
                        if d:
                            details[g["id"]] = d
                            budget -= 1
                            rec_read += is_rec
                if not fresh or len(got) < 20:
                    break  # newest-first: once a page is all known, older pages are known too
            label = f"{tag.replace('_', ' ')} list" if q.startswith("http") else f"'{q}'" + (f" [{tag}]" if tag else "")
            log(f"  linkedin: {label} → {pages} page(s), {len(cards)} jobs so far")
    except CapReached as e:
        log(f"  linkedin: {e}")

    jobs, fetched, direct, old = [], 0, 0, 0
    for cid, card in cards.items():
        job = _li_card(card)
        if _too_old(job, unknown_ok=not tags.get(cid)):
            old += 1
            continue
        if not quick_pass(job["title"], job["location"]):
            continue
        for t in tags.get(cid, ()):
            job["meta"][t] = True
        if job["meta"].get("recommended") is True:
            job["meta"]["recommended"] = "LinkedIn: matches your profile/preferences"
        d = details.get(cid)
        if d:
            job["meta"]["apply_checked"] = True
            if d["about"]:
                job["description"] = d["about"]
                fetched += 1
            if d["dest"]:
                job["apply_url"] = d["dest"]
                job["meta"]["careers_direct"] = d["dest"]
                direct += 1
        jobs.append(job)
    if old:
        log(f"  linkedin: dropped {old} job(s) posted more than {_max_age()} day(s) ago")
    log(f"  linkedin: {len(cards)} unique, {len(jobs)} relevant; read {fetched} descriptions, {direct} apply on the company's own site")
    return jobs


# ======================= entry point for the pipeline =======================
def collect(w, known: set, log, out: list):
    conn = db.connect()
    for name, fn in (("naukri", naukri_fetch), ("linkedin", linkedin_fetch)):
        try:
            out.extend(fn(w, conn, known, log))
        except CapReached as e:
            log(f"  {name}: {e}")
        except Exception as e:
            log(f"  {name}: failed — {type(e).__name__}: {str(e)[:150]}")
    if out:
        db.kv_set(conn, "portals_last_ok", db.now_iso())
    w.close_if_idle()
    return f"{len(out)} jobs from logged-in portals"


def collect_blocking(known: set, log, timeout=5400) -> list[dict]:
    """Called from the pipeline (any thread). Runs the fetch on the browser worker and waits.
    The Naukri + LinkedIn fetch at human pacing can take over 30 minutes; the old 30-minute limit made the
    pipeline store only Naukri's jobs while LinkedIn's (appended to `out` a moment later) were lost."""
    import time
    out: list[dict] = []
    w = browser.worker()
    tid = w.submit("Fetch Naukri + LinkedIn", collect, known, log, out)
    t0 = time.time()
    while w.tasks[tid]["status"] in ("queued", "running") and time.time() - t0 < timeout:
        time.sleep(1)
    if w.tasks[tid]["status"] in ("queued", "running"):
        log(f"  portals: still fetching after {timeout // 60} min; storing the {len(out)} jobs collected so far "
            "(anything fetched later this run is not saved)")
    if w.tasks[tid]["status"] == "failed":
        log(f"  portals: {w.tasks[tid]['message']}")
    return list(out)


def linkedin_read_jobs(w, ids: list):
    """Open each LinkedIn job page (human pace) and store its description, apply destination and open/closed state."""
    conn = db.connect()
    page = w.new_page()
    done = closed = 0
    for jid in ids:
        ext = jid.split(":")[-1]
        try:
            count_view(conn, "linkedin")
        except CapReached as e:
            return f"Stopped: {e}. Read {done}, closed {closed}."
        page.goto(f"https://www.linkedin.com/jobs/view/{ext}/", wait_until="domcontentloaded", timeout=60000)
        _wait(page, 4, 7)
        body = page.inner_text("body")[:20000]
        if re.search(r"No longer accepting applications", body, re.I):
            conn.execute("UPDATE jobs SET hidden=1, hide_reason='closed' WHERE id=?", (jid,))
            closed += 1
        else:
            about = page.evaluate(ABOUT_JS)
            dest = _li_apply_dest(page.evaluate(APPLY_HREF_JS))
            patch = {"apply_checked": True, "easy_apply": bool(re.search(r"\bEasy Apply\b", body))}
            if dest:
                patch["careers_direct"] = dest
            if about:
                conn.execute("UPDATE jobs SET description=? WHERE id=?", (about, jid))
            if dest:
                conn.execute("UPDATE jobs SET apply_url=? WHERE id=?", (dest, jid))
            merge_meta(conn, jid, patch)
            done += 1
        conn.commit()
    w.close_if_idle()
    return f"Read {done} LinkedIn jobs, {closed} closed."
