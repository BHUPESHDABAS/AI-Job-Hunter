# Build Guide: Personal Job Hunter

> **For the coding agent.** This document is a complete specification for building a personal job-search system: it discovers genuine jobs, filters and ranks them against one candidate's resume, fills applications for human review, and tracks the pipeline in a local dashboard.
>
> **How to use it:** work through it in order. **Do not write code until Phase 0 (Intake) is complete.** Build one phase at a time, test each phase against real data, and show the developer the results before moving on. Everything here was built and tested once already; the "Lessons learned" in each section are real bugs. Avoid them.

---

## 0. Non-negotiable rules

1. **A human submits every application.** The system fills forms and stops. It never clicks a final Submit / Apply button on its own initiative. The one exception is a portal "one-click apply" (for example Naukri) that runs **only** when the user clicks that job's apply button in the dashboard.
2. **Never ask for or store passwords.** Logged-in sites use a dedicated browser profile that the user logs into once, by hand.
3. **Never fabricate.** LLM-drafted answers use only facts from the candidate profile. Unknown → leave blank for the user.
4. **Never auto-answer questions about** gender, race/ethnicity, disability, veteran status, religion, caste, date of birth, marital status, **or work authorization in a country other than the candidate's own.** (A wrong "Yes" to "Are you authorized to work in the US?" is a false statement. This bug happened once.)
5. **Protect the user's accounts.** Real Chrome, visible window, human-like pacing, rotating searches, hard daily page-view caps per site. Prefer reading the data the site's own pages load over scraping hidden APIs.
6. **Everything stays local** (SQLite + local web server). The only outbound data is HTTP requests to job sites and prompts to the LLM.
7. **The LLM has a hard daily budget.** When it's reached, stop LLM work, notify the user, and show a banner.
8. **Ask, don't guess, about anything personal or anything that affects the user's accounts** (see Intake).
9. **Never hide jobs for salary.** Salary is shown and ranked, never used as a filter (users negotiate).

---

## Phase 0: Intake (ask before coding)

Ask the developer these questions, grouped and one group at a time. Record the answers in `config/profile.yaml` and `config/settings.yaml` (templates in §3).

**A. Candidate**
1. Please share your resume (PDF path or text). *Extract: name, email, phone, city, links, current company and title, experience (full-time years and internship months), education, skills, notable projects, publications.*
2. LinkedIn, GitHub, portfolio and LeetCode URLs (optional).
3. Absolute path to the resume PDF to upload in applications.

**B. Targets**
4. Target role titles (for example Full Stack Developer, AI Engineer, Software Engineer).
5. Preferred locations, and secondary locations with any different salary expectations. Remote OK? Hybrid OK?
6. Current CTC/salary (and the fixed part), the expected-salary answer to put on forms, and soft salary targets per location (display/ranking only).
7. Notice period, and the exact wording to use on forms. *If the user wants to claim "serving notice" without having resigned, flag the background-verification risk once and offer a truthful alternative such as "1 month, early release possible". The user decides.*
8. Company preferences: stability (established/listed/MNC vs startups), companies to exclude. The current employer is always excluded automatically.

**C. Sources and apply policy**
9. Which job portals do you use, and are you logged into them? (for example LinkedIn, Naukri, Instahyre, Indeed)
10. For each portal: **find only** (you apply yourself) or **one-click apply from the dashboard**? *Recommend "find only" for LinkedIn: account restrictions are common.*
11. Cover letters: generate them, or only flag "required/optional"?

**D. Runtime**
12. LLM access: which provider/CLI or API key, and the daily usage ceiling (for example "stay under 30–40% of my subscription's daily limit"). *Default here: Claude via the Claude Code CLI in headless mode (`claude -p`), using the user's existing login.*
13. Where should the project live, and OK to create a Python virtualenv there?
14. Automatic runs (for example 3×/day via launchd/cron) or manual only?

Restate the answers in a short summary and get confirmation before Phase 1.

---

## 1. Architecture

```
config/            profile.yaml · settings.yaml · companies.yaml   (human-edited)
data/              jobhunter.db (SQLite, WAL) · logs · llm_sandbox/ (empty cwd for LLM calls)
browser_profiles/  main/   (dedicated Chrome profile with the user's portal logins; gitignored)
jobhunter/
  config.py        load YAML
  db.py            schema, upsert (merges meta), kv store, LLM-usage table
  textutil.py      html→text, company_key, title_key, date parsing
  scoring.py       rule-based relevance, legitimacy, fit (no LLM)
  companies.py     curated registry → DB, alias index, careers-platform discovery
  fetchers/ats.py  Greenhouse, Lever, Ashby, SmartRecruiters, Workday, Keka, Zoho Recruit, Workable, Recruitee, Eightfold
  fetchers/linkedin.py  logged-out LinkedIn (optional; rate-limited)
  llm.py           headless LLM CLI wrapper + hard daily budget + notifications
  pipeline.py      run: fetch → store → rule-score → dedupe → careers-match → LLM-score → notify
  browser.py       single worker thread owning one visible Chrome window; caps; watches
  formfill.py      Fill & Review (label-driven form filler; never submits)
  portals.py       logged-in Naukri (search + apply) and LinkedIn (read-only) inside the browser worker
  careers_match.py find portal jobs on the company's own careers page
  login.py         one-time login helper
  __main__.py      CLI
web/
  app.py           FastAPI JSON API + static files
  static/          index.html · style.css · app.js  (plain JS, no build step)
scripts/           run_daily.sh · launchd plist (write it; install only if the user says yes)
```

**Stack:** Python 3.11+, FastAPI, Uvicorn, httpx (async), PyYAML, BeautifulSoup4, Playwright (driving installed Google Chrome via `channel="chrome"`), SQLite. Frontend: plain HTML/CSS/JS with the Poppins font.

**CLI** (`python -m jobhunter …`): `init`, `discover [--all] [--retry-missing] [--portal-companies]`, `run [--no-ats] [--no-linkedin] [--no-llm] [--no-portals]`, `rescore`, `serve`, `budget`, `login [sites…]`, `fill <job_id>`.

---

## 2. Build phases

| Phase | Deliverable | Done when |
|---|---|---|
| 1 | Config, DB, careers-page fetchers, logged-out LinkedIn, scoring, LLM scoring, dedupe, dashboard | A run stores real jobs; the dashboard ranks them with reasons; the LLM budget is enforced |
| 2 | Browser worker, login helper, Fill & Review, cover-letter detection, logged-in portals, portal apply, careers-page matching | Real forms fill correctly (tested **without** submitting); logged-in fetch works within caps |
| 2.5 | Coverage and quality: extra careers platforms, incremental newest-first portal crawl with the portals' own filters, response-chance tags, better duplicate detection, deadlines, source tabs (§13) | A second run the same day re-reads almost nothing; no visible near-duplicates; deadline jobs pinned |
| 3 (planned) | Trusted batch applying: daily approved queue, answer bank, Naukri questionnaire + LinkedIn Easy Apply engines, careers review sprint (§14) | Agreed with the user, then built |
| 4 (later) | Referral finder and drafts, tailored resume, follow-ups, interview prep, cover-letter drafting | Agreed with the user |

