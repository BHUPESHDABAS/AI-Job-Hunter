"""Fill & Review: fills a job application form in the visible browser, never submits it.

Flow: open apply page → collect fields with their labels → fill what maps to your profile →
ask Claude to draft answers for remaining questions → upload resume → highlight fields left for
you (green = filled, orange = needs you) → you review and click Submit yourself.
"""
import json
import re

from . import config, db, llm

# label regex → form_answers key (or callable(profile) → value)
RULES = [
    (r"\bfirst\s*name|given name", "first_name"),
    (r"\blast\s*name|surname|family name", "last_name"),
    (r"^(full\s*)?name\b|your name|legal name|candidate name", "name"),
    (r"e-?mail", "email"),
    (r"^country\b|country of residence|country code", "country"),
    (r"phone|mobile|contact number|whatsapp", "phone"),
    (r"linkedin", "linkedin"),
    (r"github", "github"),
    (r"portfolio|website|personal site|blog|other (url|link)", "github"),
    (r"current (company|employer|organi[sz]ation)|present (company|employer)|company name", "current_company_full"),
    (r"current (title|role|designation|position)|job title|designation", "current_title"),
    (r"notice period", "notice_period"),
    (r"earliest|start date|when can you (start|join)|joining|availability", "earliest_start"),
    (r"current (ctc|salary|compensation|package)|present (ctc|salary)", "current_ctc"),
    (r"expected (ctc|salary|compensation|package)|salary expectation|desired (salary|compensation)|compensation expectation", "expected_ctc"),
    (r"years of (relevant |professional |total )?experience|total experience|how many years|experience \(years\)", "total_experience_years"),
    (r"authori[sz]ed|legally (able|eligible|entitled)|eligible to work|right to work|work permit", "authorized_to_work_in_india"),
    (r"sponsor|visa", "needs_visa_sponsorship"),
    (r"relocat", "willing_to_relocate"),
    (r"hear about|how did you (find|learn|discover)|referral source|source of application", "how_did_you_hear"),
    (r"university|school|college|institution", "education_school"),
    (r"degree|qualification", "education_degree"),
    (r"graduation (year|date)|year of (graduation|passing)", "graduation_year"),
    (r"\b(city|location|where are you (based|located)|current location|address)\b", "current_location"),
]
# questions about work rights in another country must be answered by you (a wrong "Yes" is a false statement)
FOREIGN_Q = re.compile(r"united states|\bu\.?s\.?a?\b|h-?1b|united kingdom|\buk\b|canada|europe|\beu\b|australia|singapore|green card", re.I)
SKIP = re.compile(r"gender|sex\b|race|ethnic|veteran|disabilit|pronoun|sexual orientation|religion|caste|date of birth|\bdob\b|marital", re.I)
COVER = re.compile(r"cover[\s_-]*letter|motivation letter", re.I)
RESUME = re.compile(r"resume|\bcv\b|curriculum", re.I)
CONFIRM = re.compile(r"thank you for (applying|your application|your interest)|application (has been )?(submitted|received)|"
                     r"we('ve| have) received your application|successfully (applied|submitted)", re.I)

