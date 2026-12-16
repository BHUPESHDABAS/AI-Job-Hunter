"""Make a one-page cover letter PDF for a job, tailored to the job description.

The header is fixed and matches the resume (name, title, contact line, links). The body is written
by Claude from two inputs only: the job description and the candidate profile in config/profile.yaml.
The prompt forbids inventing anything that is not in the profile.

Usage (from the project root):
  .venv/Scripts/python cover_letters/make_cover_letter.py --job linkedin:4464160447
  .venv/Scripts/python cover_letters/make_cover_letter.py --company "Acme" --title "AI Engineer" --jd-file jd.txt
Options:
  --manager "Name"   address the letter to a named person instead of "Hiring Team"
  --notes "..."      extra points to work in (e.g. "mention I can join in 15 days")
  --no-pdf           print the text only

Output: cover_letters/out/<Company>_<Title>_<date>.pdf and a matching .txt (for paste boxes).
"""
import argparse
import datetime as dt
import html
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from jobhunter import config, db, llm  # noqa: E402

OUT = Path(__file__).resolve().parent / "out"

SYSTEM = """You write cover letters for one specific candidate. Rules you never break:
- Use ONLY facts from the CANDIDATE PROFILE. Never invent employers, projects, numbers, skills, years, degrees or certifications.
- Experience is about 1 year 4 months full-time plus about 7 months of internships. Never claim more.
- If the job asks for a skill the profile does not have, do not claim it and do not mention it at all (no "I have not yet used X"). Write only about what the candidate has done.
- Pick the 2-3 profile achievements most relevant to THIS job and connect each to a stated requirement.
- Plain, confident, specific English. No clichés ("I am writing to express", "passionate", "perfect fit", "esteemed", "synergy"), no exclamation marks, no emojis.
- 230-320 words in the body, 3 or 4 short paragraphs. Opening says the role and one concrete reason it fits. Closing gives the notice period and invites a conversation.
- Do not include the header, date, address, salutation or sign-off; only the body paragraphs.
Return JSON only: {"paragraphs": ["...", "..."]}"""


def candidate_profile() -> str:
    p = config.profile()
    fa = p.get("form_answers", {}) or {}
    skills = ", ".join(f"{k} ({v} yr)" for k, v in (p.get("skill_years") or {}).items())
    return "\n".join([
        f"Name: {p.get('name')}",
        f"Current role: {p.get('current_title')} at {fa.get('current_company_full', p.get('current_company'))}",
        f"Experience: {fa.get('total_experience_text', '')}",
        f"Education: {fa.get('education_degree')}, {fa.get('education_school')} ({fa.get('graduation_year')})",
        f"Notice period: {fa.get('notice_period')}",
        f"Location: {p.get('location')}; willing to relocate: {fa.get('willing_to_relocate')}",
        "Profile and achievements:",
        (p.get("summary_for_llm") or "").strip(),
        f"Skill years: {skills}",
    ])


def job_from_db(job_id: str) -> dict:
    conn = db.connect()
    r = conn.execute("SELECT company, title, location, description FROM jobs WHERE id=?", (job_id,)).fetchone()
    if not r:
        sys.exit(f"job {job_id} not found")
    loc = re.sub(r"\s*\((?:On-site|Hybrid|Remote)\)", "", r[2] or "").strip()
    return {"company": r[0], "title": r[1], "location": loc, "jd": r[3] or ""}


def write_body(job: dict, notes: str) -> list[str]:
    s = config.settings().get("llm", {}) or {}
    conn = db.connect()
    prompt = (f"JOB\nCompany: {job['company']}\nRole: {job['title']}\nLocation: {job['location']}\n"
              f"Description:\n{job['jd'][:9000]}\n\nCANDIDATE PROFILE\n{candidate_profile()}\n"
              + (f"\nEXTRA POINTS FROM THE CANDIDATE\n{notes}\n" if notes else ""))
    text = llm.call(conn, prompt, system=SYSTEM, model=s.get("model", "opus"), purpose="cover_letter",
                    budget=float(s.get("daily_budget_usd_equiv", 10)), claude_bin=s.get("claude_bin", "auto"))
    paras = [p.strip() for p in llm.extract_json(text).get("paragraphs", []) if p.strip()]
    if not paras:
        raise SystemExit("Claude returned no paragraphs")
    return paras


