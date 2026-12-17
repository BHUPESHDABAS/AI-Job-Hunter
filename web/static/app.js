"use strict";

const STATUS_LABEL = {
  new: "New", shortlisted: "Shortlisted", applied: "Applied", recruiter_call: "Recruiter call",
  interviewing: "Interviewing", offer: "Offer", rejected: "Rejected", skipped: "Skipped",
};
const LOC_LABEL = {
  ncr: "Delhi NCR", remote_india: "Remote · India", india_any: "India", metro_high: "BLR/Mumbai/Pune/Hyd",
  india_other: "Other India", remote_unclear: "Remote (unclear)", abroad: "Abroad",
};
const state = { tab: "today", timer: null };

const $ = (s) => document.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const api = async (path, opts = {}) => {
  const r = await fetch(path, { headers: { "Content-Type": "application/json" }, ...opts });
  if (!r.ok) throw new Error((await r.text()) || r.statusText);
  return r.json();
};
const post = (path, body) => api(path, { method: "POST", body: JSON.stringify(body || {}) });

function ago(iso) {
  if (!iso) return "date unknown";
  const d = Math.floor((Date.now() - new Date(iso).getTime()) / 86400000);
  return d <= 0 ? "today" : d === 1 ? "1d ago" : `${d}d ago`;
}
function scoreClass(s) { return s >= 75 ? "s5" : s >= 65 ? "s4" : s >= 50 ? "s3" : s >= 35 ? "s2" : "s1"; }
function statusChip(st) { return `<span class="chip st-${esc(st)}">${STATUS_LABEL[st] || esc(st)}</span>`; }
function locChip(l) { return `<span class="chip loc-${esc(l || "none")}">${LOC_LABEL[l] || "?"}</span>`; }
function tierChip(t, src) {
  if (!t) return `<span class="chip" title="Stability unknown">Tier ?</span>`;
  const label = { 1: "Tier 1 · stable", 2: "Tier 2", 3: "Tier 3 · risky" }[t];
  return `<span class="chip t${t}" title="Source: ${esc(src || "")}">${label}</span>`;
}
// company check (operator_tools/company_check.py): size + AmbitionBox/Glassdoor rating, plus DTU alumni and applicants
function companyChip(j) {
  let out = "";
  if (j.gate) {
    const size = j.li_size ? j.li_size.replace(" employees", "") : "";
    const rating = j.ab_rating != null ? `AB ${j.ab_rating}` : j.gd_rating != null ? `GD ${j.gd_rating}` : "";
    const label = ({ pass: "✓ Company", maybe: "~ Company", fail: "✗ Company", unknown: "? Company" }[j.gate] || j.gate)
      + (j.gate_score != null ? ` ${Math.round(j.gate_score)}` : "");
    out += `<span class="chip gate-${esc(j.gate)}" title="${esc(j.gate_why || "")}">${label}${size ? " · " + esc(size) : ""}${rating ? " · " + esc(rating) : ""}</span>`;
  }
  if (j.li_dtu) out += `<span class="chip ref" title="Employees who attended DTU: referral leads">DTU alumni ${j.li_dtu}</span>`;
  if (j.applicants != null) out += `<span class="chip ${j.applicants > 100 ? "t3" : "ver"}" title="Applicants when last checked">${j.applicants > 100 ? "100+" : j.applicants} applicants</span>`;
  return out;
}
function deadlineChip(d) {
  if (!d) return "";
  const days = Math.floor((new Date(d + "T23:59:59") - Date.now()) / 86400000);
  if (days < 0) return `<span class="chip deadline past">Deadline passed</span>`;
  const when = new Date(d + "T00:00:00").toLocaleDateString(undefined, { day: "numeric", month: "short" });
  const left = days === 0 ? "today" : days === 1 ? "tomorrow" : `in ${days} days`;
  return `<span class="chip deadline" title="Last date to apply">⏰ Apply by ${when} · ${left}</span>`;
}
function flagChip(f) {
  const good = ["Under 10 applicants", "In your network", "Profile match", "Top applicant"].includes(f) || /^\d+ applicants$/.test(f);
  const cls = good ? "good" : f === "Cover letter required" ? "cover-req" : f === "Cover letter optional" ? "cover-opt" : "flag";
  return `<span class="chip ${cls}">${esc(f)}</span>`;
}
function isRecent(iso) { return iso && Date.now() - new Date(iso).getTime() < 36 * 3600 * 1000; }

