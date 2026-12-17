# AI Job Hunter: working log and handover

This is a step-by-step record of the sessions between Bhupesh and Claude Code (9–18 Dec 2026). It covers:
- what the project does
- how Claude applies to jobs by driving Chrome
- what was done each day
- the rules we agreed
- where things stand now

The list of jobs still to apply to is in [JOBS_LEFT_TO_APPLY.txt](JOBS_LEFT_TO_APPLY.txt).

> **Kept out of this public repo:**
> - **Never committed:** the browser login profile (`browser_profiles/`), the database and logs (`data/`) and `.venv/`.
> - **Replaced with a template:** personal details (phone, email, salary figures) are in `config/profile.yaml`, which stays git-ignored. [config/profile.example.yaml](config/profile.example.yaml) is the template to copy.

---

## 1. What the project is

A personal job-search system for **Full Stack / AI Engineer / Software Developer** roles:
- **Location:** Delhi NCR first, remote/hybrid India next, then Bengaluru, Mumbai, Pune and Hyderabad at a higher pay bar (Pune and Hyderabad added 17 Dec).
- **Experience:** about 1.4 years full-time plus internships.
- **Preference:** stable, established companies.

### 1.1 Pipeline (`.venv/bin/python -m jobhunter run`)

1. **Fetch**
   - **Company careers pages:** Greenhouse, Lever, Ashby, SmartRecruiters, Workday, Keka and Zoho feeds, for about 60 companies in [config/companies.yaml](config/companies.yaml).
   - **LinkedIn:** logged-in job search.
   - **Naukri:** logged-in search.
2. **Filter**
   - **Kept:** target titles, India only.
   - **Hidden:** 5+ years asked, senior/lead titles, scam signals, stale posts, and the current employer.
   - **Never hidden for salary:** salary only affects ranking. Everything removed is listed with the reason.
3. **Score:** a rule score (0–100) for role, location, experience, stack and freshness, plus a Claude fit score through the Claude Code login. A daily budget cap applies.
4. **De-duplicate** across sources, preferring the company's own careers-page copy.
5. **Store** in SQLite (`data/jobhunter.db`, table `jobs`). A dashboard at **http://127.0.0.1:8765** (`python -m jobhunter serve`) shows, filters and tracks every job (status: new, shortlisted, applied, skipped, recruiter_call).

The design is in [BUILD_GUIDE.md](BUILD_GUIDE.md) and day-to-day use is in [README.md](README.md).

### 1.2 Code layout

| Path | Purpose |
|---|---|
| `jobhunter/pipeline.py` | The `run` command: fetch, then filter, then score, then de-duplicate |
| `jobhunter/fetchers/` | Careers-page (applicant-tracking system) fetchers |
| `jobhunter/portals.py` | LinkedIn and Naukri fetchers (logged-in, paced like a human) |
| `jobhunter/scoring.py` | Rule score (title matching, location, experience, stack) |
| `jobhunter/llm.py` | Claude fit scoring under a daily budget |
| `jobhunter/browser.py` | One real Chrome, with a persistent profile, run on a worker thread |
| `jobhunter/agent.py` | Step-by-step browser control that Claude uses from the chat (see §2) |
| `jobhunter/formfill.py` | Form-field discovery and filling (password values masked) |
| `web/app.py`, `web/static/` | FastAPI dashboard plus the `/api/agent/*` endpoints |
| `operator_tools/` | Small command-line helpers Claude used to drive the browser (see §2.3) |

---

## 2. How Claude applies: driving Chrome ("the Chrome tool")

Claude does not use a browser extension. The dashboard server owns **one real Chrome window**, started by Playwright with a persistent profile (`browser_profiles/main`), so the user's LinkedIn, Naukri and careers-site logins stay signed in. The user watches that window. Claude sends commands to it over HTTP.

### 2.1 Agent API (`/api/agent/*`, in `jobhunter/agent.py` and `web/app.py`)

| Endpoint | What it does |
|---|---|
| `open`, `close`, `switch` | Open a URL in a new tab, close the current tab, or jump to the newest tab (for example after "Apply on company site") |
| `state` | Snapshot: URL, visible text, form fields (ids `jhN`) and clickable elements (ids `jhbN`); `?shot=true` saves a screenshot |
| `click`, `fill`, `upload` | Act on a snapshot id; `upload` attaches the resume PDF |
| `aria?max_chars=N` | Accessibility tree, which also works inside shadow DOM (Workday, Eightfold) |
| `click_role`, `fill_label`, `type_role` | Act by role or label; `type_role` sends real keystrokes, and role `keyboard` types into whatever has focus (search boxes, dropdowns, date fields) |
| `upload_any` | Attach the resume to the first file input |
| `links` | Every link on the page that matches a pattern, with its card text (used to read search-result pages) |