COLLECT_JS = r"""
() => {
  const out = [];
  const vis = (el) => { const r = el.getBoundingClientRect(); const s = getComputedStyle(el);
    return (r.width > 0 || r.height > 0 || el.type === 'file') && s.visibility !== 'hidden' && s.display !== 'none'; };
  const txt = (n) => (n ? (n.innerText || n.textContent || '').replace(/\s+/g, ' ').trim() : '');
  const labelOf = (el) => {
    if (el.labels && el.labels.length) return [...el.labels].map(txt).join(' ');
    if (el.getAttribute('aria-label')) return el.getAttribute('aria-label');
    const lb = el.getAttribute('aria-labelledby');
    if (lb) return lb.split(/\s+/).map(id => txt(document.getElementById(id))).join(' ');
    const fs = el.closest('fieldset'); if (fs && fs.querySelector('legend')) return txt(fs.querySelector('legend'));
    let p = el.parentElement;
    for (let i = 0; i < 4 && p; i++, p = p.parentElement) {
      const l = p.querySelector('label, legend, .label, [class*="label"], [class*="question"]');
      if (l && !l.contains(el) && txt(l)) return txt(l);
    }
    return el.getAttribute('placeholder') || el.name || '';
  };
  let i = 0;
  const seenRadio = new Set();
  for (const el of document.querySelectorAll('input, textarea, select')) {
    const type = (el.type || el.tagName).toLowerCase();
    if (['hidden', 'submit', 'button', 'image', 'reset', 'search'].includes(type)) continue;
    if (!vis(el) && type !== 'file') continue;
    // hidden twins of custom dropdowns (react-select "requiredInput") — not real fields
    if (type !== 'file' && (el.getAttribute('aria-hidden') === 'true' || el.tabIndex === -1)) continue;
    if (type === 'radio' || type === 'checkbox') {
      const key = el.name || labelOf(el);
      if (type === 'radio') { if (seenRadio.has(key)) continue; seenRadio.add(key); }
    }
    const id = 'jh' + (i++);
    el.setAttribute('data-jh', id);
    let options = null;
    if (el.tagName === 'SELECT') options = [...el.options].map(o => o.text.trim()).filter(Boolean);
    if (type === 'radio') options = [...document.querySelectorAll(`input[type=radio][name="${CSS.escape(el.name)}"]`)].map(r => labelOf(r) || r.value);
    let label = labelOf(el);
    if (type === 'radio') { const fs = el.closest('fieldset'); const q = fs && fs.querySelector('legend'); if (q) label = txt(q); }
    out.push({ id, type, name: (el.name || '') + ' ' + (el.id || ''), label: label.slice(0, 300), required: el.required || /\*/.test(label),
               role: el.getAttribute('role') || '', options, value: type === 'password' ? '' : (el.value || '') });
  }
  return out;
}
"""

MARK_JS = r"""
([filled, needs, msg]) => {
  for (const id of filled) { const el = document.querySelector(`[data-jh="${id}"]`); if (el) el.style.outline = '2px solid #22b26e'; }
  for (const id of needs) { const el = document.querySelector(`[data-jh="${id}"]`); if (el) el.style.outline = '2px solid #f2911b'; }
  let b = document.getElementById('jh-banner');
  if (!b) { b = document.createElement('div'); b.id = 'jh-banner'; document.body.appendChild(b); }
  b.style.cssText = 'position:fixed;z-index:2147483647;left:16px;bottom:16px;max-width:420px;padding:12px 16px;border-radius:12px;' +
    'background:#1a1f3d;color:#fff;font:13px/1.45 -apple-system,sans-serif;box-shadow:0 8px 24px rgba(0,0,0,.25)';
  b.innerHTML = msg;
  b.onclick = () => b.remove();
}
"""


RADIO_JS = r"""
([name, opt]) => {
  const t = (n) => (n ? (n.innerText || n.textContent || '').replace(/\s+/g, ' ').trim() : '');
  for (const r of document.querySelectorAll(`input[type=radio][name="${CSS.escape(name)}"]`)) {
    const l = (r.labels && r.labels.length) ? t(r.labels[0]) : (r.getAttribute('aria-label') || r.value);
    if (l === opt) { r.click(); return true; }
  }
  return false;
}
"""

# Only on these hosts is an "Apply" button known to merely reveal the form (never submit).
REVEAL_SAFE_HOSTS = re.compile(r"greenhouse\.io|lever\.co|ashbyhq\.com|smartrecruiters\.com|keka\.com|zohorecruit\.|workable\.com|recruitee\.com")


def apply_url_for(job: dict) -> str | None:
    src, ext = job["source"], job.get("ext_id")
    if src == "greenhouse":
        # standalone embed form: avoids redirects to company sites that hide the form behind iframes
        slug = job["id"].split(":")[1]
        return f"https://boards.greenhouse.io/embed/job_app?for={slug}&token={ext}"
    if src == "lever":
        return job.get("apply_url") or (job["url"].rstrip("/") + "/apply")
    if src == "ashby":
        return job.get("apply_url") or (job["url"].rstrip("/") + "/application")
    return job.get("apply_url") or job.get("url")


