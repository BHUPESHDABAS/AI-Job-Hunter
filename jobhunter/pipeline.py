"""Daily run: fetch → store → rule-score → dedupe → LLM-score → notify."""
import asyncio
import json
import time

import httpx

from . import companies as comp_mod
from . import config, db, llm
from .fetchers import ats as ats_mod
from .fetchers import linkedin
from . import ledger
from .scoring import dedupe_title, pay_floor_lpa, priority, score_job
from .textutil import BROWSER_UA, company_key, days_ago, title_key

STATUS_ACTIVE = ("new",)
CUT_PREFIX = "Not in this run's top"   # hide_reason for portal jobs beyond the per-run limit


class RunLog:
    def __init__(self, echo=True):
        self.lines, self.echo = [], echo

    def __call__(self, msg):
        line = f"[{time.strftime('%H:%M:%S')}] {msg}"
        self.lines.append(line)
        if self.echo:
            print(line, flush=True)


# ---------------- fetch ----------------
async def fetch_ats(client, conn, cfg, known, log):
    rows = conn.execute(
        "SELECT key, name, ats, ats_id FROM companies WHERE ats IS NOT NULL AND discovered_at IS NOT NULL").fetchall()
    sem = asyncio.Semaphore(int(cfg.get("concurrency", 6)))
    results, ok_keys = [], []

    async def one(r):
        comp = {"key": r["key"], "name": r["name"], "ats_id": r["ats_id"]}
        fn = ats_mod.FETCHERS.get(r["ats"])
        if not fn:
            return
        async with sem:
            try:
                if r["ats"] == "workday":
                    jobs = await fn(client, comp, known, terms=cfg.get("workday_search_terms"), pages=int(cfg.get("workday_pages", 3)))
                else:
                    jobs = await fn(client, comp, known)
                results.extend(jobs)
                ok_keys.append(r["key"])
                if jobs:
                    log(f"  {r['name']} ({r['ats']}): {len(jobs)} relevant")
            except Exception as e:
                log(f"  {r['name']} ({r['ats']}): failed — {type(e).__name__}: {str(e)[:120]}")

    log(f"Fetching {len(rows)} company career pages…")
    await asyncio.gather(*(one(r) for r in rows))
    return results, ok_keys