After each phase: run it on live data, inspect the output (screenshots for forms), fix, then report results honestly (what worked, what didn't, what was skipped).

---

## 3. Configuration templates

### `config/profile.yaml`
```yaml
name: <Full Name>
email: <email>
phone: "+<cc> <number>"
location: <City, Country>
links: {linkedin: "", github: "", leetcode: ""}
resume_pdf: /absolute/path/to/resume.pdf
current_company: "<employer>"          # jobs from this company are always excluded
current_title: <title>
experience: {full_time_years: 1.4, internship_months: 7}
compensation:
  current_ctc_lpa: 0
  current_fixed_lpa: 0
  expected_ctc_answer: "<text used on forms>"
  target_base_lpa_ncr: 0                # soft targets: display/rank only
  target_base_lpa_blr_mum: 0
notice_period: {answer: "<form wording>", days: 30, can_join_in_days: 15}
preferences:
  work_modes: [onsite, hybrid, remote]
  stability: "<one sentence on company preference>"
target_roles: [ ... ]
summary_for_llm: |                      # ≤ ~250 words; sent with every scoring batch
  <compact resume: role, years, employer, top projects with metrics, skills>
form_answers:                           # used by Fill & Review
  first_name: ...
  last_name: ...
  city: ...
  current_location: ...
  current_company_full: ...
  total_experience_years: "1.4"
  current_ctc: ...
  expected_ctc: ...
  notice_period: ...
  earliest_start: ...
  authorized_to_work_in_india: "Yes"    # the candidate's own country only
  needs_visa_sponsorship: "No"          # likewise
  willing_to_relocate: ...
  education_school: ...
  education_degree: ...
  graduation_year: ...
  how_did_you_hear: "Company careers page"
```

### `config/settings.yaml`
```yaml
linkedin:            # logged-out search; disable once logged-in portals work
  enabled: false
  keywords: [ ... ]
  locations: ["Gurugram, Haryana, India", ...]
  remote_india: true
  posted_within: r604800
  experience_levels: "2,3"
  max_searches_per_run: 8
  pages_per_query: 1
  delay_seconds: [5, 9]
  max_detail_fetches_per_run: 60
ats:
  enabled: true
  concurrency: 6
  workday_search_terms: ["software engineer India", "developer India"]
  workday_pages: 3
filters:
  max_age_days: 30                 # portal postings
  max_age_days_careers_page: 90    # still live on the company's own site = still open
llm:
  enabled: true
  model: haiku                     # scoring (cheap)
  form_model: sonnet               # drafting form answers (quality)
  min_rule_score: 45
  max_jobs_per_day: 200            # about $0.04 per 60 jobs on the small model
  batch_size: 8
  daily_budget_usd_equiv: 1.00     # hard cap; calibrate against the user's usage meter
  claude_bin: auto
server: {host: 127.0.0.1, port: 8765}
browser:
  daily_page_views: {linkedin: 90, naukri: 150, instahyre: 40}   # incremental crawl: later runs use few
  naukri_applies_per_day: 15
  delay_seconds: [4, 9]
portals:
  enabled: true
  naukri:   {enabled: true, keywords: [...], locations: [delhi-ncr], experience: 2, job_age_days: 7,
             searches_per_run: 8, max_pages_per_search: 8, details_per_run: 30, recommended: true}
  linkedin: {enabled: true, keywords: [...], locations: [Gurugram, Noida, Delhi, India remote],
             experience_levels: "2,3", searches_per_run: 8, max_pages: 3, details_per_run: 25,
             special_passes: true, pass_keyword: software engineer}
careers_match: {enabled: true, max_jobs_per_run: 60, max_discover_per_run: 30}
```

### `config/companies.yaml`
A curated list of 100–200 target companies in the user's locations, with a **stability tier** and optional careers-platform hints:
```yaml
companies:
  - {name: Adobe, tier: 1, type: mnc, workday: "adobe.wd5.myworkdayjobs.com/external_experienced"}
  - {name: Paytm, tier: 1, type: product, aliases: [One97 Communications]}
  - {name: Groww, tier: 1, type: product, greenhouse: groww}
```
- **Tiers:** 1 = listed / large MNC or GCC / profitable large; 2 = well-funded late-stage or established mid-size; 3 = early-stage, small, distressed or an agency.
- **Types:** mnc | product | services | consulting | hft.
- **Hints:** `greenhouse|lever|ashby|smartrecruiters|keka|workable|recruitee: <slug>`, `zoho: "<tenant>.zohorecruit.in"`, `workday: "<tenant>.wdN.myworkdayjobs.com/<site>"`, `eightfold: "<careers host>|<domain>"`, plus `aliases`.
- Also add the employers that keep appearing in the user's LinkedIn/Naukri results; `discover --portal-companies` finds their boards automatically.

Build the list from the user's locations and preferences, and tell the user the tiers are a starting point they should edit.

---

## 4. Data model (SQLite, WAL)

```sql
CREATE TABLE jobs (
  id TEXT PRIMARY KEY,               -- "<source>:<slug?>:<ext_id>", e.g. greenhouse:groww:123, linkedin:4498404334, naukri:0812...
  source TEXT NOT NULL,              -- greenhouse|lever|ashby|smartrecruiters|workday|linkedin|naukri
  source_kind TEXT NOT NULL,         -- ats (company careers page) | portal
  ext_id TEXT, company TEXT, company_key TEXT,
  title TEXT, location TEXT, loc_class TEXT, remote INTEGER,
  url TEXT, apply_url TEXT, description TEXT,
  posted_at TEXT, first_seen TEXT, last_seen TEXT, salary_text TEXT,
  meta TEXT,                         -- JSON: seniority, easy_apply, consultant, cover_letter, careers_match, full_desc, apply_checked...
  exp_min REAL, exp_max REAL,
  rule_score REAL, rule_breakdown TEXT, flags TEXT,
  hidden INTEGER DEFAULT 0, hide_reason TEXT,
  dedupe_key TEXT, duplicate_of TEXT,
  llm_score REAL, llm TEXT, llm_at TEXT, final_score REAL,
  status TEXT DEFAULT 'new', status_at TEXT, notes TEXT,
  apply_by TEXT                      -- application deadline (YYYY-MM-DD) parsed from the description
);
CREATE TABLE companies (key TEXT PRIMARY KEY, name TEXT, tier INTEGER, tier_source TEXT, type TEXT,
  ats TEXT, ats_id TEXT, careers_url TEXT, salary_band TEXT, note TEXT, aliases TEXT,
  curated INTEGER DEFAULT 0, discovered_at TEXT, discover_tried_at TEXT, updated_at TEXT);
CREATE TABLE runs (id INTEGER PRIMARY KEY AUTOINCREMENT, started TEXT, finished TEXT, status TEXT, stats TEXT, log TEXT);
CREATE TABLE llm_usage (id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, day TEXT, model TEXT, purpose TEXT,
  input_tokens INTEGER, output_tokens INTEGER, cache_tokens INTEGER, cost_usd REAL, ok INTEGER);
CREATE TABLE events (id INTEGER PRIMARY KEY AUTOINCREMENT, job_id TEXT, ts TEXT, type TEXT, data TEXT);
CREATE TABLE kv (k TEXT PRIMARY KEY, v TEXT);  -- cursors, daily counters (views:<site>:<date>), budget flags
```

- **Statuses:** new, shortlisted, applied, recruiter_call, interviewing, offer, rejected, skipped.
- **Upsert rules** (lessons learned):
  - Keep the **longer** description.
  - Refresh `location` only when full details were fetched (list views say things like "2 Locations").
  - **Merge** `meta` into the stored JSON. Never replace it, or flags learned earlier such as `cover_letter` and `full_desc` are lost.
  - A posting that reappears clears `hide_reason='closed'`.
- **`company_key`:** lowercase; drop parentheticals; remove " in India" / " of India" ("Accenture in India" = "Accenture services Pvt Ltd"); `&`→and; strip suffixes (pvt, ltd, inc, llp, technologies, solutions, services, software, india, group, labs, global…). Recompute it from the company name on every rescore, so normaliser fixes apply to old rows. Use the **strict** form (alphanumerics only, no suffix stripping) when checking that a careers board belongs to a company: "Nucleus Global" ≠ "Nucleus Software".
- **`dedupe_key`:** `company_key + "|" + dedupe_title(title)`. See §13.1.

---

## 5. Job sources

### 5.1 Company careers pages (public, preferred, "verified")

| Platform | List endpoint | Detail / notes |
|---|---|---|
| Greenhouse | `GET boards-api.greenhouse.io/v1/boards/{slug}/jobs` | `GET …/jobs/{id}?questions=true` → `content` (HTML, double-escaped) and `questions` (detect a cover-letter field and whether it's required) |
| Lever | `GET api.lever.co/v0/postings/{slug}?mode=json` | Everything in the list: `descriptionPlain`, `lists[]`, `categories.location/allLocations`, `workplaceType`, `country`, `hostedUrl`, `applyUrl`, `salaryRange` |
| Ashby | `GET api.ashbyhq.com/posting-api/job-board/{slug}?includeCompensation=true` | Everything in the list: `descriptionPlain`, `secondaryLocations`, `isRemote`, `publishedAt`, `jobUrl`, `applyUrl`, `compensationTierSummary` |
| SmartRecruiters | `GET api.smartrecruiters.com/v1/companies/{slug}/postings?limit=100&offset=&country=in` | `GET <ref>` → `jobAd.sections.*.text`, `applyUrl` |
| Workday | `POST https://{tenant}.wdN.myworkdayjobs.com/wday/cxs/{tenant}/{site}/jobs` with `{"appliedFacets":{},"limit":20,"offset":0,"searchText":"…"}` | `GET …/{site}{externalPath}` → `jobPostingInfo.jobDescription`, `location`, `additionalLocations`, `externalUrl`. Applying needs an account, so it's open-in-browser only |
| Keka | `GET https://{t}.keka.com/careers/` → regex `ats/documents/([0-9a-f-]{36})` → `GET https://{t}.keka.com/careers/api/embedjobs/default/active/{GUID}` (array of all jobs) | Fields `id`, `title`, `jobLocations[].{city,state,countryName}`, `publishedOn`, `description` (HTML), `experience`. Job URL `…/careers/jobdetails/{id}`. Missing tenant redirects to `TenantNotFound.html` |
| Zoho Recruit | `GET https://{t}.zohorecruit.in/jobs/Careers` (or `.com`); no JSON API: html-unescape and JSON-parse `<input type="hidden" id="jobs" value="…">` | `Posting_Title`/`Job_Opening_Name`, `City`, `State`, `Country`, `Date_Opened`, `Job_Description`, `Work_Experience`. Always HTTP 200; missing tenant → `<title>Page does not exist`. Store the working host (`.in`/`.com`) as `ats_id` |
| Workable | `GET https://apply.workable.com/api/v1/widget/accounts/{acct}?details=true` → `jobs[]` | `shortcode`, `title`, `city/state/country`, `locations[]`, `published_on`, `url`, `application_url`, `description`. Fake account → 404; many dormant accounts return 200 with 0 jobs |
| Recruitee | `GET https://{slug}.recruitee.com/api/offers/` → `offers[]` | `id`, `title`, `location`, `country_code`, `published_at`, `careers_url`, `careers_apply_url`, `description` + `requirements`, `remote`. Fake slug → 404 |
| Eightfold | `GET https://{host}/api/pcsx/search?domain={domain}&query=…&location=India&start=N` (10 per page) | Detail `GET /api/pcsx/position_details?position_id=…&domain=…&hl=en` → `jobDescription`. The old `/api/apply/v2/jobs` returns 403. **Throttles after about 6 quick requests:** wait 2.5 s between calls, stop on 429. Curated hint only (`host|domain`). Applying needs an account |

**Not supported:**
- **Darwinbox:** its list API sits behind a Cloudflare captcha. Do not try to bypass it.
- **Freshteam:** being shut down.
- **Cutshort:** has a public JSON endpoint, but its terms (section 7) forbid automated access and robots.txt blocks search. Manual use only. Tell the user to build a profile there.

- **Pre-filter before fetching details:** cheap title + location check (`quick_pass`). Fetch details only for jobs that pass and aren't cached yet.
- **Closed jobs:** if a company's board was fetched successfully and a stored `new` job from it is missing, mark it `closed`.

**Discovery** (`discover`): for each curated company without a verified platform, generate slug candidates and probe all four public APIs concurrently:
- **Slug candidates:** joined, hyphenated, first word (only if ≥5 characters and not a common word), `+india`, `+careers`, `+hq`, `+technologies`, aliases, explicit `slugs`.
- **Probes:** Greenhouse jobs > 0; Lever list non-empty; Ashby jobs > 0; SmartRecruiters `totalFound` > 0; Keka/Workable/Recruitee non-empty list; Zoho tries `.in` then `.com` and returns the working host. Try at most 6 slug candidates per company to keep bulk runs to minutes.
- **Keka/Zoho need a stricter check:** they are Indian platforms, so "has jobs in India" always passes. Accept a board only if its page `<title>` ("Jobs at X" / "Careers at X") names the company (first two significant words, or an alias). If there's no org title (Keka pages are often single-page apps), accept only a tenant that exactly equals the full company name or an alias. *Lesson:* without this, `bostonindia` matched BCG (it's Boston IT Solutions), `deutsche` matched Deutsche Telekom (Deutsche Consulting), and `quadeye` matched a staffing agency.
- **Workday** (MNCs only): probe tenant × `wd{1,3,5,12,103}` × common site names (`External`, `Careers`, `External_Careers`, `{T}_Careers`, `External_Career_Site`…).
- **Validate every hit:** the board's name strictly equals the company name, **or** at least one job is in the user's country. *Lesson:* without this, `nucleus`, `eternal`, `prism` and `parkcareers` matched unrelated firms, including a restaurant.
- **Verify hints from `companies.yaml` too** (several Workday hints were wrong). Track `discover_tried_at` so failures aren't re-probed every run. A changed hint resets it.
- `--retry-missing` re-probes companies without a source after new platforms are added (skip Workday, already probed). `--portal-companies` probes the employers seen in LinkedIn/Naukri jobs (most frequent first). One bulk pass found 41 boards; after Keka/Zoho title validation, 30 remained.
- **Filter job aggregators** (Jobgether, Jooble, Talent.com, Careerjet, Remotive…): they repost other companies' jobs. Reject with reason "Job aggregator (not the actual employer)".

### 5.2 Logged-out LinkedIn (optional)
- **Search page:** `https://www.linkedin.com/jobs/search?keywords=&location=&f_TPR=r604800&f_E=2,3` (about 60 cards).
- **More results:** `/jobs-guest/jobs/api/seeMoreJobPostings/search?...&start=`.
- **Detail:** `/jobs-guest/jobs/api/jobPosting/{id}` → `.show-more-less-html__markup`, criteria list, `code#applyUrl` (off-site apply).
- **Rate limit (lesson):** LinkedIn returns 429 after about 5–8 requests in a burst and blocks the IP for minutes. Rotate a few searches per run (keep a cursor in `kv`), wait 5–9 s, stop immediately on 429, backfill descriptions on later runs.
- Disable this once logged-in LinkedIn works; don't scrape logged out from the IP of an account in use.

### 5.3 Logged-in portals (browser worker, Phase 2)
All of this runs inside the browser worker (§8), using `count_view(site)` before every navigation and caps from settings.

**Naukri**
- **Search:** visit `https://www.naukri.com/{keyword-slug}-jobs-in-{location}?experience=N&jobAge=D&sort=f` and **wait for** the page's own `jobapi/v3/search` response (`page.expect_response`). Read `jobDetails[]`. `sort=f` = newest first. Page N = add `-N` to the path (`…-jobs-in-delhi-ncr-2?…`).
- **Incremental crawl** (§13.2): page each keyword until a page has no unseen job IDs (max `max_pages_per_search`). `jobAge` = 7 on the first run, then 1.
- *Lesson:* comma-separated keywords (`k=a, b, c`) don't work. Naukri merges them into one loose phrase (12,632 mostly irrelevant results). Use one search per keyword.
- **Recommended jobs:** `https://www.naukri.com/mnjuser/recommendedjobs` → `search/recom-jobs`.
- **Fields to use:**
  - Identity and text: `jobId`, `title`, `companyName`, `jdURL`, `jobDescription` (a snippet), `tagsAndSkills`.
  - `placeholders` (experience / salary / location), `createdDate` (epoch ms), `salaryDetail`.
  - Apply flags: `companyApplyJob` (applies on the company site), `companyApplyUrl` / `applyRedirectUrl`, `questionnaireIdPresent`.
  - Trust signals: `consultant` (agency flag), `ambitionBoxData.AggregateRating`.
- **Detail:** visit the job page and wait for `jobapi/v4/job/{id}` → `jobDetails.description`, `applyCount`, `consultant`. Set `meta.full_desc=true` so it isn't refetched. (Search snippets are over 200 characters, so don't use "has a description" as the cache test.)
- **Apply** (only from the dashboard button):
  - Open the job page.
  - If `#already-applied` is present, mark Applied.
  - If there's `#company-site-button` or an "Apply on company site" button, capture the popup URL, store it as `apply_url` and `meta.external_apply`, and tell the user to use Fill & Review.
  - Otherwise click `#apply-button`, wait about 5 s, and detect success by text (`successfully applied|application sent|applied to`). If a chatbot/questionnaire drawer appears, leave the tab open and watch for success.
  - Count applies against `naukri_applies_per_day`.