### 2.2 The loop for every job

1. **Read the job first.**
   - Check the full job description for **required years** (`yrs.py` / `triage.py`) and the **stack**.
   - Skip 4+ year asks, wrong stacks (Java/Spring, .NET, Go, C++/Qt, Android, SAP and so on) and closed postings.
   - (Learned the hard way: an IBM "Professional" role asked for 11–13 years in a line further down the page.)
2. Open it and click **Easy Apply**, **Apply** or **Apply on company site**.
3. Read the snapshot and fill fields from the profile:
   - Resume: `BhupeshDabas_AI_SDE_Resume.pdf`.
   - Work history (DIRO and two internships) and education (B.Tech IT, DTU, 2021–25).
   - Notice period, salary answers and skills, with years per skill taken from `skill_years`.
4. **Stop and hand over** at anything that is the user's to do (§4), then continue when told "continue" or "done".
5. Submit when the form is complete and truthful, confirm the "submitted" message, and mark the job **applied** in the database.

### 2.3 Helpers in `operator_tools/`

These were rebuilt from the session transcript after the original temp folder was cleared. Some are older copies, so treat them as reference.

| Area | Scripts |
|---|---|
| General | `apply/ag.py` (command-line wrapper over the agent API), `apply/yrs.py` and `apply/triage.py` (required years + stack for a batch of jobs) |
| LinkedIn | `apply/ea.py` (Easy Apply driver), `apply/li_try.py` (Easy Apply, redirect or closed?), `apply/std.py` (standard India screening fields), `liid.py` (LinkedIn card → job id) |
| Naukri | `apply/nkgo.py` (Naukri "Apply on company site" opener), `napply.py`, `nk.py`/`nk_ans.py` (Naukri chatbot answers), `scan.py`, `jd.py` |
| Workday | `apply/cal.py`/`cal2.py` (calendar date pickers), `apply/wexp.py` (adds a Workday experience entry) |
| Oracle HCM | `apply/gsel.py`, `apply/osel.py`, `apply/oexp.py` |
| Other ATS | `apply/zsel.py` (Zoho), `apply/rsel.py` (Rippling), `apply/ksel.py` (Kula search fields) |
| Database | `sync_ops.py` (records hand-made applies in the database) |

### 2.4 What each ATS needed (gotchas)

- **LinkedIn Easy Apply**
  - Radio buttons are named after the question: Yes = first, No = second.
  - Number-only fields reject text and decimals.
  - Escape closes the modal and saves a draft.
  - A stale draft can fail ("We couldn't submit"): discard it and reapply.
  - Education entries need a degree (DTU = Bachelors / Information Technology, school = High School).
- **LinkedIn new search UI:** put the location inside the keywords ("AI engineer in Delhi NCR"). Useful filters: `f_TPR` (date), `f_AL=true` (Easy Apply) and `sortBy=DD`.
- **Naukri**
  - The chatbot takes typed answers (Enter) and Yes/No chips.
  - "Applied to …" means done.
  - Job ids encode the posting date (ddmmyy…).
  - The `experience=` URL filter makes Naukri ignore the keyword, so read the cards instead.
  - "Recommended" is skewed by past applies.
- **Workday**
  - Date fields need the Calendar picker.
  - "Use My Last Application" reuses answers.
  - The school list may only have the old name (DTU = "Delhi College of Engineering (DCE)").
- **Oracle HCM:** dropdown options come as gridcells, and the last step is an email OTP (user).
- **Zoho Recruit:** dropdowns sit behind a freeze layer. Typing into the search box then ArrowDown + Enter works. The CAPTCHA is the user's.
- **Keka:** resume parsing fills most fields but mixes up companies, so always check the work history. The CAPTCHA and consent are the user's.
- **Darwinbox / SuccessFactors / Eightfold / Monsoon:** account or Google sign-in is the user's. Darwinbox's Cloudflare check is never bypassed.
- **Greenhouse (new job-boards UI):**
  - Dropdowns are comboboxes: type, then click the option by its full text. Check the result, because a near match can be picked ("India" matched "British Indian Ocean Territory"; "No" matched the "Yes, I will require…" visa option).
  - Uploading a file removes that file input, so the `jh` field numbers shift. Re-read the fields before filling more.
  - Pages that embed the form (Stripe, 2i) can be opened directly at `job-boards.greenhouse.io/embed/job_app?for=<board>&token=<id>`. The cover letter can be typed under "Enter manually".