def _answers(prof):
    a = dict(prof.get("form_answers") or {})
    a.setdefault("country", "India")
    a.update({"name": prof.get("name"), "email": prof.get("email"), "phone": prof.get("phone"),
              "current_title": prof.get("current_title"), **{k: v for k, v in (prof.get("links") or {}).items()}})
    return a


NCR_OPT = re.compile(r"noida|gurgaon|gurugram|delhi|ncr", re.I)
LOC_CHOICE = re.compile(r"which (office|location|city)|preferred (office|location|city)|location.*(applying|prefer)|work location", re.I)

VALUES_JS = "(ids) => ids.map(id => { const el = document.querySelector(`[data-jh=\"${id}\"]`); return el ? (el.type === 'radio' ? (document.querySelector(`input[type=radio][name=\"${CSS.escape(el.name)}\"]:checked`) ? 'x' : '') : (el.type === 'password' ? '' : (el.value || ''))) : '' })"


def _rule_value(label: str, answers: dict, options=None):
    l = label.lower()
    if options and LOC_CHOICE.search(l):
        ncr = [o for o in options if NCR_OPT.search(o)]
        if ncr:
            return ncr[0]
    for rx, key in RULES:
        if re.search(rx, l):
            return answers.get(key)
    return None


def _pick_option(options, value):
    """Best option for a value (exact → contains → yes/no heuristics)."""
    if not options or value is None:
        return None
    v = str(value).lower()
    for o in options:
        if o.lower() == v:
            return o
    for o in options:
        if v and (v in o.lower() or o.lower() in v) and len(o) > 1:
            return o
    first = v.split()[0] if v.split() else v
    for o in options:
        if o.lower().startswith(first[:3]) and first[:3] in ("yes", "no"):
            return o
    return None


def merge_meta(conn, job_id, patch: dict):
    row = conn.execute("SELECT meta FROM jobs WHERE id=?", (job_id,)).fetchone()
    meta = json.loads(row["meta"]) if row and row["meta"] else {}
    meta.update(patch)
    conn.execute("UPDATE jobs SET meta=? WHERE id=?", (json.dumps(meta), job_id))
    conn.commit()


LLM_SYSTEM = ("You fill job application questions for one candidate. Answer truthfully ONLY from the candidate "
              "profile; never invent experience, numbers, employers or skills. Keep text answers short and "
              "professional (1-3 sentences unless the question clearly needs more, max 120 words). Write in first "
              "person. If an answer can't be derived from the profile, or the question is about work authorization in a country other than India, return null for it. Output only JSON.")


def _llm_answers(conn, prof, job, fields):
    if not fields:
        return {}
    lc = config.settings().get("llm", {})
    payload = [{"id": f["id"], "question": f["label"], "type": f["type"], "options": f.get("options")} for f in fields]
    prompt = (f"CANDIDATE PROFILE\n{prof.get('summary_for_llm', '')}\n"
              f"Standard answers: {json.dumps(prof.get('form_answers', {}), ensure_ascii=False)}\n\n"
              f"JOB: {job['title']} at {job['company']}\n{(job.get('description') or '')[:2500]}\n\n"
              f"QUESTIONS\n{json.dumps(payload, ensure_ascii=False)}\n\n"
              'Return {"<id>": "<answer or exact option text>" | null, ...}. For questions with options, '
              "answer with one option's exact text.")
    text = llm.call(conn, prompt, system=LLM_SYSTEM, model=lc.get("form_model", "sonnet"), purpose="form",
                    budget=float(lc.get("daily_budget_usd_equiv", 1.0)), claude_bin=lc.get("claude_bin", "auto"))
    out = llm.extract_json(text)
    return out if isinstance(out, dict) else {}