// ---------- header ----------
async function loadSummary() {
  const s = await api("/api/summary");
  const c = s.counts || {};
  const ab = s.applied_by_source || {};
  const tiles = [
    ["review", "Pending to apply", c.pending || 0, "all", "Not applied yet, passed the filters"],
    ["top", "Top priority", c.top_priority || 0, "all", "Stable (tier 1/2) or well-paying company and matches your profile"],
    ["short", "Needs you", c.needs_you || 0, "all", "Shortlisted: blocked on a login, OTP or your decision"],
    ["applied", "Applied", c.applied_unique || 0, "applied",
      `${c.applied_today || 0} today · ${c.applied_week || 0} this week · Naukri ${ab.naukri || 0} · LinkedIn ${ab.linkedin || 0} · Careers ${ab.careers || 0}`],
    ["interview", "Interviews", (c.recruiter_call || 0) + (c.interviewing || 0), "pipeline", ""],
    ["offer", "Offers", c.offer || 0, "pipeline", ""],
    ["hidden", "Filtered out", c.filtered || 0, "hidden", "Not applied: removed by filters or skipped after review"],
  ];
  $("#stats").innerHTML = tiles.map(([k, l, n, tab, sub]) =>
    `<div class="stat stat-${k}" data-goto="${tab}" title="${esc(sub)}"><div class="l">${l}</div><div class="n">${n}</div>${
      k === "applied" ? `<div class="sub">${c.applied_today || 0} today · ${c.applied_week || 0} this week</div>` : ""}</div>`).join("");
  const bs = s.by_source || {};
  const setTc = (id, n) => { const el = $(id); if (el) el.textContent = n ? n : ""; };
  setTc("#tc-today", c.today); setTc("#tc-all", c.pending); setTc("#tc-careers", bs.careers); setTc("#tc-linkedin", bs.linkedin);
  setTc("#tc-naukri", bs.naukri); setTc("#tc-applied", c.applied_unique); setTc("#tc-hidden", c.filtered);
  if (s.me && s.me.name) {
    $("#meName").textContent = s.me.name;
    $("#meTitle").textContent = s.me.title || "";
    $("#meInitials").textContent = s.me.name.split(/\s+/).map((w) => w[0]).slice(0, 2).join("").toUpperCase();
  }
  const b = s.budget;
  const el = $("#budget");
  el.textContent = `Claude today: $${b.spent.toFixed(2)} / $${b.budget.toFixed(2)} (${b.pct}%)`;
  el.className = "budget small" + (b.hit ? " bad" : b.pct >= 80 ? " warn" : "");
  const banner = $("#banner");
  if (b.hit) {
    banner.textContent = `Daily Claude budget reached ($${b.spent.toFixed(2)} of $${b.budget.toFixed(2)}). AI scoring is paused until tomorrow — raise llm.daily_budget_usd_equiv in config/settings.yaml if you want more.`;
    banner.classList.remove("hidden");
  } else banner.classList.add("hidden");
  const lr = s.last_run;
  $("#lastRun").textContent = s.running ? "Run in progress…" : lr ? `Last run ${ago(lr.finished || lr.started)} · ${lr.status}` : "No runs yet";
  $("#runFull").disabled = $("#runQuick").disabled = s.running;
  if (s.running && !state.timer) pollRun();
}

async function startRun(full) {
  try {
    await post("/api/run", { ats: true, linkedin: full, llm: true, portals: full });
    switchTab("runs");
    pollRun();
  } catch (e) { alert(e.message); }
}
function pollRun() {
  clearInterval(state.timer);
  state.timer = setInterval(async () => {
    const st = await api("/api/run/status");
    const box = $("#liveLog");
    if (box) { box.textContent = st.log.join("\n"); box.scrollTop = box.scrollHeight; }
    if (!st.running) {
      clearInterval(state.timer); state.timer = null;
      loadSummary(); if (state.tab === "runs") loadRuns();
    }
  }, 2000);
  loadSummary();
}