- **Rippling:** custom "Select" dropdowns all share the name "Select" and change name once chosen, so pick them from the last to the first. Resume parsing fills contact fields but uses the email on the resume, so set the login email again.
- **Workday date fields:** clicking the month box can be blocked. Tab into it from the field before and type `MMYYYY`.
- **SmartRecruiters:** a profile-photo file input comes before the resume input. `upload_any` now skips image-only inputs (takes effect after a server restart).
- **Resume upload from Google Drive:** if the JobHunter folder isn't "Available offline", reading the resume times out and sites get a broken file (Greenhouse hangs, Rippling "upload failed"). Uploads now stop with a clear error instead.

---

## 3. Timeline: what we did, step by step

### 9–10 Dec: build
- Discussed requirements, then built the pipeline, scoring, Claude scoring with a budget cap, the dashboard and the browser worker. Phase 2 added form filling that never auto-submits.
- Added duplicate detection, incremental crawling and deadline tracking (see BUILD_GUIDE §13).

### 11 Dec: redirect and login-blocked jobs
- Worked through careers-site applications with the user logging in:
  - Citi, Corning, Ericsson (Tooling & MCP, RAG Retrieval), Fujitsu, Stryker, GeeksforGeeks, Google, myKaarma, Neolytix, WSP, Expedia ×2, Milliman ×2.
- Added `type_role` (real keystrokes) after Workday date fields ignored normal filling.
- After Chrome autofill leaked a saved password into a page snapshot, **password values are now masked** in all snapshots, and the user was told to change that password.
- The user supplied their CGPA (7.0/10), which was added to the profile.

### 12 Dec: daily run → LinkedIn Easy Apply → Naukri gap check
- Applied to the LinkedIn Easy Apply batch: Intelacia, Altraize, Intelliveer, StatusNeo, LUXASIA, Legal Experts AI, YourfriendlyHR, Bizfoc, IRIS, DwellFi, a21.ai, Grapes, NeuriX, and others.
- **Naukri was missing jobs.** Compared a hand search with the system's fetch and fixed:
  - **Paging:** the crawl stopped after page 1. Daily runs now read every page (`portals.py`).
  - **Abbreviated titles:** "Engr", "Dev" and "SW" were rejected. Now expanded via `TITLE_ABBREV` (`scoring.py`).
  - **Cap:** the Naukri cap went from 200 to 300 (`config/settings.yaml`).
- Applied to the Naukri jobs found (Finthrive, Forward Eye and others).

### 13 Dec: "operator mode" and the redirect round
- **The user's direction:** browse their live Naukri and LinkedIn "on your intelligence, not using this software". Claude searches like a person, reads each job, decides and applies on the spot, with the user present for logins and CAPTCHAs. Speed matters because the user wants to switch soon. Past unwanted applies have skewed Naukri's recommendations, so off-stack jobs are skipped.
- **Agent API additions:** `links` and `aria?max_chars`.
- **24 applications that day:**
  - **Naukri:** Info Edge (SSE Agentic AI), Capgemini ×2 (Agentic AI Developer, Vertex AI Engineer), Elastiq, Sveltetech, Computacenter, Infosys (Gen AI), Shorthills, NISG, Hero FinCorp, Tagbin, MongoDB, Transact Bridge, Hurix.
  - **LinkedIn:** Deloitte ×2, Meddflow ×2, KPMG Gen AI, GobbleCube, Open Theory Labs, Millennium, Spark Eighteen.
  - **American Express:** AI Engineer II (Oracle HCM, the user did the email OTP).
- **Redirect round:**
  - **Skipped:** Capgemini Fullstack (the user's SuccessFactors login didn't work, so both Capgemini roles were skipped) and Cisco Gurugram (closed).
  - **Applied:** Cisco Bengaluru (Workday, user finished), Techcarrot (Zoho, user did the CAPTCHA), Daftar Route, Big Oh Tech (Keka), Whizhack.

### 14 Dec: triage, the night run, Easy Apply
- **Applied:** Evalueserve Gen AI Analyst (Darwinbox), Wadhwani AI Associate Full Stack (Kula, user finished), BCG X Delivery AI Software Engineer (Eightfold, user finished).
- **Skipped after reading the full job description:**
  - **Experience:** dunnhumby ×2 (5–8+ years), Evalueserve Fullstack Consultant (4–7), Chemours (4+), Chegg (4+), Srijan (4+), IBM (11–13), Accenture Full Stack (5+), Optum, Sprinklr, Emerson.
  - **Stack:** Bloomreach (Java), SOTI (Android).
  - **Your call:** Flexiple/Monsoon and NIIT, at the user's request.