# ---------------- scoring ----------------
def rescore_all(conn, prof, s):
    idx = comp_mod.alias_index(conn)
    comps = {r["key"]: dict(r) for r in conn.execute("SELECT * FROM companies")}
    cur_key = company_key(prof.get("current_company"))
    max_age = int(s.get("filters", {}).get("max_age_days", 30))
    max_age_ats = int(s.get("filters", {}).get("max_age_days_careers_page", 90))
    # duplicate keys for applied/skipped jobs too, so a repost of something you already handled is recognised
    for r in conn.execute("SELECT id, company, company_key, title FROM jobs WHERE status NOT IN ('new','shortlisted')").fetchall():
        k = idx.get(company_key(r["company"]) or r["company_key"], company_key(r["company"]) or r["company_key"])
        conn.execute("UPDATE jobs SET dedupe_key=? WHERE id=?", (f"{k}|{dedupe_title(r['title'])}", r["id"]))
    rows = conn.execute("SELECT * FROM jobs WHERE status IN ('new','shortlisted') OR rule_score IS NULL").fetchall()
    for r in rows:
        job = dict(r)
        job["meta"] = json.loads(job["meta"]) if job.get("meta") else {}
        raw_key = company_key(job["company"]) or job["company_key"]  # recomputed so normaliser fixes apply to old rows
        ckey = idx.get(raw_key, raw_key)
        if ckey != job["company_key"]:
            conn.execute("UPDATE jobs SET company_key=? WHERE id=?", (ckey, job["id"]))
            job["company_key"] = ckey
        if ckey not in comps:
            comp_mod.ensure_company(conn, ckey, job["company"])
            comps[ckey] = {"key": ckey, "name": job["company"], "tier": None}
        res = score_job(job, comps.get(ckey), cur_key)
        hidden, reason = 0, None
        if res["reject"]:
            hidden, reason = 1, res["reject"]
        age = days_ago(job.get("posted_at"))
        limit = max_age_ats if job["source_kind"] == "ats" else max_age
        if not hidden and age is not None and age > limit:
            hidden, reason = 1, f"Stale (posted {age}d ago)"
        if not hidden and res["apply_by"] and res["apply_by"] < db.today():
            hidden, reason = 1, f"Application deadline passed ({res['apply_by']})"
        keep = job.get("hide_reason") in ("closed", "duplicate") or (job.get("hide_reason") or "").startswith(CUT_PREFIX)
        if keep and not res["reject"] and job["status"] == "new":
            hidden, reason = 1, job["hide_reason"]
        final = res["rule_score"]
        if job.get("llm_score") is not None:
            final = round(0.35 * res["rule_score"] + 0.65 * job["llm_score"], 1)
        verdict = None
        if job.get("llm"):
            try:
                verdict = json.loads(job["llm"]).get("verdict")
            except (ValueError, AttributeError):
                pass
        prio = priority(final, (comps.get(ckey) or {}).get("tier"), pay_floor_lpa(job), res["exp_min"], verdict)
        conn.execute(
            """UPDATE jobs SET rule_score=?, rule_breakdown=?, flags=?, exp_min=?, exp_max=?, loc_class=?,
                 hidden=?, hide_reason=?, final_score=?, dedupe_key=?, apply_by=?, priority=? WHERE id=?""",
            (res["rule_score"], json.dumps(res["breakdown"]), json.dumps(res["flags"]), res["exp_min"], res["exp_max"],
             res["loc_class"], hidden, reason, final, f"{ckey}|{dedupe_title(job['title'])}", res["apply_by"], prio, job["id"]))
    conn.commit()
    return len(rows)


def dedupe(conn):
    """Same company + same (normalised) title from several sources/reposts → keep one.
    Recomputed from scratch each run so stale 'duplicate' marks never hide a job forever."""
    conn.execute("UPDATE jobs SET hidden=0, hide_reason=NULL, duplicate_of=NULL WHERE hide_reason='duplicate'")
    groups = conn.execute(
        """SELECT dedupe_key FROM jobs WHERE (hidden=0 OR hide_reason='duplicate') AND dedupe_key IS NOT NULL
           GROUP BY dedupe_key HAVING COUNT(*) > 1""").fetchall()
    n = 0
    for g in groups:
        rows = conn.execute(
            """SELECT id, source_kind, status, first_seen FROM jobs WHERE dedupe_key=? AND (hidden=0 OR hide_reason='duplicate')
               ORDER BY (status != 'new') DESC, (source_kind='ats') DESC, (length(COALESCE(description,'')) > 400) DESC,
                        first_seen ASC""", (g["dedupe_key"],)).fetchall()
        keep = rows[0]["id"]
        conn.execute("UPDATE jobs SET hidden=0, hide_reason=NULL, duplicate_of=NULL WHERE id=?", (keep,))
        for r in rows[1:]:
            if r["status"] == "new":
                conn.execute("UPDATE jobs SET hidden=1, hide_reason='duplicate', duplicate_of=? WHERE id=?", (keep, r["id"]))
                n += 1
    # a company spamming many identical LinkedIn posts is a red flag
    conn.commit()
    return n


def cut_portal_jobs(conn, since: str, limits: dict, log) -> dict:
    """Keep only the best N *new* jobs per portal from this run (priority, then score); the rest stay in the
    ledger and in Filtered out with the reason, so nothing is silently lost or re-shown as new later."""
    out = {}
    for src, n in limits.items():
        rows = conn.execute(
            """SELECT id FROM jobs WHERE source=? AND status='new' AND hidden=0 AND first_seen >= ?
               ORDER BY COALESCE(priority, 3), COALESCE(final_score, 0) DESC""", (src, since)).fetchall()
        extra = [r["id"] for r in rows[n:]]
        for jid in extra:
            conn.execute("UPDATE jobs SET hidden=1, hide_reason=? WHERE id=?",
                         (f"{CUT_PREFIX} {n} ({src.title()}: weaker match than the {n} kept)", jid))
        out[src] = (min(len(rows), n), len(extra))
        if rows:
            log(f"{src.title()}: kept the top {min(len(rows), n)} new jobs this run" + (f", {len(extra)} weaker ones moved to Filtered out" if extra else ""))
    conn.commit()
    return out