def render_html(job: dict, paras: list[str], manager: str) -> str:
    p = config.profile()
    links = p.get("links", {}) or {}
    e = html.escape
    today = dt.date.today().strftime("%d %B %Y").lstrip("0")
    body = "".join(f"<p>{e(x)}</p>" for x in paras)
    return f"""<!DOCTYPE html><html><head><meta charset="utf-8"><title>Cover Letter - {e(p.get('name', ''))} - {e(job['company'])}</title><style>
@page {{ size: A4; margin: 16mm 20mm 18mm 20mm; }}
body {{ font-family: "Helvetica Neue", Helvetica, Arial, sans-serif; color: #000; font-size: 10.8pt; line-height: 1.45; }}
.head {{ text-align: center; }}
.name {{ font-size: 25pt; margin: 0 0 2px; font-weight: 400; }}
.role {{ font-weight: 700; font-size: 11pt; margin: 0 0 3px; }}
.contact, .links {{ font-size: 10.5pt; margin: 1px 0; }}
.links a {{ color: #000; }}
.sep {{ margin: 0 6px; }}
hr {{ border: 0; border-top: 1px solid #000; margin: 10px 0 14px; }}
.meta p {{ margin: 0; }}
.re {{ font-weight: 700; margin: 14px 0 10px; }}
.body p {{ margin: 0 0 9px; text-align: justify; }}
.sign {{ margin-top: 14px; }}
</style></head><body>
<div class="head">
  <div class="name">{e(p.get('name', ''))}</div>
  <div class="role">{e(p.get('current_title', ''))}</div>
  <div class="contact">{e(p.get('location', ''))}<span class="sep">|</span>{e(p.get('phone', ''))}<span class="sep">|</span>{e(p.get('email', ''))}</div>
  <div class="links"><a href="{e(links.get('linkedin', ''))}">LinkedIn</a><span class="sep">|</span><a href="{e(links.get('github', ''))}">GitHub</a><span class="sep">|</span><a href="{e(links.get('leetcode', ''))}">LeetCode</a></div>
</div>
<hr>
<div class="meta"><p>{today}</p><p style="margin-top:10px">{e(manager or 'Hiring Team')}</p><p>{e(job['company'])}</p>{f"<p>{e(job['location'])}</p>" if job['location'] else ''}</div>
<div class="re">Re: Application for {e(job['title'])}</div>
<div class="body"><p>Dear {e(manager or 'Hiring Team')},</p>{body}</div>
<div class="sign"><p style="margin:0">Sincerely,</p><p style="margin:4px 0 0">{e(p.get('name', ''))}</p></div>
</body></html>"""


def to_pdf(page_html: str, out_pdf: Path):
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        try:
            browser = pw.chromium.launch(channel="chrome", headless=True)
        except Exception:
            browser = pw.chromium.launch(headless=True)
        page = browser.new_page()
        page.set_content(page_html, wait_until="load")
        page.pdf(path=str(out_pdf), format="A4", print_background=True, prefer_css_page_size=True)
        browser.close()


def slug(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "_", s).strip("_")[:40]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--job")
    ap.add_argument("--company")
    ap.add_argument("--title")
    ap.add_argument("--location", default="")
    ap.add_argument("--jd-file")
    ap.add_argument("--manager", default="")
    ap.add_argument("--notes", default="")
    ap.add_argument("--no-pdf", action="store_true")
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    if a.job:
        job = job_from_db(a.job)
        if a.location:
            job["location"] = a.location
    elif a.company and a.title and a.jd_file:
        job = {"company": a.company, "title": a.title, "location": a.location,
               "jd": Path(a.jd_file).read_text(encoding="utf-8", errors="replace")}
    else:
        ap.error("give --job, or --company + --title + --jd-file")
    if len(job["jd"]) < 200:
        print("warning: the job description is very short; the letter will be generic", file=sys.stderr)

    paras = write_body(job, a.notes)
    text = "\n\n".join(paras)
    print(text)
    if a.no_pdf:
        return
    OUT.mkdir(exist_ok=True)
    base = OUT / f"{slug(job['company'])}_{slug(job['title'])}_{dt.date.today():%Y%m%d}"
    base.with_suffix(".txt").write_text(f"Dear {a.manager or 'Hiring Team'},\n\n{text}\n\nSincerely,\n{config.profile().get('name')}\n",
                                        encoding="utf-8")
    to_pdf(render_html(job, paras, a.manager), base.with_suffix(".pdf"))
    if a.job:
        conn = db.connect()
        meta = json.loads(conn.execute("SELECT meta FROM jobs WHERE id=?", (a.job,)).fetchone()[0] or "{}")
        meta["cover_letter"] = str(base.with_suffix(".pdf"))
        conn.execute("UPDATE jobs SET meta=? WHERE id=?", (json.dumps(meta), a.job))
        conn.commit()
    print(f"\nPDF: {base.with_suffix('.pdf')}\nTXT: {base.with_suffix('.txt')}")


if __name__ == "__main__":
    main()