- **Batch triage:** opened all 88 remaining redirect jobs and read the years, stack and open/closed status.
  - **48 skipped:** too senior, wrong stack, or closed.
  - **The rest:** sorted into shortlists A/B (see the jobs file).
- **Night pipeline run (about 10 pm on 13 Dec):**
  - **Found:** 160 new jobs, about 30 worth a look.
  - **Easy Apply triage:** Grapes and Codeyoung were already applied; Arise and TalentRabbit closed; Graviton and ETT need 5+ years.
- **Easy Apply sent:** Clearwater Analytics SDE II (the user answered the relationship/GDPR questions), Teamified, Ditansource, VUI Live, FUZIXEL.
- **In progress when this log was written:** Lights Out Junior SDE (Easy Apply, on the work-authorization page).
- **Email rule agreed:** when a site is signed in with a Google account, use that same address in the form's email field (not the one printed on the resume).

### 16 Dec: stable companies, freshness, referrals
- **Goal:** move from a startup to a stable company. Applying to everything is out; each company is checked first.
- **Company check** ([operator_tools/company_check.py](operator_tools/company_check.py)):
  - **Size:** 60+ real employees. LinkedIn members are cross-checked against the official size band and the engineering headcount, because members can include ex-employees.
  - **Ratings:** AmbitionBox, with Glassdoor as backup, needs 3.0+ on about 50 reviews.
  - **Storage:** results are cached in the `companies` table and shown as a chip on dashboard cards.
- **Order** ([operator_tools/fresh_queue.py](operator_tools/fresh_queue.py)):
  - **First:** jobs with under 100 applicants. Jobs past 100 still get applied to, after those.
  - **Then:** jobs posted in the last 24 h before 1–3 days old, then company check, tier and fit.
  - **`--probe N`** reads live applicant counts.
- **Runs:** the user runs the pipeline manually 3 times a day (about 9:30, 14:00 and 19:00) and the apply session follows each run.
- **Referrals** ([operator_tools/referrals.py](operator_tools/referrals.py)):
  - **Who:** LinkedIn people search for 1st-degree connections, then DTU alumni, then 2nd-degree engineers at the company.
  - **Output:** ranked leads with drafted messages, saved to the `referrals` table and `data/referrals.md`. The user sends every message.
- **Filtered out tab:** cleared on every dashboard Run. `POST /api/filtered/clear?keep=N` clears it by hand.
- **Expected CTC:** set per location (Delhi NCR vs outside) in the git-ignored `config/profile.yaml`; jobs posted below the minimum CTC are skipped.

### 17 Dec: clearing the queue, cover letters, 24 h fetching, two machines
- **Applied (9):** Akamai, PFI Innovation Centre, Oracle, HPE, Intellinet, Paxcom, Medknow (Wolters Kluwer), 5C Network and Needl AI (by email). The rest were skipped for 4+ years, closed postings, low ratings or agencies.
- **Cover letters:** `cover_letters/make_cover_letter.py` writes a one-page PDF + text from the job description and profile. The header matches the resume, only profile facts are used, and missing skills are never mentioned. Approved by the user.
- **Browser agent:**
  - `upload` takes an optional `path`, so a cover letter can be attached, and targets only file inputs. A hidden Oracle field with a stale tag had caught the upload.
  - New `frames` endpoint, so iframe-embedded forms (TalentRecruit) can be opened directly.
- **Fetching:** `portals.max_posted_age_days: 1`. Naukri and LinkedIn keep only jobs posted today or yesterday, including LinkedIn special passes and recommendation lists, which had brought in jobs weeks or months old.
- **Two machines:** the project also runs on a work laptop, never at the same time as this one.
  - Data can live in a cloud-synced folder named by `JOBHUNTER_DATA`, with the database in `journal_mode=DELETE`.
  - `serve` refuses to start while the other machine holds `in_use.json`.
  - All operator tools now use that path. This also fixes old macOS paths left from the move to Windows.
- **Repo hygiene:** `.gitignore` now excludes PDFs and Word files, databases, env files, keys, credentials and cookies. Salary figures are kept out of committed docs.