// ---------- tabs ----------
const SOURCE_TABS = { careers: "ats", linkedin: "linkedin", naukri: "naukri" };
const JOB_TABS = ["today", "all", "careers", "linkedin", "naukri", "applied", "hidden"];
const PAGE_HEAD = {
  today: ["Today's Matches", "Pending jobs discovered today: top priority first, then apply-by date, then best match"],
  all: ["All Pending Jobs", "Every job you haven't applied to yet, from all sources. Applied jobs move to the Applied tab"],
  careers: ["Careers Pages", "Pending jobs from companies' own careers pages: fewest competing applicants"],
  linkedin: ["LinkedIn", "Pending LinkedIn jobs, including LinkedIn's own matches for your profile"],
  naukri: ["Naukri", "Pending Naukri jobs, including Naukri's recommended jobs for your profile"],
  applied: ["Applied", "Every application you've submitted, newest first"],
  pipeline: ["Pipeline", "Your applications, stage by stage"],
  companies: ["Companies", "Stability tiers and careers-page sources"],
  runs: ["Runs & Usage", "Fetch history and Claude usage against your daily cap"],
  hidden: ["Filtered Out", "Jobs the latest run's filters removed, or that were skipped after review since that run, with the reason (cleared on every Run)"],
};
const PENDING_STATUSES = { new: "New", shortlisted: "Shortlisted (needs you)" };
const APPLIED_STATUSES = { applied: "Applied", recruiter_call: "Recruiter call", interviewing: "Interviewing", offer: "Offer", rejected: "Rejected" };
function switchTab(tab) {
  state.tab = tab;
  $("#pageTitle").textContent = PAGE_HEAD[tab][0];
  $("#pageSub").textContent = PAGE_HEAD[tab][1];
  document.querySelectorAll("#tabs button").forEach((b) => b.classList.toggle("active", b.dataset.tab === tab));
  const isJobs = JOB_TABS.includes(tab);
  $("#fsrc").classList.toggle("hidden", SOURCE_TABS[tab] !== undefined);
  $("#view-jobs").classList.toggle("hidden", !isJobs);
  $("#view-pipeline").classList.toggle("hidden", tab !== "pipeline");
  $("#view-companies").classList.toggle("hidden", tab !== "companies");
  $("#view-runs").classList.toggle("hidden", tab !== "runs");
  const statusOpts = tab === "applied" ? APPLIED_STATUSES : PENDING_STATUSES;
  $("#fstatus").innerHTML = `<option value="">Any status</option>` + Object.entries(statusOpts).map(([k, v]) => `<option value="${k}">${v}</option>`).join("");
  document.querySelectorAll(".only-all").forEach((e) => e.classList.toggle("hidden", !(tab === "all" || tab === "applied" || SOURCE_TABS[tab])));
  document.querySelectorAll(".only-hidden").forEach((e) => e.classList.toggle("hidden", tab !== "hidden"));
  document.querySelectorAll(".not-applied").forEach((e) => e.classList.toggle("hidden", tab === "applied" || tab === "hidden"));
  $("#reasonBar").classList.toggle("hidden", tab !== "hidden" && tab !== "applied");
  if (tab !== "hidden") $("#freason").value = "";
  if (isJobs) loadJobs();
  if (tab === "pipeline") loadBoard();
  if (tab === "companies") loadCompanies();
  if (tab === "runs") loadRuns();
}

// ---------- jobs list ----------
let jobsReq = 0;
async function loadJobs() {
  const my = ++jobsReq;
  const srcTab = SOURCE_TABS[state.tab];
  const view = srcTab ? "pending" : state.tab === "all" ? "pending" : state.tab;
  const p = new URLSearchParams({
    view, q: $("#fq").value, loc: $("#floc").value, tier: $("#ftier").value,
    source: srcTab || $("#fsrc").value, min_score: $("#fmin").value || 0,
    status: (state.tab === "all" || state.tab === "applied" || srcTab) ? $("#fstatus").value : "",
    posted: $("#fposted").value, sort: $("#fsort").value, reason: state.tab === "hidden" ? $("#freason").value : "",
  });
  const [d] = await Promise.all([api("/api/jobs?" + p), state.tab === "hidden" ? loadReasons() : state.tab === "applied" ? loadAppliedBar() : null]);
  if (my !== jobsReq) return;
  const hint = {
    today: "Discovered today and not applied yet. Older pending jobs are in All pending and the source tabs.",
    hidden: "Not applied. Click a reason above to see only those; Restore puts a job back in your pending list.",
    applied: "Newest first. Change a job's stage (recruiter call, interview, offer, rejected) from its details.",
  }[state.tab] || "Top priority first (stable or well-paying company that matches you), then apply-by date, then best match.";
  $("#jobsMeta").textContent = `${d.total} jobs · ${hint}`;
  $("#jobsList").innerHTML = d.jobs.length ? d.jobs.map(rowHtml).join("") :
    `<div class="card muted">${state.tab === "applied" ? "No applications yet." : "Nothing here. Click <b>Run now</b> to fetch jobs."}</div>`;
}
async function loadReasons() {
  const src = SOURCE_TABS[state.tab] || $("#fsrc").value;
  const rs = await api("/api/filtered/reasons" + (src ? `?source=${src}` : ""));
  const cur = $("#freason").value;
  $("#freason").innerHTML = `<option value="">Any reason</option>` + rs.map((r) => `<option value="${esc(r.reason)}" ${r.reason === cur ? "selected" : ""}>${esc(r.reason)} (${r.n})</option>`).join("");
  $("#reasonBar").innerHTML = rs.map((r) => `<button class="rchip ${r.reason === cur ? "on" : ""}" data-reason="${esc(r.reason)}">${esc(r.reason)} <b>${r.n}</b></button>`).join("");
}
async function loadAppliedBar() {
  const s = await api("/api/summary");
  const c = s.counts || {}, ab = s.applied_by_source || {};
  $("#reasonBar").innerHTML = [
    ["Total applications", c.applied_unique], ["Today", c.applied_today], ["This week", c.applied_week],
    ["Naukri", ab.naukri], ["LinkedIn", ab.linkedin], ["Careers pages", ab.careers],
    ["Interviews", (c.recruiter_call || 0) + (c.interviewing || 0)], ["Offers", c.offer],
  ].map(([l, n]) => `<span class="rchip static">${l} <b>${n || 0}</b></span>`).join("") +
    `<a class="rchip" href="/api/ledger.csv" title="Every job ever considered and what happened to it">⬇ Job ledger (CSV)</a>`;
}