**LinkedIn (logged in, read-only)**
- The UI changed in 2026 to `/jobs/search-results/?keywords=…`, an AI search that **ignores the location parameter**. Put the location in the keywords (`"<kw> jobs in <city>"`).
- **These URL filters do work (verified):**

  | Param | Meaning |
  |---|---|
  | `f_TPR=r86400` / `r604800` | posted in the last 24 h / 7 days |
  | `sortBy=DD` | most recent first |
  | `f_E=2,3` | entry / associate level |
  | `start=25, 50…` | paging, 25 per page, no overlap |
  | `f_EA=true` | under 10 applicants |
  | `f_JIYN=true` | in your network |

  *Lesson:* without `f_TPR`, results included jobs **10 months old**. Combining `f_EA` and `f_JIYN` is too narrow (15 results), so run them as separate passes.
- **Plan per run:** rotate `searches_per_run` keyword × location searches (newest first, up to `max_pages`, incremental stop). **Once a day per location**, add one `f_EA=true` page and one `f_JIYN=true` page, and tag the jobs found `meta.under_10` / `meta.in_network`.
- **Read details while the cards are on screen** (click new, relevant cards right after each page loads). Cards from earlier pages can't be clicked later.
- **Cards:** `[role="button"][componentkey^="job-card-component-ref-<jobId>"]`. Its `innerText` lines are: title (repeated, optionally with " (Verified job)"), company, location, status lines, "Posted N ago", and "Easy Apply" when applicable.
- Scroll the list 3× with pauses to load about 25 cards.
- **Details:** click a card (human-like), wait 3–6 s, read the block under the `h2` "About the job".
- **Company-site apply link** (no click): the `a[aria-label="Apply on company website"]` href is `linkedin.com/safety/go/?url=<encoded destination>`. Decode `url` → `apply_url` and `meta.careers_direct`. Set `meta.apply_checked=true`.
- Job IDs match logged-out IDs (`linkedin:<id>`), so records merge.