# ---------------- LLM ----------------
LLM_SYSTEM = ("You evaluate job postings for one specific candidate in India. Be strict and realistic about "
              "experience requirements, role fit and company stability. Write every reason addressed to the "
              "candidate in second person ('you', 'your') — never use he/she/his/her. Output only valid JSON, no prose.")

LLM_TEMPLATE = """CANDIDATE
{summary}
Experience: ~{yrs} yrs full-time + ~{intern} months internships. Current CTC {ctc} LPA ({fixed} fixed).
Soft salary targets: >= {ncr} LPA base in Delhi NCR, >= {blr} LPA in Bengaluru/Mumbai/Pune/Hyderabad (also target cities). Other cities are not targets.
Preferences: {stability} Well-funded or well-paying startups are welcome: do NOT mark "skip" just because a company is a startup; judge role fit and pay.

JOBS
{jobs}

For EACH job return an object:
{{"id": "<same id>",
 "fit": 0-100,            // realistic chance of being shortlisted AND match with target roles (Full Stack / AI Engineer / Software Engineer)
 "verdict": "apply" | "maybe" | "skip",
 "why": ["<=2 short reasons the candidate fits"],
 "gaps": ["<=2 short gaps or risks"],
 "exp_required": "e.g. 1-3 yrs" or null,
 "company_tier": 1 | 2 | 3 | null,   // 1 = listed / large MNC or GCC / profitable large; 2 = well-funded late-stage or established mid-size; 3 = early-stage, small, distressed, or a staffing agency; null = unknown
 "company_note": "<=12 words on what the company is",
 "est_base_lpa": "e.g. 12-18" or null,   // rough base-pay estimate in INR LPA for this role at this company for ~2 yrs experience
 "legit_concerns": []                  // fake-posting / scam / agency signals; empty if none
}}
Return a JSON array with one object per job, nothing else."""


