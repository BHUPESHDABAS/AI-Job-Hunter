# Job Hunter

Personal job discovery, filtering and tracking for Full Stack / AI Engineer / Software Developer roles in Delhi NCR (plus remote India, and Bengaluru/Mumbai at a higher pay bar).

## Daily use

```bash
cd ~/backend-handler
.venv/bin/python -m jobhunter serve      # dashboard → http://127.0.0.1:8765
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
- **Cover letters:** detected and flagged as required (amber) or optional (grey). None are written yet.
- **Safety limits** (`browser` in settings.yaml): daily page views of LinkedIn 60, Naukri 80, Instahyre 40; 15 Naukri applies a day; human pacing; real Chrome, visible window.
- Only one process can use the tool's Chrome profile at a time. While the dashboard has the browser open, a separate terminal `run` skips the logged-in sites.

## Search coverage (updated)

- **Careers pages:** Greenhouse, Lever, Ashby, SmartRecruiters, Workday, Keka, Zoho Recruit, Workable, Recruitee and Eightfold. Not supported: Darwinbox (behind a Cloudflare captcha) and Freshteam (being shut down).
  - `discover --retry-missing --portal-companies` re-probes companies without a source, including employers seen on LinkedIn and Naukri.
  - Keka and Zoho boards are accepted only if the page title names the company.
- **Naukri:** one search per keyword in Delhi NCR, newest first (`sort=f`). After the first run, only jobs posted in the last day (`jobAge=1`). Pages are read until a page has no unseen jobs (at most 8 per keyword), plus your Recommended page.
- **LinkedIn:** uses LinkedIn's own filters: `f_TPR` (posted within; 24 h after the first run), `sortBy=DD` (most recent), `f_E` (experience) and `start` (paging), stopping early the same way. Once a day per location it also runs an **Under 10 applicants** (`f_EA`) pass and an **In your network** (`f_JIYN`) pass. Matching jobs are tagged and get a score boost.
- **Cutshort:** manual only. Its terms forbid automated access.

## LinkedIn (logged out) limits

Logged-out LinkedIn allows a short burst of requests, then blocks for a few minutes. Because of that:
- Each run does about 8 of the 32 searches (keyword × location), and the next run continues from where it stopped.
- Each run also fetches descriptions for stored LinkedIn jobs that are still missing one, best matches first.

Running three times a day covers every search daily. Phase 2 (logged-in LinkedIn) removes most of this limit.

## Daily schedule (optional)

`scripts/com.jobhunter.daily.plist` runs the pipeline at 08:00, 13:00 and 19:00. The install and uninstall commands are in the file.