function rowHtml(j) {
  const s = Math.round(j.final_score ?? 0);
  const flags = (j.flags || []).filter((f) => f !== "No description yet");
  const srcName = { linkedin: "LinkedIn", naukri: "Naukri" }[j.source] || j.source;
  const src = j.source_kind === "ats" ? `<span class="chip ver" title="Posted on the company's own careers page">✓ Careers page</span>` :
    `<span class="chip li">${esc(srcName)}</span>` +
    (j.cm_id ? `<span class="chip ver" title="Same role found on the company's careers page: apply there">✓ Also on careers page</span>` :
     j.cm_direct ? `<span class="chip ver" title="Applies on the company's own site">Company-site apply</span>` : "");
  const sub = [esc(j.location || ""), `posted ${ago(j.posted_at)}`].filter(Boolean).join(" · ");
  const note = (j.notes || "").trim().split("\n");
  const why = state.tab === "hidden" ? `<div class="why muted"><b>${esc(j.reason_cat)}</b> · ${esc(filteredDetail(j, note))}</div>` :
    state.tab === "applied" ? `<div class="why muted">${statusChip(j.status)} ${j.status === "applied" ? "Applied" : "Updated"} ${esc(fmtDate(j.status_at))} via ${esc(viaLabel(j))}</div>` :
    j.status === "shortlisted" && note[note.length - 1] ? `<div class="why needs">Needs you: ${esc(note[note.length - 1].replace(/^FINISH LATER:\s*/, ""))}</div>` :
    j.why ? `<div class="why">${j.verdict ? `<span class="verdict v-${esc(j.verdict)}">${esc(j.verdict)}</span>` : ""}${esc(j.why)}</div>` : "";
  const quick = state.tab === "hidden" ? `<button class="btn sm" data-act="shortlisted" data-id="${esc(j.id)}" title="Put back in your pending list">Restore</button>` :
    state.tab === "applied" ? "" :
    j.status === "new" ? `
      <button class="btn sm" data-act="shortlisted" data-id="${esc(j.id)}" title="Shortlist">★ Shortlist</button>
      <button class="btn sm" data-act="applied" data-id="${esc(j.id)}" title="I applied to this">Applied</button>
      <button class="btn sm" data-act="skipped" data-id="${esc(j.id)}" title="Not interested">Skip</button>` :
    `${statusChip(j.status)}<button class="btn sm" data-act="applied" data-id="${esc(j.id)}">Applied</button>`;
  return `<div class="row ${scoreClass(s)}" data-open="${esc(j.id)}">
    <div class="score ${scoreClass(s)}" title="Match score (rules${j.llm_score != null ? " + Claude" : ""})">${s}</div>
    <div>
      <div class="company">${esc(j.company)}${isRecent(j.first_seen) && j.status === "new" ? ' <span class="chip new">new</span>' : ""}</div>
      <div class="title">${esc(j.title)}</div>
      <div class="sub">${sub}</div>
      <div class="chips">${prioChip(j)}${deadlineChip(j.apply_by)}${tierChip(j.tier, j.tier_source)}${companyChip(j)}${locChip(j.loc_class)}${src}
        ${j.est_base || j.company_band ? `<span class="chip pay" title="Rough base-pay estimate (Claude)">₹ ~${esc(j.est_base || j.company_band)} LPA</span>` : ""}
        ${flags.map(flagChip).join("")}</div>
      ${why}
    </div>
    <div class="actions">${quick}</div>
  </div>`;
}