def llm_score(conn, prof, s, log):
    lc = s.get("llm", {})
    if not lc.get("enabled", True):
        return 0
    budget = float(lc.get("daily_budget_usd_equiv", 1.0))
    already = conn.execute("SELECT COUNT(*) n FROM jobs WHERE substr(llm_at,1,10)=?", (db.today(),)).fetchone()["n"]
    cap = max(0, int(lc.get("max_jobs_per_day", 60)) - already)
    rows = conn.execute(
        """SELECT * FROM jobs WHERE hidden=0 AND llm_score IS NULL AND status='new' AND rule_score >= ?
           AND description IS NOT NULL AND length(description) > 200
           ORDER BY rule_score DESC LIMIT ?""", (lc.get("min_rule_score", 45), cap)).fetchall()
    if not rows:
        log("LLM: nothing new to score")
        return 0
    log(f"LLM: scoring {len(rows)} jobs with Claude ({lc.get('model', 'haiku')})…")
    comp = prof.get("compensation", {})
    exp = prof.get("experience", {})
    bs = int(lc.get("batch_size", 8))
    done = 0
    for i in range(0, len(rows), bs):
        batch = rows[i:i + bs]
        jobs_payload = [{"id": r["id"], "title": r["title"], "company": r["company"], "location": r["location"],
                         "posted": r["posted_at"], "salary": r["salary_text"],
                         "description": (r["description"] or "")[:3000]} for r in batch]
        prompt = LLM_TEMPLATE.format(
            summary=prof.get("summary_for_llm", "").strip(), yrs=exp.get("full_time_years"), intern=exp.get("internship_months"),
            ctc=comp.get("current_ctc_lpa"), fixed=comp.get("current_fixed_lpa"), ncr=comp.get("target_base_lpa_ncr"),
            blr=comp.get("target_base_lpa_blr_mum"), stability=prof.get("preferences", {}).get("stability", ""),
            jobs=json.dumps(jobs_payload, ensure_ascii=False))
        try:
            text = llm.call(conn, prompt, system=LLM_SYSTEM, model=lc.get("model", "haiku"), purpose="score",
                            budget=budget, claude_bin=lc.get("claude_bin", "auto"))
            results = llm.extract_json(text)
        except llm.BudgetExceeded as e:
            log(f"LLM: {e} — stopping. You've been notified.")
            break
        except (llm.LLMError, ValueError) as e:
            log(f"LLM: batch failed — {e}")
            continue
        by_id = {r["id"]: r for r in batch}
        for res in results if isinstance(results, list) else []:
            r = by_id.get(res.get("id"))
            if not r:
                continue
            fit = max(0, min(100, float(res.get("fit") or 0)))
            final = round(0.35 * (r["rule_score"] or 0) + 0.65 * fit, 1)
            conn.execute("UPDATE jobs SET llm_score=?, llm=?, llm_at=?, final_score=? WHERE id=?",
                         (fit, json.dumps(res, ensure_ascii=False), db.now_iso(), final, r["id"]))
            tier = res.get("company_tier")
            if tier in (1, 2, 3):
                conn.execute(
                    """UPDATE companies SET tier=?, tier_source='llm', note=COALESCE(?, note), salary_band=COALESCE(?, salary_band)
                       WHERE key=? AND (curated=0 OR curated IS NULL) AND (tier IS NULL OR tier_source='llm')""",
                    (tier, res.get("company_note"), res.get("est_base_lpa"), r["company_key"]))
            else:
                conn.execute("UPDATE companies SET salary_band=COALESCE(salary_band, ?), note=COALESCE(note, ?) WHERE key=?",
                             (res.get("est_base_lpa"), res.get("company_note"), r["company_key"]))
            done += 1
        conn.commit()
    st = llm.budget_status(conn, budget)
    log(f"LLM: scored {done} jobs · today's usage ${st['spent']:.3f} of ${budget:.2f} budget ({st['pct']}%)")
    return done