**Instahyre:** the matched-jobs feed is `/api/v1/candidate_opportunities/candidate_matching?...` (`objects[]`). It returns nothing until the user's Instahyre profile and preferences are complete; check that before building it.

### 5.4 Careers-page matching (portal job → company's own posting)
For LinkedIn and Naukri jobs not yet checked (top N by score):
1. Fuzzy-match the title against careers-page jobs already stored for the same `company_key`.
2. If none, and the company was never tried, discover its platform (slug probes; no Workday), fetch its jobs, store them (the company then joins daily fetches), and match again.
3. Else use the portal's off-site apply URL → `careers_direct`.
4. Else store a search link: `google.com/search?q="<company>" careers "<title>"`.

**Title similarity:**
- Normalize: `title_key`, drop noise words (seniority, cities, "immediate joiner", "F2F interview"…).
- Synonyms: gen ai = generative ai, full-stack = fullstack, back end = backend, software development engineer = software engineer = swe = sde, developer = programmer = engineer, node.js = node.
- **Require overlap of role-defining tokens** (everything except generic words like engineer/developer/software).
- Score = max(token Jaccard, SequenceMatcher ratio if Jaccard ≥ 0.4). Match at ≥ 0.72.
- Lesson: without the overlap rule, "AI Engineer" matched "Senior Data Engineer".