function prioChip(j) {
  if (state.tab === "applied" || state.tab === "hidden" || !j.priority) return "";
  return j.priority === 1 ? `<span class="chip prio1" title="Stable (tier 1/2) or well-paying company, and it matches your experience and skills">★ Top priority</span>` :
    j.priority === 2 ? `<span class="chip prio2" title="Matches you; smaller or unrated company with no pay signal">Good match</span>` : "";
}
function fmtDate(iso) { return iso ? new Date(iso).toLocaleDateString(undefined, { day: "numeric", month: "short" }) : ""; }
function viaLabel(j) {
  if (j.source_kind === "ats") return `${j.company}'s careers page`;
  return { naukri: "Naukri", linkedin: "LinkedIn" }[j.source] || j.source;
}
function filteredDetail(j, note) {
  if (j.status === "skipped") return note.find((l) => /CLOSED/.test(l)) || note[0] || "Skipped";
  if (j.hide_reason === "duplicate")
    return j.dup_status && j.dup_status !== "new" ? `Same job as one already ${STATUS_LABEL[j.dup_status] ? STATUS_LABEL[j.dup_status].toLowerCase() : j.dup_status} (repost / other source)` : "Same job listed elsewhere: the other copy is in your list";
  return j.hide_reason || "";
}

document.addEventListener("click", async (e) => {
  const go = e.target.closest("[data-goto]");
  if (go) { switchTab(go.dataset.goto); return; }
  const rc = e.target.closest("[data-reason]");
  if (rc) { $("#freason").value = rc.classList.contains("on") ? "" : rc.dataset.reason; loadJobs(); return; }
  const act = e.target.closest("[data-act]");
  if (act) {
    e.stopPropagation();
    await post(`/api/jobs/${encodeURIComponent(act.dataset.id)}/status`, { status: act.dataset.act });
    refreshCurrent(); loadSummary();
    return;
  }
  const open = e.target.closest("[data-open]");
  if (open) openJob(open.dataset.open);
});

function refreshCurrent() {
  if (JOB_TABS.includes(state.tab)) loadJobs();
  else if (state.tab === "pipeline") loadBoard();
}

