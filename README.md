# Job Hunter

Personal job discovery, filtering and tracking for Full Stack / AI Engineer / Software Developer roles in Delhi NCR (plus remote India, and Bengaluru, Mumbai, Pune and Hyderabad at a higher pay bar).

## Daily use

```bash
.venv/bin/python -m jobhunter serve        # macOS / Linux: dashboard → http://127.0.0.1:8765
.venv/Scripts/python -m jobhunter serve    # Windows (Git Bash / PowerShell)
```

In the dashboard, **Run now** fetches everything: company careers pages, then LinkedIn. **Careers only** is the fast run (about a minute).
From the terminal: `.venv/bin/python -m jobhunter run` (add `--no-linkedin` or `--no-llm` to skip those steps).

## How it works

1. **Sources**
   - Company careers pages, fetched directly through their public application-system feeds (Greenhouse, Lever, Ashby, SmartRecruiters, Workday).
   - LinkedIn's logged-out job search, with polite pacing.
2. **Filters**
   - Target role titles only.
   - India only.
   - Hides jobs asking for 5+ years of experience, senior/lead titles, scam signals, multi-city spam posts, stale posts (over 30 days old) and your current employer.
   - Nothing is ever hidden for salary. Everything removed is listed under **Filtered out**, with the reason.
3. **Rule score (0–100)**
   - Points for role fit, location (NCR first), experience fit, tech-stack overlap and freshness.
   - Adjusted for company stability tier and for jobs on a company's own careers page (treated as verified).
4. **Claude score**
   - The best-scoring new jobs go to Claude in batches, through your Claude Code login (headless, no tools, minimal context).
   - Claude returns: fit, verdict, reasons, gaps, a rough base-pay estimate, company tier and any legitimacy concerns.
   - Final score = 35% rule score + 65% Claude's fit.
5. **Duplicates**: the same company + title found on several sources is merged. The careers-page copy is preferred.

## Claude usage cap

- `llm.daily_budget_usd_equiv` in [config/settings.yaml](config/settings.yaml) is a hard daily cap. When it's reached, AI scoring stops for the day, you get a macOS notification, and a banner appears on the dashboard.
- The cost figure is Claude Code's list-price equivalent, used here as a measure of how much quota you've used. Compare it with `/usage` in Claude Code and adjust the cap so it stays within 30–40% of your allowance.

## Files

| Path | What |
|---|---|
| `config/profile.yaml` | Your details, salary/notice answers, the resume summary sent to Claude |
| `config/settings.yaml` | Search keywords, locations, pacing, Claude model and budget |
| `config/companies.yaml` | Curated companies with stability tiers. Add companies here, then run `discover` |
| `data/jobhunter.db` | Everything stored (SQLite) |
| `jobhunter/` | Fetchers, scoring, pipeline, Claude wrapper |
| `web/` | Dashboard (FastAPI + plain HTML/JS) |

## Commands

```bash
.venv/bin/python -m jobhunter discover        # find careers platforms for new companies in companies.yaml
.venv/bin/python -m jobhunter discover --all  # re-check every company
.venv/bin/python -m jobhunter budget          # today's Claude usage
```

## Phase 2: logged-in sites and applying

- **One-time login:** `.venv/bin/python -m jobhunter login` opens the tool's own Chrome profile (`browser_profiles/main`). Log in to LinkedIn, Naukri and Instahyre, then close the window.
- **Naukri:** each run does 4 rotating searches, reads your Recommended jobs page and opens up to 20 job pages. The tool reads the data Naukri's own pages load. **Apply on Naukri** in the dashboard clicks Naukri's Apply for that job. If Naukri asks recruiter questions, the tab is left open for you. Jobs that redirect to the company's site switch to Fill & Review.
- **LinkedIn (logged in, read-only):** each run does 3 rotating searches and reads up to 20 job cards. You apply on LinkedIn yourself.
- **Fill & Review** (Greenhouse, Lever, Ashby, SmartRecruiters, Naukri jobs that apply on company sites):
  - Fills your details, uploads your resume and drafts answers to custom questions with Claude.
  - Green = filled, orange = needs you. Demographic questions and questions about work rights in other countries are always left to you.
  - **You click Submit.** Submission is detected and the job is marked Applied.
- **Cover letters:** detected and flagged as required (amber) or optional (grey). Generate one with `cover_letters/make_cover_letter.py` (see Updates below).
- **Safety limits** (`browser` in settings.yaml): daily page views (currently LinkedIn 500, Naukri 600, Instahyre 40); 15 Naukri applies a day; human pacing; real Chrome, visible window.
- Only one process can use the tool's Chrome profile at a time. While the dashboard has the browser open, a separate terminal `run` skips the logged-in sites.