# ---------------- main ----------------
async def _run(log, use_ats=True, use_linkedin=True, use_llm=True, use_portals=True):
    s = config.settings()
    prof = config.profile()
    db.init()
    conn = db.connect()
    comp_mod.sync_curated(conn)
    started = db.now_iso()
    run_id = conn.execute("INSERT INTO runs(started, status) VALUES(?, 'running')", (started,)).lastrowid
    conn.commit()
    stats = {}
    try:
        pending = conn.execute("SELECT COUNT(*) n FROM companies WHERE curated=1 AND discover_tried_at IS NULL").fetchone()["n"]
        if use_ats and pending:
            log(f"Discovering careers pages for {pending} new/changed companies in companies.yaml…")
            await comp_mod.discover(log=log)

        known = {r["id"] for r in conn.execute("SELECT id FROM jobs WHERE description IS NOT NULL AND length(description) > 200")}
        all_jobs, ok_keys = [], []
        async with httpx.AsyncClient(timeout=30, headers={"User-Agent": BROWSER_UA}, follow_redirects=True) as client:
            if use_ats and s.get("ats", {}).get("enabled", True):
                jobs, ok_keys = await fetch_ats(client, conn, s.get("ats", {}), known, log)
                stats["ats_jobs"] = len(jobs)
                all_jobs += jobs
            if use_linkedin and s.get("linkedin", {}).get("enabled", True):
                log("Searching LinkedIn (logged out, polite pacing — this takes a while)…")
                backfill = [dict(r) for r in conn.execute(
                    """SELECT id, ext_id, source, source_kind, company, company_key, title, location, url, posted_at
                       FROM jobs WHERE source='linkedin' AND hidden=0 AND status IN ('new','shortlisted')
                       AND (description IS NULL OR length(description) < 200) ORDER BY rule_score DESC LIMIT 200""")]
                jobs, cursor = await linkedin.fetch(client, s["linkedin"], known, log,
                                                    cursor=db.kv_get(conn, "linkedin_cursor", 0), backfill=backfill)
                db.kv_set(conn, "linkedin_cursor", cursor)
                stats["linkedin_jobs"] = len(jobs)
                all_jobs += jobs

        if use_portals and (s.get("portals") or {}).get("enabled", True):
            from . import portals
            log("Logged-in portals (Naukri, LinkedIn) in the Job Hunter browser — human pacing…")
            pj = await asyncio.to_thread(portals.collect_blocking, known, log)
            stats["portal_jobs"] = len(pj)
            all_jobs += pj

        new = 0
        seen_at = db.now_iso()
        for j in all_jobs:
            if db.upsert_job(conn, j, seen_at):
                new += 1
        if ok_keys:  # postings that vanished from a careers page we fetched successfully → closed
            q = ",".join("?" * len(ok_keys))
            conn.execute(f"""UPDATE jobs SET hidden=1, hide_reason='closed' WHERE source_kind='ats' AND status='new'
                             AND company_key IN ({q}) AND last_seen < ?""", (*ok_keys, started))
        conn.commit()
        stats["new_jobs"] = new
        log(f"Stored {len(all_jobs)} jobs ({new} new)")

        rescore_all(conn, prof, s)
        stats["duplicates_hidden"] = dedupe(conn)
        pc = s.get("portals") or {}
        limits = {src: int((pc.get(src) or {}).get("max_new_per_run", 50)) for src in ("naukri", "linkedin")}
        for src, (kept, cut) in cut_portal_jobs(conn, seen_at, limits, log).items():
            stats[f"{src}_kept"] = kept
            if cut:
                stats[f"{src}_below_top"] = cut
        if (s.get("careers_match") or {}).get("enabled", True):
            from .careers_match import match_portal_jobs
            log("Looking for LinkedIn/Naukri jobs on the companies' own careers pages…")
            cm = await match_portal_jobs(conn, log, max_jobs=int((s.get("careers_match") or {}).get("max_jobs_per_run", 60)), max_discover=int((s.get("careers_match") or {}).get("max_discover_per_run", 30)))
            stats["found_on_careers_page"] = cm.get("on_careers_page", 0) + cm.get("direct_link", 0)
            rescore_all(conn, prof, s)
            dedupe(conn)
        if use_llm:
            stats["llm_scored"] = llm_score(conn, prof, s, log)
            rescore_all(conn, prof, s)  # pick up LLM company tiers

        stats["visible_new"] = conn.execute("SELECT COUNT(*) n FROM jobs WHERE hidden=0 AND status='new'").fetchone()["n"]
        stats["top_priority_new"] = conn.execute(
            "SELECT COUNT(*) n FROM jobs WHERE hidden=0 AND status='new' AND priority=1 AND first_seen >= ?", (started,)).fetchone()["n"]
        stats["ledger_rows"] = ledger.export(conn)
        stats["strong_matches"] = conn.execute(
            "SELECT COUNT(*) n FROM jobs WHERE hidden=0 AND status='new' AND final_score >= 65 AND first_seen >= ?",
            (started,)).fetchone()["n"]
        conn.execute("UPDATE runs SET finished=?, status='ok', stats=?, log=? WHERE id=?",
                     (db.now_iso(), json.dumps(stats), "\n".join(log.lines), run_id))
        conn.commit()
        log(f"Done: {stats}")
        llm.notify("Job Hunter", f"{stats['strong_matches']} new strong matches · {stats['visible_new']} jobs to review")
    except Exception as e:
        log(f"Run failed: {type(e).__name__}: {e}")
        conn.execute("UPDATE runs SET finished=?, status='failed', stats=?, log=? WHERE id=?",
                     (db.now_iso(), json.dumps(stats), "\n".join(log.lines), run_id))
        conn.commit()
        raise
    finally:
        conn.close()
    return stats


def run(echo=True, **kw):
    log = kw.pop("log", None) or RunLog(echo=echo)
    return asyncio.run(_run(log, **kw))