// ---------- drawer ----------
async function openJob(id) {
  const j = await api(`/api/jobs/${encodeURIComponent(id)}/detail`);
  const L = j.llm || {};
  const bd = (j.rule_breakdown || []).map(([l, p]) =>
    `<div>${esc(l)}</div><div class="${p < 0 ? "neg" : "pos"}">${p > 0 ? "+" : ""}${p}</div>`).join("");
  const statusOpts = Object.entries(STATUS_LABEL).map(([k, v]) => `<option value="${k}" ${k === j.status ? "selected" : ""}>${v}</option>`).join("");
  const list = (a) => (a && a.length ? `<ul>${a.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>` : `<span class="muted">—</span>`);
  const meta = j.meta || {};
  $("#drawerBody").innerHTML = `
    <button class="btn sm close" id="closeDrawer">Close</button>
    <div class="drawer-head ${scoreClass(j.final_score || 0)}">
    <div class="eyebrow">${esc(j.company)}</div>
    <h2>${esc(j.title)}</h2>
    <div class="muted">${esc(j.location || "")} · posted ${ago(j.posted_at)} · score <b>${Math.round(j.final_score || 0)}</b></div>
    ${j.apply_by ? `<div style="margin-top:8px">${deadlineChip(j.apply_by)}</div>` : ""}
    <div class="chips">${tierChip(j.tier, j.tier_source)}
      ${locChip(j.loc_class)}
      ${j.source_kind === "ats" ? '<span class="chip ver">✓ Company careers page</span>' : `<span class="chip li">${j.source === "naukri" ? "Naukri" : "LinkedIn"}</span>`}
      ${meta.easy_apply === true && j.source === "linkedin" ? '<span class="chip">Easy Apply</span>' : ""}
      ${meta.applicants ? `<span class="chip">${esc(meta.applicants)}</span>` : ""}
      ${j.hidden ? `<span class="chip flag">Hidden: ${esc(j.hide_reason)}</span>` : ""}</div>
    </div>

    <div class="actions">
      ${applyButtons(j)}
      <button class="btn" data-set="shortlisted">★ Shortlist</button>
      <button class="btn" data-set="applied">Mark applied</button>
      <button class="btn" data-set="skipped">Skip</button>
      <select id="statusSel" class="inline">${statusOpts}</select>
    </div>
    <div class="note-soon">${applyHint(j)}</div>

    <div class="card">
      <h3>Claude's assessment ${L.fit != null ? `· fit ${Math.round(L.fit)}/100` : ""}</h3>
      ${L.fit == null ? `<span class="muted">Not scored by Claude yet (rule score ${Math.round(j.rule_score || 0)}).</span>` : `
      <div class="kv">
        <div>Verdict</div><div><b>${esc(L.verdict || "—")}</b></div>
        <div>Why you fit</div><div>${list(L.why)}</div>
        <div>Gaps / risks</div><div>${list(L.gaps)}</div>
        <div>Experience asked</div><div>${esc(L.exp_required || (j.exp_min != null ? j.exp_min + "+ yrs" : "—"))}</div>
        <div>Est. base pay</div><div>${esc(L.est_base_lpa ? L.est_base_lpa + " LPA (rough)" : "—")}</div>
        <div>Company</div><div>${esc(L.company_note || j.company_note || "—")}</div>
        <div>Legit concerns</div><div>${list(L.legit_concerns)}</div>
      </div>`}
    </div>

    <div class="card"><h3>Score breakdown · rules ${Math.round(j.rule_score || 0)} → final ${Math.round(j.final_score || 0)}</h3>
      <div class="breakdown">${bd}</div>
      ${(j.flags || []).length ? `<div style="margin-top:8px">${j.flags.map(flagChip).join("")}</div>` : ""}
    </div>

    <div class="card"><h3>Notes</h3>
      <textarea id="notes" placeholder="Recruiter name, referral, salary discussed…">${esc(j.notes || "")}</textarea>
      <div style="margin-top:6px"><button class="btn sm" id="saveNotes">Save notes</button> <span id="notesSaved" class="muted small"></span></div>
    </div>

    <div class="card"><h3>Job description</h3><div class="desc">${esc(j.description || "Description not fetched yet.")}</div></div>

    ${j.events && j.events.length ? `<div class="card"><h3>History</h3>${j.events.map((e) =>
      `<div class="small"><span class="muted">${esc(new Date(e.ts).toLocaleString())}</span> — ${esc(e.type)} ${esc(e.data ? JSON.parse(e.data).status || "" : "")}</div>`).join("")}</div>` : ""}
  `;
  $("#drawer").classList.remove("hidden");
  $("#scrim").classList.remove("hidden");
  $("#closeDrawer").onclick = closeDrawer;
  const setStatus = async (st) => {
    await post(`/api/jobs/${encodeURIComponent(id)}/status`, { status: st });
    refreshCurrent(); loadSummary(); openJob(id);
  };
  document.querySelectorAll("#drawerBody [data-set]").forEach((b) => (b.onclick = () => setStatus(b.dataset.set)));
  const fillBtn = $("#fillBtn");
  if (fillBtn) fillBtn.onclick = () => runBrowserTask(`/api/jobs/${encodeURIComponent(id)}/fill`, fillBtn, "Opening the application in the Job Hunter browser…", id);
  const nkBtn = $("#naukriBtn");
  if (nkBtn) nkBtn.onclick = () => runBrowserTask(`/api/jobs/${encodeURIComponent(id)}/naukri_apply`, nkBtn, "Applying on Naukri…", id);
  $("#statusSel").onchange = (e) => setStatus(e.target.value);
  $("#saveNotes").onclick = async () => {
    await post(`/api/jobs/${encodeURIComponent(id)}/notes`, { notes: $("#notes").value });
    $("#notesSaved").textContent = "Saved";
  };
}
const FILLABLE = ["greenhouse", "lever", "ashby", "smartrecruiters", "keka", "zoho", "workable", "recruitee", "external"];
function applyButtons(j) {
  const open = (label, primary) => `<a class="btn ${primary ? "primary" : ""}" href="${esc(j.apply_url || j.url)}" target="_blank" rel="noopener">${label}</a>`;
  const m = j.meta || {};
  const ext = m.external_apply;
  const portalLink = `<a class="btn" href="${esc(j.url)}" target="_blank" rel="noopener">Open on ${j.source === "naukri" ? "Naukri" : "LinkedIn"} ↗</a>`;
  if (FILLABLE.includes(j.source) || (j.source === "naukri" && ext)) return `<button class="btn primary" id="fillBtn">Fill &amp; Review</button>${open("Open posting ↗")}`;
  if (["linkedin", "naukri"].includes(j.source)) {
    if (m.careers_match) return `<button class="btn primary" data-open="${esc(m.careers_match.job_id)}">Apply on careers page</button>${j.source === "naukri" ? '<button class="btn" id="naukriBtn">Apply on Naukri</button>' : ""}${portalLink}`;
    if (m.careers_direct) return `<button class="btn primary" id="fillBtn">Fill &amp; Review on company site</button>${j.source === "naukri" ? '<button class="btn" id="naukriBtn">Apply on Naukri</button>' : ""}${portalLink}`;
    const search = m.careers_search ? `<a class="btn" href="${esc(m.careers_search)}" target="_blank" rel="noopener">Find on careers page ↗</a>` : "";
    if (j.source === "naukri") return `<button class="btn primary" id="naukriBtn">Apply on Naukri</button>${search}${portalLink}`;
    return `${search}<a class="btn primary" href="${esc(j.url)}" target="_blank" rel="noopener">Open on LinkedIn ↗</a>`;
  }
  if (j.source === "instahyre") return open("Open on Instahyre ↗", true);
  return open("Open posting ↗", true);
}
function applyHint(j) {
  const m = j.meta || {};
  if (["linkedin", "naukri"].includes(j.source) && m.careers_match)
    return `This role is also on <b>${esc(j.company)}'s own careers page</b> ("${esc(m.careers_match.title)}"). Applying there usually means far fewer competing applicants than ${j.source === "naukri" ? "Naukri" : "LinkedIn"}. <b>Apply on careers page</b> opens it with Fill &amp; Review.`;
  if (["linkedin", "naukri"].includes(j.source) && m.careers_direct)
    return `The application goes to <b>${esc(j.company)}'s own site</b>. <b>Fill &amp; Review</b> opens that form and fills it; you click Submit.`;
  if (j.source === "linkedin" && m.careers_search)
    return "Not found on a careers page we can read. <b>Find on careers page</b> searches for it; otherwise apply on LinkedIn yourself and click <b>Mark applied</b>.";
  if (FILLABLE.includes(j.source)) return "<b>Fill &amp; Review</b> fills this form in the Job Hunter browser window. Green = filled, orange = needs you. Check everything and click the site's <b>Submit</b> yourself. Submissions are detected and marked Applied automatically.";
  if (j.source === "naukri" && j.meta && j.meta.external_apply) return "This Naukri job is applied on the company's own site. <b>Fill &amp; Review</b> opens that form and fills it; you click Submit.";
  if (j.source === "naukri") return "<b>Apply on Naukri</b> clicks Naukri's Apply for you in the Job Hunter browser. If Naukri asks extra questions, the tab is left open for you.";
  if (j.source === "linkedin") return "LinkedIn: you apply yourself in your own browser (safest for your account). Click <b>Mark applied</b> afterwards.";
  if (j.source === "workday") return "Workday needs an account on the company's site, so apply in the page and click <b>Mark applied</b> afterwards.";
  return "Apply on the site, then click <b>Mark applied</b>.";
}
function toast(msg, kind = "") {
  let t = $("#toast");
  if (!t) { t = document.createElement("div"); t.id = "toast"; document.body.appendChild(t); }
  t.className = "toast " + kind; t.innerHTML = esc(msg); t.classList.remove("hidden");
  clearTimeout(t._h); if (kind !== "busy") t._h = setTimeout(() => t.classList.add("hidden"), 9000);
}
async function runBrowserTask(url, btn, busyMsg, jobId) {
  btn.disabled = true; toast(busyMsg, "busy");
  try {
    const { task } = await post(url);
    for (;;) {
      await new Promise((r) => setTimeout(r, 1500));
      const t = await api(`/api/browser/task/${task}`);
      if (!["queued", "running"].includes(t.status)) {
        toast(t.message, t.status === "done" ? "ok" : "bad");
        break;
      }
    }
  } catch (e) { toast(e.message, "bad"); }
  btn.disabled = false; loadSummary(); refreshCurrent(); if (jobId) openJob(jobId);
}