## Search coverage (updated)

- **Careers pages:** Greenhouse, Lever, Ashby, SmartRecruiters, Workday, Keka, Zoho Recruit, Workable, Recruitee and Eightfold. Not supported: Darwinbox (behind a Cloudflare captcha) and Freshteam (being shut down).
  - `discover --retry-missing --portal-companies` re-probes companies without a source, including employers seen on LinkedIn and Naukri.
  - Keka and Zoho boards are accepted only if the page title names the company.
- **Naukri:** one search per keyword in Delhi NCR, newest first (`sort=f`), only jobs posted in the last day (`jobAge=1`). A keyword stops after two pages in a row add nothing new (at most 8 pages), plus your Recommended page.
- **LinkedIn:** uses LinkedIn's own filters: `f_TPR=r86400` (posted in the last 24 h), `sortBy=DD` (most recent), `f_E` (experience) and `start` (paging), stopping early the same way. Once a day per location it also runs an **Under 10 applicants** (`f_EA`) pass and an **In your network** (`f_JIYN`) pass, also limited to 24 h. Matching jobs are tagged and get a score boost.
- **Freshness limit:** `portals.max_posted_age_days: 1` keeps only jobs posted today or yesterday, from searches and from recommendation lists. Set it to `0` to go back to the adaptive 1/3/7-day window.
- **Cutshort:** manual only. Its terms forbid automated access.

## LinkedIn (logged out) limits

Logged-out LinkedIn allows a short burst of requests, then blocks for a few minutes. Because of that:
- Each run does about 8 of the 32 searches (keyword × location), and the next run continues from where it stopped.
- Each run also fetches descriptions for stored LinkedIn jobs that are still missing one, best matches first.

Running three times a day covers every search daily. Phase 2 (logged-in LinkedIn) removes most of this limit.

## Updates (Dec 2026)

Work done with Claude Code while applying daily. Day-by-day detail is in [CHAT_HISTORY.md](CHAT_HISTORY.md).

### Fetching
- **Last 24 hours only.** Naukri and LinkedIn searches, LinkedIn's daily special passes and both sites' recommendation lists keep only fresh postings (`portals.max_posted_age_days`). Each run logs how many older jobs it dropped.
- **Fewer wasted Naukri page views.** Searches stop early enough to leave page views for reading job descriptions (`details_per_run` + 6), and a keyword stops after two pages in a row with nothing new. `browser.views_left()` reports the remaining daily allowance.
- **Longer runs are kept.** The Naukri + LinkedIn fetch can take up to 90 minutes, and jobs collected before a timeout are still stored.
- **Re-posts stay hidden.** A new copy of a job you already skipped or applied to (same company and title) is hidden as a duplicate.

### Choosing what to apply to
- **`operator_tools/company_check.py`:** reads the company's LinkedIn About and People pages, AmbitionBox and Glassdoor, then scores it: 35% review-adjusted rating, 35% real size, 20% stability, 10% engineering depth. 60+ passes, 45–59 is a maybe, under 45 fails, with hard floors for very small companies and low ratings. Results are cached in the `companies` table and shown as a chip on dashboard cards.
- **`operator_tools/fresh_queue.py`:** apply order. Jobs under 100 applicants come first, then the freshest postings, then company check and fit. `--probe N` reads live applicant counts.
- **`operator_tools/redirect_queue.py`:** ranks pending jobs that apply on a company's own site (LinkedIn/Naukri redirects and careers-page jobs). Order is company tier, then experience asked, then freshness. Off-stack and senior titles are flagged; 4+ years, low posted CTC and out-of-area locations are left out with the reason.
- **`operator_tools/referrals.py`:** finds people who could refer you (1st-degree connections, then DTU alumni, then 2nd-degree engineers) and drafts a message for each in the `referrals` table and `data/referrals.md`. You send every message yourself; the tool never clicks Connect or Send.
- **Filtered out tab:** cleared on each dashboard Run. `POST /api/filtered/clear?keep=N` clears it by hand.