---

## 6. Scoring (rule-based, 0–100)

**Location class** (word-boundary matching):

| Class | Points | Notes |
|---|---|---|
| ncr / primary | 15 | |
| remote_in_country | 14 | |
| country_any | 10 | |
| metro_high (secondary cities with a higher salary bar) | 6 | |
| other cities | 5 | |
| remote_unclear | 3 | |
| abroad | reject | |

- Lesson: "Indiana" contains "india". Use `\bindia\b`, and check a foreign-places regex (countries, US states, major foreign cities, "Remote - Brazil") **before** remote/unclear logic.

**Title** (first match wins):

| Title type | Points |
|---|---|
| full-stack | 25 |
| AI/ML/GenAI/LLM engineer or developer | 25 |
| software engineer/developer, SDE-1/2, MTS | 22 |
| backend / Python / Node | 20 |
| frontend / React | 13 |
| generic developer/engineer | 10 |
| none of these | reject |

- **Reject titles containing:** staff, principal, lead, manager, director, dir, AVP, head, VP, architect, chief, intern, trainee, fresher, SDE/engineer 3/III/4/IV, PMTS, LMTS, sales, support, QA/test/SDET, network, hardware, VLSI, embedded, SAP, Salesforce, designer, analyst, recruiter, content, SRE, data-center, ERP/Workday/Jira admin, people systems…
- **Penalties:** "Senior/Sr/SMTS" −15; SDE-2 level −4; a stack-mismatch word in the title (Java (not JavaScript), .NET, C#, PHP, Go, Ruby, Angular, iOS, Android, Flutter, C++, …) −12.
- Use lookarounds, not `\b`, for `.NET` and `C#`.

**Experience** (first mention in title + description): ranges like `2-4 yrs`, `3+ years`, `minimum 3 years`, `N years of experience`.

| Asked minimum | Points |
|---|---|
| ≤1 | 20 |
| ≤2 | 18 |
| ≤3 | 9 |
| ≤4 | 2 |
| ≥5 | reject |
| not stated | 12 |

LinkedIn seniority "Entry level"/"Associate" +3; "Director"/"Executive" → reject. Tune the thresholds to the candidate's experience.

**Stack overlap:** weighted skill regexes built from the candidate's skills (core skills 3–4, supporting 1–2). Points = min(30, weight × 1.4). If ≥2 mismatch stacks appear and weight < 10 → −12.

**Freshness:**

| Posted | Points |
|---|---|
| ≤3 days | 10 |
| ≤7 days | 8 |
| ≤14 days | 5 |
| ≤21 days | 2 |
| older | 0 |
| unknown | 5 |

Older than `max_age_days` (portals) or `max_age_days_careers_page` (careers pages) → hidden as stale.

**Legitimacy:**

| Signal | Effect |
|---|---|
| Red flags: asks the candidate to pay; WhatsApp/Telegram contact; personal-email address in the description; "earn up to…/no interview/direct joining" | −40 and hidden |
| Agency: "our client…" wording, an agency-like company name (no leading `\b`: "EliteRecruitments"), or Naukri `consultant` | −5 and flag |
| Multi-city spam title ("… in Chennai, Delhi, Kolkata…") | −20 |
| On the company's own careers page | +3 |

**Company tier:** T1 +6, T2 +2, T3 −8.

**Response-chance boosts** (also shown as green tags): LinkedIn `under_10` +5 ("Under 10 applicants"); `in_network` +4 ("In your network": ask for a referral); Naukri `apply_count` < 50 +3 ("N applicants").

**Multi-city agency spam** (one opening reposted as "X in Chennai, Delhi, Kolkata…" under many titles): reject (hide), don't just penalise.

**Deadline:** `extract_deadline(description)` → `apply_by` (§13.3). Deadline already passed → hidden "Application deadline passed".

**Other:**
- **Cover letter:** `meta.cover_letter` from Greenhouse questions or form detection, or description wording like "cover letter … required/must/please attach". Flag "Cover letter required" / "Cover letter optional".
- **No description yet** (under 200 characters): cap the score at 55. Title-only scores are unreliable and otherwise crowd out properly checked jobs.
- **Current employer** → reject.

Store `rule_breakdown` as `[[label, points], …]`, and show every reject reason under **Filtered out**.

---

## 7. LLM scoring and budget

**Headless CLI call** (cheap, isolated):
```
claude -p --model <model> --output-format json --max-turns 1 --tools "" --strict-mcp-config \
       --setting-sources "" --no-session-persistence --system-prompt "<short system prompt>"
```
- Pass the prompt on stdin. Run with `cwd=data/llm_sandbox` (empty).
- Lesson: without `--system-prompt`, `--strict-mcp-config` and `--setting-sources ""`, every call loaded about 44K tokens of default context. With them, about 1K.
- Find the binary from: config → `$CLAUDE_BIN` → `PATH` → VS Code extension `~/.vscode/extensions/anthropic.claude-code-*/resources/native-binary/claude` (newest version) → `~/.claude/local/claude`.
- Parse the JSON: use `result` for the text, `total_cost_usd` as the usage measure, and `modelUsage` for tokens. Insert into `llm_usage`.
- **Budget:** before every call, if today's sum ≥ `daily_budget_usd_equiv`, raise `BudgetExceeded`, send a macOS notification once a day (`osascript -e 'display notification …'`), and let the dashboard show a banner. Tell the user to calibrate the cap against their plan's usage meter.

**Scoring batch** (8 jobs per call, ≤ `max_jobs_per_day`, only jobs with rule score ≥ `min_rule_score` and a description):
- **System prompt:** strict and realistic about experience and stability; **write every reason in second person ("you"), never he/she**; JSON only.
- **Input:** `summary_for_llm`, experience, CTC, targets, preferences; jobs as `{id, title, company, location, posted, salary, description[:3000]}`.
- **Output per job:** `{id, fit 0–100, verdict apply|maybe|skip, why[≤2], gaps[≤2], exp_required, company_tier 1|2|3|null, company_note ≤12 words, est_base_lpa "a-b"|null, legit_concerns[]}`.
- **Final score** = 0.35 × rule + 0.65 × fit.
- Write the LLM's company tier, note and salary band to `companies`, but never overwrite curated or manual tiers. Re-run rule scoring afterwards to pick up tiers.

Measured cost: about $0.006 per 8-job batch on the small model.

---

## 8. Browser worker (Phase 2)

- One `BrowserWorker` thread owns Playwright (sync API objects are thread-bound) and a **persistent context**:
  ```python
  pw.chromium.launch_persistent_context(
      "browser_profiles/main", channel="chrome", headless=False, no_viewport=True,
      args=["--disable-blink-features=AutomationControlled", "--start-maximized"],
      ignore_default_args=["--enable-automation"])
  ```
- **Task queue:** `submit(label, fn, *args) -> task_id`. Tasks record status (queued/running/done/failed/blocked) and a message the dashboard polls.
- **Watches:** after Fill & Review or a portal apply, register `(job_id, page, check_fn)`. Between tasks, check open pages for confirmation text and mark the job **applied** automatically. Drop the watch when the page closes or after 3 h.
- `close_if_idle()` after background fetches (unless an application tab is open).
- `count_view(site)` increments `kv views:<site>:<date>` and raises `CapReached` past the cap.
- **Pauses must use `page.wait_for_timeout`, never `time.sleep`.** Lesson: Playwright only delivers network events while it's running, so `time.sleep` silently dropped every captured response. Use `page.expect_response(predicate)` around navigations whose data you need.
- **Only one process can use the profile.** If the dashboard holds it, a terminal `run` logs "skipped logged-in sites" instead of crashing.

**Login helper:**
- Open the profile with a tab per portal login page. Tell the user to use email + password/OTP if Google SSO says "browser not secure".
- Poll cookies every 3 s. **Stop when `ctx.pages` is empty** (lesson: on macOS, closing the window doesn't quit Chrome), then `ctx.close()` so cookies are flushed.
- Report login cookies: LinkedIn `li_at`; Naukri `nauk_at`/`nauk_rt`; Instahyre `sessionid`.
- **Never kill the profile's Chrome abruptly.** If needed, send SIGTERM to the main Chrome process for that `--user-data-dir` (graceful). Never AppleScript-quit "Google Chrome": that would quit the user's own browser.

---

## 9. Fill & Review (never submits)

**Apply URL per source:**

| Source | Apply URL |
|---|---|
| Greenhouse | `https://boards.greenhouse.io/embed/job_app?for={slug}&token={id}` (the standalone form; company-site redirects hide the form in iframes) |
| Lever | `applyUrl` or `hostedUrl + /apply` |
| Ashby | `applyUrl` or `jobUrl + /application` |
| Workable / Recruitee | `application_url` / `careers_apply_url` |
| Keka / Zoho | job page (`…/careers/jobdetails/{id}`, `…/jobs/Careers/{id}`); its Apply button reveals the form |
| Others | `apply_url` or `url` |
| Naukri external job with no known URL | Open the Naukri page, click "Apply on company site" (opens a page; submits nothing), take the popup, store its URL |
| Portal job without an off-site URL | Refuse with a message |

**Steps:**
1. Navigate and wait about 3.5 s. **Only** on known platforms (greenhouse.io, lever.co, ashbyhq.com, smartrecruiters.com, keka.com, zohorecruit.*, workable.com, recruitee.com), if no email/file input is visible, click a button exactly matching "Apply" / "Apply now" / "Apply for this job" to reveal the form. Never click such buttons on unknown hosts.
2. **Collect fields** with in-page JS:
   - All `input, textarea, select`, skipping hidden/submit/button/search types and invisible elements (except file inputs).
   - **Skip `aria-hidden="true"` / `tabIndex=-1` twins of custom dropdowns.**
   - One entry per radio group.
   - Tag each with `data-jh="jhN"`.
   - **Label resolution:** `el.labels` → aria-label → aria-labelledby → fieldset legend → nearest label-like element in 4 ancestor levels → placeholder/name.
   - Include `name + id` (lesson: Greenhouse file inputs are labelled only "Attach"; their ids are `resume` / `cover_letter`).
   - Record `required` (attribute or `*` in the label), `role` (combobox), options for selects and radios.
3. **Resume first:** upload `resume_pdf` to the file input whose label/name/id matches resume/cv (or the only file input). Wait about 7 s for the site's resume parsing, then **re-collect fields** (parsing rewrites the DOM and values).
4. **For each field:**
   - Cover-letter field (`cover[\s_-]*letter`) → record required/optional and leave it; orange if required.
   - Demographic **or foreign-country work-rights question** → leave it; orange if required.
   - Rules map label regexes to `form_answers`: first/last/full name, email, phone, **country (→ the candidate's country)**, LinkedIn/GitHub/website, current company/title, notice period, earliest start, current/expected CTC, years of experience, authorized (own country), sponsorship, relocate, how did you hear, school/degree/graduation year, city/location.
   - "Which location are you applying for?" with options → pick the option matching the preferred city.
   - If a country-code picker exists, the phone field gets the **local number** (otherwise you get "+246 +91…").
   - Unmapped required fields, textareas, selects and radios → **one LLM call** (form model) with profile + job description + `[{id, question, type, options}]` → `{id: answer | exact option text | null}`.
5. **Setting values:**
   - Text: `fill`. Select: `select_option(label=…)` with exact → contains → yes/no matching.
   - Radio: click the input whose label equals the option.
   - **Combobox:** click, type, wait, then choose the option with exact → startswith → word-boundary match. Never take the first option blindly (lesson: typing "India" picked "British Indian Ocean Territory +246"). Clear the field if there's no match.
   - Checkboxes (consents) are left to the user. **Never press Enter in a text input** (it can submit the form).
6. **Verify:** re-read the values of every field marked filled. If a field is empty (autocomplete widgets that rejected input), move it to "needs you".
7. Outline filled fields green (#22b26e) and needs-you fields orange (#f2911b). Inject a dismissable banner: "Job Hunter filled N fields. M need you. Cover letter: …. Review everything, then click Submit yourself."
8. Save the cover-letter status to `meta`, log a `filled` event, bring the tab to the front, and add a watch for the confirmation text (`thank you for applying|application submitted|received your application|successfully applied`).

**Testing:** write a harness that runs `fill_and_review` with a fake worker in a **headless throwaway profile** on real Greenhouse, Lever and Ashby jobs, and screenshot the result. Never submit. Inspect the screenshots for wrong values. That's how the false "authorized in US = Yes", wrong country code, missing resume and wiped location bugs were found.

---

## 10. Pipeline order (`run`)

1. Initialize the DB, sync `companies.yaml` (manual tiers win), and discover any new or changed companies.
2. Fetch careers pages (async, concurrency 6), then logged-out LinkedIn if enabled (rotating, backfill), then logged-in portals via the worker (`asyncio.to_thread(collect_blocking)`).
3. Upsert, mark vanished careers-page jobs closed, rule-score everything active, dedupe.
   - Dedupe is **recomputed from scratch** each run: first clear every `duplicate` mark, then regroup. Otherwise a stale mark hides a job forever.
   - It keeps, in order: jobs already acted on, careers-page copies, copies with a full description (over 400 characters), then the earliest seen.
   - Record `portals_last_ok` in `kv` after a successful portal fetch. This drives the 24-hour freshness window.
4. Careers-page matching, then re-score and dedupe again.
5. LLM scoring, then re-score.
6. Save run stats and the log, and send a macOS notification: "N new strong matches · M to review".

Also provide `rescore` (re-apply rules after config edits, without fetching).

---

## 11. Dashboard API (FastAPI)

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/summary` | counts by status + `today`, `by_source {careers, linkedin, naukri}` (for tab counts), LLM budget `{spent, budget, pct, hit}`, last run, running flag, `me {name, title}` |
| GET | `/api/jobs?view=today\|all\|hidden&q&min_score&loc&tier&status&source&posted&limit&offset` | list; `posted`: 0 = today, N = last N days. **`today` = visible + status new + first seen today (local date)**; `hidden` = filtered-out new jobs. `source` = `ats` (all careers pages) or a portal name. **Order: upcoming `apply_by` first (soonest first), then final score, then newest** |
| GET | `/api/jobs/{id:path}/detail` | full job + company tier/note/band + events |
| POST | `/api/jobs/{id}/status` `{status}` | set status, log event |
| POST | `/api/jobs/{id}/notes` `{notes}` | |
| POST | `/api/jobs/{id}/fill` | queue Fill & Review → `{task}` |
| POST | `/api/jobs/{id}/naukri_apply` | queue the Naukri apply (400 if not a Naukri job) |
| GET | `/api/browser/task/{tid}` · `/api/browser/tasks` | task status/messages |
| GET | `/api/pipeline` | jobs grouped by status (excluding new/skipped) |
| GET | `/api/companies` · POST `/api/companies/{key}/tier` | registry, manual tier |
| GET | `/api/runs` · `/api/runs/{id}/log` | run history, LLM usage by day |
| POST | `/api/run` `{ats, linkedin, llm, portals}` · GET `/api/run/status` | background run, live log |

The list query joins `companies` for tier, returns `apply_by`, and extracts `llm.verdict`, `llm.why[0]`, `llm.est_base_lpa`, `meta.careers_match.job_id` and `meta.careers_direct` with `json_extract`. Job IDs contain `:`, so use `{id:path}` routes and `encodeURIComponent` on the client.

---

## 12. Frontend (plain HTML/CSS/JS)

**Layout**
- **Sticky white topbar:** logo (green-gradient rounded square with initials) + "Job Hunter"; last-run text; Claude-usage pill; **Careers only** (mint) and **Run now** (blue gradient) buttons; avatar with initials, name and title.
- **Page heading:** 30px bold navy title + grey subtitle, changing per tab.
- **Five KPI tiles:** To review (filled green gradient, white text), Shortlisted (amber number), Applied (blue), Interviews (violet), Offers (green).
- **Pill tabs** (uppercase; active = blue gradient with shadow): Today · All jobs · Careers pages · LinkedIn · Naukri · Pipeline · Companies · Runs · Filtered out. Today and the three source tabs show a count pill. Source tabs are "All jobs" with a fixed `source` (the source filter is hidden there).
- **Filter card:** search (with icon), location class, company tier, source, posted (any/today/3/7/14 days), status (All jobs and source tabs), minimum score.
- **Job rows** (white cards, soft shadow, lift on hover):
  - Score badge, graded: ≥75 green gradient; 65–74 light green; 50–64 amber; 35–49 grey; less faint.
  - **Company name first** (bold navy), then the role, then "location · posted N ago".
  - Tags:
    - **Deadline badge first:** red gradient "⏰ Apply by 15 Dec · in 5 days"; grey "Deadline passed".
    - Tier, location, source ("✓ Careers page" / LinkedIn / Naukri), "✓ Also on careers page", "Company-site apply", "₹ ~a–b LPA" (green text).
    - Flags: red; cover-letter required amber, optional grey; **response-chance tags green** ("Under 10 applicants", "In your network", "N applicants").
  - Claude's verdict as a coloured word (Apply green / Maybe amber / Skip red) + first reason.
  - Quick actions: ★ Shortlist (light blue), Skip (grey).
- **Detail drawer** (right, ≤760px, scrim with blur):
  - Header card with a score-coloured left bar, company (22px bold), role (blue), chips.
  - Action buttons by source:
    - Careers page → **Fill & Review** (primary) + Open posting.
    - Naukri → **Apply on Naukri**; Naukri external → Fill & Review.
    - LinkedIn → careers match → **Apply on careers page** (opens the matched job); company-site link → **Fill & Review on company site**; otherwise **Find on careers page** + **Open on LinkedIn**.
    - Plus Shortlist (mint), **Mark applied** (green gradient), Skip (grey), status select.
  - A per-source hint box, then cards for: Claude's assessment (key–value grid: grey labels, navy values), Score breakdown (green +, red −), Notes, Job description, History.
- **Toast** bottom-right while browser tasks run (blue = busy, green = ok, red = failed). Poll the task every 1.5 s.
- **Pipeline:** kanban columns with a coloured count pill and cards (company, role, "moved N ago").
- **Companies:** table with an editable tier select. **Runs:** live log (light panel), LLM usage by day, run history with log viewer.
- **Responsive:** 2 KPI columns, stacked rows, 16px gutters under 760px. Always a white background (no dark mode unless asked).

**Design tokens**
```css
--navy:#1a1f3d; --text:#2a3150; --label:#8b93a7; --panel-2:#f6f8fc; --line:#edf0f6;
--grad-green:linear-gradient(100deg,#2b9a68 0%,#4cb886 55%,#7fd9a9 100%);
--grad-blue:linear-gradient(135deg,#5d78f5 0%,#3b55e6 100%);
--green:#22b26e; --green-soft:#e8f8f0; --mint:#9be3be; --blue:#3d5af1; --blue-soft:#edf1fe; --blue-light:#6d88f3;
--amber:#e0a800; --amber-soft:#fdf6dd; --orange:#f2911b; --red:#e5484d; --red-soft:#fdecec;
--violet:#7b5cf0; --teal:#12a3a8; --grey:#8b93a7; --grey-soft:#f1f3f8; --linkedin:#0a66c2;
--radius:12px; --shadow:0 2px 10px rgba(30,42,90,.05),0 8px 28px rgba(30,42,90,.05);
--shadow-green:0 8px 20px rgba(43,154,104,.30); --shadow-blue:0 8px 18px rgba(59,85,230,.32);
font-family: "Poppins", -apple-system, sans-serif;
```
Buttons: 8px radius, no border, weight 500. Chips: 6px radius, soft tint + tone text.

---

## 13. Coverage and quality upgrades (Phase 2.5)

### 13.1 Duplicate detection
Near-duplicates, not exact repeats, were the real problem: agency reposts under many titles, one company under two names, and reposts with new requisition IDs.

`dedupe_title(title)`:
1. Lowercase; remove requisition IDs (`IRC309279`, `R12345`, 5+ digit numbers).
2. Apply synonyms: gen ai/generative ai → genai, full stack → fullstack, back end → backend, software development engineer/swe → software engineer, developer/programmer → engineer, sr./jr. → senior/junior (match `\bsr\b\.?`; `\bsr\.?\b` fails before the dot), node.js → node.
3. Strip punctuation and noise words (f2f, interview, walk-in, immediate joiner, urgent, hiring, opening, remote/hybrid/onsite, india, all city names).
4. Drop small words, then **sort the unique tokens** (order-insensitive: "AI / ML Engineer" = "ML/AI Engineer").
5. **Keep seniority words:** "Senior" vs "Associate" and "I" vs "II" are different jobs and must not merge.

Expected leftover: the same job reworded very differently on two portals (for example "Senior Engineer, Application Development (Java Full stack)" vs "Eng/Sr, Engineer, Application Development (JAVA | Telecom)"). Showing it twice is better than merging different jobs.

### 13.2 Only new jobs per run (incremental crawl)
- **Today** tab = jobs whose `first_seen` is today. Older unactioned jobs live in All jobs and the source tabs. *Lesson:* showing every `new` job in Today made old jobs look re-fetched.
- **Freshness window:** if the last successful portal fetch was under 30 h ago, use Naukri `jobAge=1` and LinkedIn `f_TPR=r86400`; otherwise 7 days.
- **Newest-first paging with early stop:** for each search, load page 1, 2, … and stop when a page contains **no job ID that isn't already stored or seen earlier in this run**, or the page is short (< 20), or `max_pages` is hit. The first run of the day can hit the page limit; later runs usually read one page per search.
- **Coverage is still preference-bound:** searches use only the target-role keywords, preferred locations, the experience filter and recency. Off-target listings in a results page are dropped by `quick_pass` **without** opening their job pages.
- Measured first upgraded run: Naukri 219 unique / 118 relevant, LinkedIn 377 unique / 222 relevant, 418 new jobs, using 60/150 Naukri and 57/90 LinkedIn page views. No blocks.

### 13.3 Application deadline
- Find a keyword (`last date to apply`, `apply by/before`, `application deadline`, `applications close`, `closing date`, `deadline`, `walk-in date`), then look within the next 45 characters for a date:
  - `15th December 2026`, `Dec 15, 2026`, `2026-12-15`, `15/12/2026` (Indian DD/MM).
  - No year → the current year, or next year if that date is more than 60 days in the past.
  - Ignore results more than 400 days away.
- *Lesson:* Naukri's `applyByTime` field is the **posting time** ("2:46 PM"), not a deadline. Few Indian postings state deadlines, so expect only a handful.

### 13.4 Measured results after 13.1–13.3
- Careers pages returned relevant jobs from 35 companies (up from about 18).
- 14 jobs tagged Under 10 applicants, 35 tagged In your network, 6 jobs where LinkedIn's Apply leads to the company site.
- 81 duplicates hidden.

---

## 14. Phase 3 (planned, not built): trusted batch applying

Proposed to the user; build only after they confirm the four decisions at the end.

1. **Daily apply queue, not hundreds of applications.**
   - Auto-shortlist: Claude-scored ≥ 70, verdict "apply", experience fits, not an agency, posted in the last 3 days, Tier 1–2 companies first.
   - The user unticks anything they don't want and clicks **Approve** (about 2 minutes). Only approved jobs are applied to.
2. **Answer bank** (the trust layer). Store every portal question with the answer used.
   - Profile answers: notice period, CTC, location, relocation.
   - A **skill → years table** the user fills in once, used for "years of experience with X" (never guessed).
   - New questions: Claude drafts from the profile with a confidence level. Low confidence or sensitive (demographics, other countries' work rights) → **pause**, show the question in the dashboard, the user answers once, and it's reused forever.
   - Keep an audit log per application of exactly what was answered.
3. **Naukri engine.** Click Apply, then work through the chatbot questionnaire step by step (text, chips/radios, checkboxes, dropdowns) from the answer bank. Confirm the "Applied" message before marking the job done. Unknown question → pause and resume after the user answers. "Apply on company site" → careers queue. About 25–30 a day.
4. **LinkedIn Easy Apply engine.** Multi-step modal: contact details, resume selection, screening questions from the bank, review.
   - **Stage A (assisted):** fill every step and stop at the final Submit; the user clicks Submit.
   - **Stage B (auto):** only when every answer came from the bank with high confidence; about 10–15 a day.
   - Stop for the day at any warning or captcha.
   - This reverses the earlier "find only" choice, so restate the account-restriction risk before building.
5. **Careers review sprint.** Pre-fill about 10 applications in 10 tabs. The user checks the orange fields, solves any captcha and submits each one.
6. **Safety:** dry-run mode first (fill everything, submit nothing); daily caps per site; never mark Applied without a confirmed success message.
   - The first real tests must be jobs the user picked: clicking Naukri Apply can submit immediately when there are no questions.

**Decisions needed from the user:** the skill → years table; LinkedIn assisted vs auto; approve the queue daily vs auto-approve above a score; which jobs to use for the first real tests.

---

## 15. Testing checklist

- [ ] Unit-test `title_points`, `classify_location` (include "Indianapolis", "Remote - Brazil", "2 Locations"), `extract_experience`, the stack-mismatch regex (".NET Fullstack", "JavaScript" not mismatched), agency names, and title `similarity` (positive and negative pairs).
- [ ] Unit-test `dedupe_title`:
  - Same key: "…IRC309279" vs "…IRC309277"; "Full Stack Engineer - F2F Interview - Gurugram" vs "Full Stack Engineer"; "Sr. Software Engineer" vs "Senior Software Engineer".
  - Different keys: "Senior" vs "Associate"; "AI Engineer I" vs "II".
- [ ] Unit-test `extract_deadline` with each date format, and confirm "3 years deadline-driven work" returns nothing.
- [ ] After each discovery run, check Keka/Zoho page titles for look-alike companies.
- [ ] Run the portal crawl twice in a day: the second run should read about one page per search.
- [ ] Discovery: print every match, then check board names and locations for false positives.
- [ ] A careers-only run finishes in under a minute; inspect hide reasons and the top 20.
- [ ] LLM: check usage per call (about 1K overhead tokens) and that the budget stop works.
- [ ] Every API endpoint is smoke-tested with curl; `node --check app.js`.
- [ ] Fill & Review: headless screenshots on at least Greenhouse, Lever and Ashby; no wrong answers; resume attached; cover letter detected.
- [ ] Logged-in fetch: within caps; responses captured; zero 429s or blocks.
- [ ] Ask the user to do the first real portal apply and the first Fill & Review, and report back.

---

## 16. Communicating with the user

- Report outcomes plainly, with numbers: jobs found, filtered, scored; usage spent; what failed and why.
- Before anything account-affecting (logins, first apply, schedules, launchd installs), explain what will happen and wait for a yes.
- When the user is using the tool's browser, don't run probes or restart the server (it closes their tab). Ask first.
- Remind the user to check their LLM usage meter. You can't see their subscription percentage; the in-app budget is a proxy.
- Be honest about outcomes: no system guarantees an offer. Volume plus referrals plus interview prep is what moves the needle (Phase 3).