function closeDrawer() { $("#drawer").classList.add("hidden"); $("#scrim").classList.add("hidden"); }
$("#scrim").onclick = closeDrawer;
document.addEventListener("keydown", (e) => { if (e.key === "Escape") closeDrawer(); });

// ---------- pipeline ----------
async function loadBoard() {
  const d = await api("/api/pipeline");
  $("#board").innerHTML = Object.entries(d).map(([st, items]) => `
    <div class="col col-${st}"><h4><span>${STATUS_LABEL[st]}</span><span class="count">${items.length}</span></h4>
      ${items.map((j) => `<div class="kcard" data-open="${esc(j.id)}"><div class="t">${esc(j.company)}</div>
        <div class="c">${esc(j.title)}</div><div class="c muted">${j.status_at ? "moved " + ago(j.status_at) : ""}</div></div>`).join("") || '<div class="muted small">Empty</div>'}
    </div>`).join("");
}

// ---------- companies ----------
async function loadCompanies() {
  const rows = await api("/api/companies");
  $("#companies").innerHTML = `
    <p class="muted small">Tiers drive the stability score. Change any tier you disagree with and it's used from the next run. "Careers source" is where jobs are pulled from directly. Companies without one are still covered through LinkedIn.</p>
    <div class="tablewrap"><table><thead><tr><th>Company</th><th>Tier</th><th>Type</th><th>Careers source</th><th>Open matches</th><th>Note</th></tr></thead><tbody>
    ${rows.map((c) => `<tr>
      <td>${esc(c.name)}${c.curated ? "" : ' <span class="chip">from jobs</span>'}</td>
      <td><select class="inline" data-tier="${esc(c.key)}">
        ${["", 1, 2, 3].map((t) => `<option value="${t}" ${String(c.tier ?? "") === String(t) ? "selected" : ""}>${t === "" ? "?" : "Tier " + t}</option>`).join("")}
      </select> <span class="muted small">${esc(c.tier_source || "")}</span></td>
      <td>${esc(c.type || "")}</td>
      <td>${c.ats && c.discovered_at ? `${esc(c.ats)} <span class="muted small">${esc(c.ats_id)}</span>` : '<span class="muted">via LinkedIn</span>'}</td>
      <td>${c.open_jobs || 0}</td>
      <td class="small">${esc([c.note, c.salary_band ? "~" + c.salary_band + " LPA" : ""].filter(Boolean).join(" · "))}</td>
    </tr>`).join("")}</tbody></table></div>`;
  document.querySelectorAll("[data-tier]").forEach((s) => (s.onchange = async () => {
    await post(`/api/companies/${encodeURIComponent(s.dataset.tier)}/tier`, { tier: s.value ? Number(s.value) : null });
  }));
}