### Applying (browser agent)
Claude drives the tool's Chrome through `/api/agent/*` while you handle logins, OTPs, captchas, consent boxes and the final Submit.
- `open`, `close`, `switch`, `state` (`?shot=true` saves a screenshot), `aria`, `click`, `fill`, `click_role`, `type_role`, `fill_label`.
- **`upload`** takes an optional `path`, so a cover letter can go into a cover-letter slot (the resume is the default). It targets only file inputs, so a hidden field with a stale tag can't intercept it.
- **`frames`** (new) lists a page's frame URLs. Forms embedded in an iframe (for example TalentRecruit) can then be opened directly.
- `operator_tools/apply/ag.py` is the command-line wrapper. It reopens Chrome if the last tab was closed and prints UTF-8 safely on Windows consoles.

### Cover letters
`cover_letters/make_cover_letter.py` writes a tailored, one-page letter as a PDF and a text file in `cover_letters/out/` (git-ignored).
- **Header:** the same as your resume, built from `config/profile.yaml`.
- **Body:** Claude writes it from the job description and your profile, 230–320 words. It uses only facts from your profile, never mentions skills you don't have, and closes with your notice period.
- **PDF:** rendered with Playwright's headless Chrome, so no PDF library is needed.

```bash
.venv/Scripts/python cover_letters/make_cover_letter.py --job linkedin:<id> [--location "Noida, India"] [--notes "extra context"]
.venv/Scripts/python cover_letters/make_cover_letter.py --company "Acme" --title "AI Engineer" --jd-file jd.txt
```

### Target cities (17 Dec)
- **Bengaluru, Mumbai, Pune and Hyderabad** are target cities alongside Delhi NCR and remote. They score just below NCR and remote (11 location points vs 15/14); other Indian cities score 3. The outside-NCR expected pay in `profile.yaml` applies there; nothing is hidden for pay.
- **Searches:** Naukri searches every keyword in `delhi-ncr, bangalore, mumbai, pune, hyderabad` (40 searches a run, all 80 every 2 runs). LinkedIn adds the four cities to its locations (16 searches a run, all 80 every 5 runs, to stay under the 500 daily page views).
- **Careers pages:** `config/companies.yaml` has a new section of stable product companies and GCCs in those cities; run `discover` after adding more.

### Settings changed
- **Claude model:** `opus`, with a daily budget of 10 USD-equivalent (was `haiku` at 1).
- **Daily page views:** LinkedIn 500, Naukri 600.
- **`.gitignore`:** now also excludes PDFs and Word files, databases, `.env` files, keys, credentials, cookies and generated cover letters.

## Using two machines (shared data folder)

Code syncs through GitHub. The data (database, ledger, queues, `profile.yaml`) can live in a cloud-synced folder (OneDrive, Google Drive or Dropbox) that both machines use. **Only one machine runs the app at a time.**

- **`JOBHUNTER_DATA`:** set this environment variable on each machine to that machine's path of the synced folder. If it isn't set, everything stays in the project's `data/` folder as before.
- **What is shared:** `jobhunter.db`, `job_ledger.csv`, queue files, `referrals.md` and, if you put it there, `profile.yaml`. The app reads `profile.yaml` from the shared folder first, then from `config/`.
- **What stays per machine:** the browser profile (log in to LinkedIn, Naukri and other sites on each machine), agent screenshots, Claude's empty working folder, and your Claude Code login.
- **Database mode:** in a shared folder the database runs as one self-contained file (SQLite `journal_mode=DELETE`), so the sync tool never copies a half-written side file.
- **In-use guard:** `serve` writes `in_use.json` in the shared folder and deletes it when the server stops. If the other machine started it in the last 12 hours, `serve` refuses to start. Use `serve --force` only if that machine is already off.

- **Resume across Windows and macOS:** put the resume PDF in the shared folder and write `resume_pdf: BhupeshDabasSDE_Resume.pdf` (no folder) in the shared `profile.yaml`. Relative paths are looked up in the shared folder, then `config/`, so one profile works on both systems.

**Google Drive for Desktop (Windows + Mac):**
- Windows: `setx JOBHUNTER_DATA "G:\My Drive\JobHunter"` (the drive letter may differ).
- macOS: add `export JOBHUNTER_DATA="$HOME/Library/CloudStorage/GoogleDrive-<your-email>/My Drive/JobHunter"` to `~/.zshrc`.
- Right-click the `JobHunter` folder → **Offline access → Available offline** on both machines, so the database is a real local file and not streamed on demand.

**Switching machines:** stop the server (Ctrl+C) → wait for the cloud app to show "up to date" → `git pull` on the other machine → start the server there.

## Daily schedule (optional)

`scripts/com.jobhunter.daily.plist` runs the pipeline at 08:00, 13:00 and 19:00. The install and uninstall commands are in the file.