def _set(page, f, value, resume_path):
    sel = f'[data-jh="{f["id"]}"]'
    loc = page.locator(sel).first
    t = f["type"]
    if t == "file":
        loc.set_input_files(resume_path)
        return True
    if t == "select" or t == "select-one":
        opt = _pick_option(f.get("options"), value)
        if not opt:
            return False
        loc.select_option(label=opt)
        return True
    if t == "radio":
        opt = _pick_option(f.get("options"), value)
        if not opt or not f.get("name"):
            return False
        return bool(page.evaluate(RADIO_JS, [f["name"], opt]))
    if t == "checkbox":
        return False  # consent / terms checkboxes are left for you
    if f.get("role") == "combobox":
        loc.click()
        loc.fill(str(value))
        page.wait_for_timeout(800)
        opts = page.get_by_role("option")
        texts = [t.strip() for t in opts.all_inner_texts()]
        v = str(value).strip().lower()
        pick = next((i for i, t in enumerate(texts) if t.lower() == v), None)
        if pick is None:
            pick = next((i for i, t in enumerate(texts) if t.lower().startswith(v)), None)
        if pick is None:
            pick = next((i for i, t in enumerate(texts) if re.search(rf"\b{re.escape(v)}\b", t.lower())), None)
        if pick is None:
            loc.fill("")
            return False
        opts.nth(pick).click()
        return True
    loc.fill(str(value))
    return True