// ---------- runs ----------
async function loadRuns() {
  const [d, st] = await Promise.all([api("/api/runs"), api("/api/run/status")]);
  $("#runs").innerHTML = `
    ${st.running || st.log.length ? `<h3 class="section">${st.running ? "Running now" : "Last run from this dashboard"}</h3><pre class="log" id="liveLog">${esc(st.log.join("\n"))}</pre>` : ""}
    <h3 class="section">Claude usage by day</h3>
    <p class="muted small">Cost is Claude Code's list-price equivalent and is used to enforce your daily cap. Compare it with <code>/usage</code> in Claude Code to check it stays within 30–40% of your allowance.</p>
    <div class="tablewrap"><table><thead><tr><th>Day</th><th>Calls</th><th>Input tokens</th><th>Output tokens</th><th>Cost (equiv.)</th></tr></thead><tbody>
      ${d.usage.map((u) => `<tr><td>${u.day}</td><td>${u.calls}</td><td>${u.input_tokens}</td><td>${u.output_tokens}</td><td>$${u.cost}</td></tr>`).join("") || '<tr><td colspan="5" class="muted">No Claude calls yet</td></tr>'}
    </tbody></table></div>
    <h3 class="section">Recent runs</h3>
    <div class="tablewrap"><table><thead><tr><th>#</th><th>Started</th><th>Status</th><th>Result</th><th></th></tr></thead><tbody>
      ${d.runs.map((r) => `<tr><td>${r.id}</td><td>${esc(new Date(r.started).toLocaleString())}</td><td>${esc(r.status)}</td>
        <td class="small">${esc(Object.entries(r.stats || {}).map(([k, v]) => `${k.replace(/_/g, " ")}: ${v}`).join(" · "))}</td>
        <td><button class="btn sm" data-log="${r.id}">Log</button></td></tr>`).join("") || '<tr><td colspan="5" class="muted">No runs yet</td></tr>'}
    </tbody></table></div>
    <pre class="log hidden" id="pastLog"></pre>`;
  document.querySelectorAll("[data-log]").forEach((b) => (b.onclick = async () => {
    const l = await api(`/api/runs/${b.dataset.log}/log`);
    const el = $("#pastLog"); el.textContent = l.log || "(empty)"; el.classList.remove("hidden"); el.scrollIntoView({ behavior: "smooth" });
  }));
}

// ---------- init ----------
document.querySelectorAll("#tabs button").forEach((b) => (b.onclick = () => switchTab(b.dataset.tab)));
let debounce;
["#fq", "#fmin"].forEach((s) => $(s).addEventListener("input", () => { clearTimeout(debounce); debounce = setTimeout(loadJobs, 250); }));
["#floc", "#ftier", "#fsrc", "#fstatus", "#fposted", "#freason", "#fsort"].forEach((s) => $(s).addEventListener("change", loadJobs));
$("#runFull").onclick = () => startRun(true);
$("#runQuick").onclick = () => startRun(false);
switchTab("today");
loadSummary();
setInterval(loadSummary, 30000);