### 18 Dec: target cities, Easy Apply and Naukri, then the redirect round
- **Target cities:** Bengaluru, Mumbai, Pune and Hyderabad added to scoring, searches and the redirect queue; 114 more companies in `companies.yaml` (see README, "Target cities").
- **Applied from the redirect / careers-page queue (15):** Apple (Fullstack Engineer, ETS), Aristocrat, Bain, Sopra Steria, Gartner, Deutsche Telekom Digital Labs (Fullstack Engineer – AI, through HuntingCube), Accenture (AGBG Full Stack), Fractal, IBM, Stripe (New Grad), Capco (AI/ML Engineer), Commure, myKaarma, NextWave Consulting, Agivant.
- **Skipped:** mostly for asking 3+ to 9 years (Microsoft, Amazon, Google, Atlassian, Vanguard, Motorola, Snowflake, Paxcom, Clarisights, Ericsson), plus closed postings, off-stack roles (HPE QA, Capgemini SAP BTP, Ericsson LLM training, NICE strategist) and the user's own calls (Capco TPRM, Birdeye).
- **Needs attention (status `shortlisted`, note starts "NEEDS ATTENTION"):** Deutsche Telekom AI Engineer – II (TurboHire, page 1 filled), Deutsche Telekom AI Engineer II – Python/LLM (hirist login), JPMorgan SE II (Oracle site outage), Hevo Associate SDE (Lever unreachable from the agent browser; user applying from their own browser).
- **Deutsche Telekom exception:** the user chose to apply to these Deutsche Telekom roles even though they ask 4–6 years.
- **Apply links:** the LinkedIn company-site link of every remaining redirect job is now saved (`careers_direct`), so the queue can be split into no-login and login-needed sites.
- **Cover letters:** added wherever a form has a text box for one (text only, from the cover-letter tool, `--no-pdf`). File-only cover-letter fields are left empty.

---

## 4. Rules we agreed (still in force)

1. **The user's steps:**
   - Passwords, logins, OTPs, CAPTCHAs, account creation, Google sign-in.
   - Consent and terms checkboxes, GDPR prompts.
   - Demographic questions beyond a mandatory gender field.
   - "Are you related to an employee" declarations.
   - Truthfulness attestations, background-check consent, "no AI" acknowledgements and walk-in commitments.
   - Proctored tests, essays and cover letters.
2. **Never store or ask for passwords.** Password values are masked in snapshots.
3. **Answer truthfully:**
   - Experience: about 1 year 4 months full-time; "2 years" only where whole years counting internships are asked. Skill years follow `skill_years`.
   - Notice: 1 month, early release possible.
   - Can't start immediately.
4. **One resume only:** `BhupeshDabas_AI_SDE_Resume.pdf`.
5. **Don't touch a form the user is filling** (stop if text appears that Claude didn't type).
6. **No bypassing bot checks** (Darwinbox Cloudflare). Cutshort is not automated. Keep human pacing on LinkedIn and Naukri.
7. **Check the required years in the full job description before applying.** Skip 4+ years; 3 years is a stretch, decided case by case.
8. **Company check before applying:**
   - Size: 60+ real employees.
   - Ratings: AmbitionBox or Glassdoor 3.0+ on about 50 reviews.
   - Order: under-100-applicant jobs first.
9. **Referral messages are drafts.** Never click Connect or Send on LinkedIn: the user sends them.

---

## 5. Current stage (18 Dec 2026)

- **Database:** 266 jobs marked applied in total, 1,345 skipped, 70 still open and visible (new or shortlisted).
- **Redirect queue, next in order:**
  1. **No-login sites:** 2i (AI Engineer, Greenhouse), SHL, R Systems, Meltwater, HTC, Revun, Zingroll, ID8NXT, Workafy, Aqilea, Zepcruit, and two Google Forms (Virohan, Helpline).
  2. **Login-needed sites (about 36):** Workday, Oracle, Deloitte, PwC, MSD, Barclays, Optum and others.
  3. **The four "NEEDS ATTENTION" jobs** above.
- **Before the next apply session:** mark the Google Drive JobHunter folder "Available offline" so the resume can be attached.
- **Later plans:**
  - Finish the AmbitionBox company discovery for Delhi NCR, Noida and Gurgaon.
  - Referrals: rank LinkedIn connections and alumni from a connections export, and draft messages for the user to send.
  - More platforms: Instahyre, Hirist, Wellfound, Indeed/Foundit.

## 6. Starting it again

```bash
cd ~/backend-handler
cp config/profile.example.yaml config/profile.yaml   # first time on a new machine only, then fill it in
.venv/bin/python -m jobhunter serve                  # dashboard + agent API on http://127.0.0.1:8765
.venv/bin/python -m jobhunter run                    # daily fetch (or "Run now" in the dashboard)
python3 operator_tools/apply/ag.py state             # see what the controlled Chrome is showing
```