def fill_and_review(w, job_id: str):
    """Browser-worker task. Opens the application, fills it, leaves it open for you to submit."""
    conn = db.connect()
    job = dict(conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone())
    prof = config.profile()
    answers = _answers(prof)
    url = apply_url_for(job)
    page = w.new_page()
    portal_host = re.search(r"naukri\.com|linkedin\.com", url or "")
    if job["source"] == "naukri" and portal_host:
        # Naukri "apply on company site" job without a known address: open Naukri's company-site link
        # (this only opens the company's page; it submits nothing), then fill the form there.
        from .browser import count_view
        count_view(conn, "naukri")
        page.goto(job["url"], wait_until="domcontentloaded", timeout=60000)
        page.wait_for_timeout(4000)
        ext = page.locator("#company-site-button")
        if not ext.count():
            ext = page.get_by_role("button", name=re.compile(r"company site", re.I))
        if not ext.count():
            conn.close()
            return f"{job['company']}: this Naukri job has no company-site link. Use Apply on Naukri instead."
        with page.expect_popup(timeout=15000) as pop:
            ext.first.click()
        page = pop.value
        page.wait_for_load_state("domcontentloaded")
        page.wait_for_timeout(3500)
        conn.execute("UPDATE jobs SET apply_url=? WHERE id=?", (page.url, job_id))
        conn.commit()
    elif portal_host:
        conn.close()
        return f"{job['company']}: no company-site application known for this job yet. Apply on the portal instead."
    else:
        page.goto(url, wait_until="domcontentloaded", timeout=60000)
        page.wait_for_timeout(3500)

    # many career pages show the description first with an "Apply" button that reveals the form
    if REVEAL_SAFE_HOSTS.search(page.url) and not page.locator("input[type=file], input[type=email]").count():
        btn = page.get_by_role("button", name=re.compile(r"^\s*apply( for this job| now)?\s*$", re.I)).first
        if not btn.count():
            btn = page.get_by_role("link", name=re.compile(r"^\s*apply( for this job| now)?\s*$", re.I)).first
        if btn.count():
            btn.click()
            page.wait_for_timeout(3000)

    fields = page.evaluate(COLLECT_JS)
    if not fields:
        conn.close()
        return f"Opened {job['company']}: no form found (it may need an account/login). Please apply in that tab."

    filled, needs, ask_llm = [], [], []
    cover = None
    resume = prof.get("resume_pdf")
    # separate country-code picker present → phone field wants the local number only
    if any(re.match(r"^country", (f["label"] or "").lower()) for f in fields):
        answers["phone"] = re.sub(r"^\+?91[\s-]*", "", str(answers.get("phone") or ""))

    # 1) resume first: many forms parse it and overwrite fields, so we fill everything after parsing
    files = [f for f in fields if f["type"] == "file"]
    resume_ok = False
    for f in files:
        label = f["label"] or f["name"]
        if COVER.search(label) or COVER.search(f["name"]):
            continue
        if RESUME.search(label) or RESUME.search(f["name"]) or len(files) == 1:
            try:
                _set(page, f, None, resume)
                resume_ok = True
            except Exception:
                pass
    if resume_ok:
        page.wait_for_timeout(7000)
        fields = page.evaluate(COLLECT_JS)  # re-collect after parsing (DOM may have changed)

    # labels that repeat (work-history / education rows: "Company name", "Job title", "From"...) belong to
    # separate entries — never fill them from the single "current job" answer
    label_counts: dict = {}
    for f in fields:
        if f["type"] in ("file", "radio", "checkbox"):
            continue  # hidden file inputs often borrow a neighbouring label (e.g. Ashby's "Name")
        k = (f["label"] or f["name"]).strip().lower()
        label_counts[k] = label_counts.get(k, 0) + 1

    for f in fields:
        label = f["label"] or f["name"]
        if label_counts.get(label.strip().lower(), 0) > 1 and f["type"] not in ("radio", "file"):
            continue  # repeated section (e.g. 3 experience entries) — leave whatever resume parsing filled
        if COVER.search(label) or COVER.search(f["name"]):
            cover = "required" if f["required"] else "optional"
            needs.append(f["id"]) if f["required"] else None
            continue
        if f["type"] == "file":
            if resume_ok and (RESUME.search(label) or RESUME.search(f["name"]) or len(files) == 1):
                filled.append(f["id"])
            elif f["required"]:
                needs.append(f["id"])
            continue
        if SKIP.search(label) or FOREIGN_Q.search(label):
            needs.append(f["id"]) if f["required"] else None
            continue
        val = _rule_value(label, answers, f.get("options"))
        if f["value"] and f["type"] not in ("radio", "select", "select-one"):
            continue  # already filled (e.g. by the site's resume parsing) — never overwrite it
        if val is None:
            if f["type"] != "checkbox" and (f["required"] or f["type"] in ("textarea", "select", "select-one", "radio")):
                ask_llm.append(f)
            continue
        try:
            (filled if _set(page, f, val, resume) else needs).append(f["id"])
        except Exception:
            needs.append(f["id"])
        page.wait_for_timeout(150)

    llm_note = ""
    if ask_llm:
        try:
            drafted = _llm_answers(conn, prof, job, ask_llm)
        except llm.BudgetExceeded:
            drafted, llm_note = {}, " Claude budget reached, so custom questions were left for you."
        except Exception as e:
            drafted, llm_note = {}, f" Couldn't draft custom answers ({type(e).__name__})."
        for f in ask_llm:
            v = drafted.get(f["id"])
            if v in (None, "", "null"):
                if f["required"]:
                    needs.append(f["id"])
                continue
            try:
                (filled if _set(page, f, v, resume) else needs).append(f["id"])
            except Exception:
                needs.append(f["id"])

    # 3) verify: anything we "filled" that is still empty (autocomplete fields etc.) → needs you
    check_ids = [i for i in filled if i not in {f["id"] for f in fields if f["type"] == "file"}]
    if check_ids:
        vals = page.evaluate(VALUES_JS, check_ids)
        for i, v in zip(check_ids, vals):
            if not v:
                filled.remove(i)
                needs.append(i)

    if cover:
        merge_meta(conn, job_id, {"cover_letter": cover})
    db.log_event(conn, job_id, "filled", {"filled": len(filled), "needs_you": len(needs), "cover_letter": cover})
    conn.commit()
    conn.close()

    msg = (f"<b>Job Hunter</b> filled {len(filled)} field(s)." +
           (f" <span style='color:#f7b955'>{len(needs)} need you (orange).</span>" if needs else "") +
           (f"<br>Cover letter: <b>{cover}</b>; not written yet." if cover else "") +
           "<br>Review everything, then click <b>Submit</b> yourself. (Click to dismiss)")
    page.evaluate(MARK_JS, [filled, needs, msg])
    page.bring_to_front()
    w.watch(job_id, page, lambda p: bool(CONFIRM.search(p.inner_text("body")[:20000])))
    return (f"{job['company']}: filled {len(filled)} field(s), {len(needs)} need you"
            + (f", cover letter {cover}" if cover else "") + ". Review in the browser and click Submit." + llm_note)
