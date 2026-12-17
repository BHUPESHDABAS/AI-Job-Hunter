"""Step-by-step browser control for assisted applying (driven from the chat, user watching).

Runs on the browser worker thread. Each call returns a compact snapshot of the current page:
url, title, visible text (dialog/drawer first), form fields (ids from formfill.COLLECT_JS) and
clickable elements (ids "jhbN") so the next step can fill or click by id.
"""
import re

from . import config, db
from .browser import count_view
from .config import LOCAL_DIR
from .formfill import COLLECT_JS, _set

SHOT = LOCAL_DIR / "agent" / "shot.png"
SHOT.parent.mkdir(exist_ok=True)
STATE = {"page": None, "fields": {}}

BUTTONS_JS = r"""
() => {
  const vis = (el) => { const r = el.getBoundingClientRect(); const s = getComputedStyle(el);
    return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none'; };
  const root = document.querySelector('[role="dialog"], [class*="chatbot_Drawer"], [class*="Drawer"][class*="open"]') || document;
  const sel = 'button, a[href], [role="button"], [role="radio"], [role="option"], [role="checkbox"], [class*="chip"], [class*="Chip"], label, [class*="sendMsg"], [class*="send-btn"], [class*="sendBtn"], [class*="radio"], [class*="Radio"]';
  const out = []; const seen = new Set(); let i = 0;
  for (const el of root.querySelectorAll(sel)) {
    if (!vis(el)) continue;
    const t = (el.innerText || el.getAttribute('aria-label') || '').replace(/\s+/g, ' ').trim();
    if (!t || t.length > 70) continue;
    const key = t + '|' + el.tagName;
    if (seen.has(key)) continue; seen.add(key);
    const id = 'jhb' + (i++); el.setAttribute('data-jhb', id);
    out.push({b: id, t, tag: el.tagName.toLowerCase(), dis: !!(el.disabled || el.getAttribute('aria-disabled') === 'true')});
    if (out.length >= 60) break;
  }
  return {scoped: root !== document, buttons: out};
}
"""
EDITABLE_JS = r"""
() => {
  const vis = (el) => { const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
  let i = 0; const out = [];
  for (const el of document.querySelectorAll('[contenteditable="true"]')) {
    if (!vis(el)) continue;
    const id = 'jhe' + (i++); el.setAttribute('data-jh', id);
    out.push({id, type: 'editable', label: (el.getAttribute('data-placeholder') || el.getAttribute('placeholder') || 'chat answer box'),
              value: (el.innerText || '').trim()});
  }
  return out;
}
"""
TEXT_JS = r"""
() => { const d = document.querySelector('[role="dialog"], [class*="chatbot_Drawer"]');
  return ((d || document.body).innerText || '').replace(/\n{2,}/g, '\n').slice(0, 2500); }
"""


def _site(url):
    m = re.search(r"(linkedin|naukri|instahyre)\.com", url or "")
    return m.group(1) if m else None


def _current(w):
    p = STATE["page"]
    if p is None or p.is_closed():
        pages = [x for x in w.context().pages if not x.is_closed()]
        p = pages[-1] if pages else w.new_page()
        STATE["page"] = p
    return p


def snapshot(w, shot=False):
    p = _current(w)
    p.wait_for_timeout(600)
    fields = p.evaluate(COLLECT_JS) + p.evaluate(EDITABLE_JS)
    STATE["fields"] = {f["id"]: f for f in fields}
    btn = p.evaluate(BUTTONS_JS)
    if shot:
        p.screenshot(path=str(SHOT))
    return {
        "url": p.url, "title": p.title()[:120], "tabs": len(w.context().pages),
        "text": p.evaluate(TEXT_JS),
        "fields": [{k: v for k, v in f.items() if k in ("id", "type", "label", "required", "value", "options", "role")
                    and v not in (None, "", [], False)} for f in fields][:60],
        "buttons_in_dialog": btn["scoped"], "buttons": btn["buttons"],
        "shot": str(SHOT) if shot else None,
    }


def open_url(w, url):
    site = _site(url)
    if site:
        count_view(db.connect(), site)
    p = w.new_page()
    p.goto(url, wait_until="domcontentloaded", timeout=60000)
    p.wait_for_timeout(4500)
    STATE["page"] = p
    return snapshot(w)


def switch_latest(w):
    pages = [x for x in w.context().pages if not x.is_closed()]
    STATE["page"] = pages[-1]
    STATE["page"].bring_to_front()
    return snapshot(w)


def click(w, bid, wait_ms=2500):
    p = _current(w)
    loc = p.locator(f'[data-jhb="{bid}"]').first
    if not loc.count():
        return {"error": f"button {bid} not found (page changed?)", **snapshot(w)}
    before = len(w.context().pages)
    try:
        loc.scroll_into_view_if_needed(timeout=5000)
        loc.click(timeout=8000)
    except Exception:
        loc.click(force=True, timeout=8000)  # e.g. chat panel overlay intercepts pointer events
    p.wait_for_timeout(wait_ms)
    if len(w.context().pages) > before:  # opened a new tab (e.g. "apply on company site")
        STATE["page"] = w.context().pages[-1]
        STATE["page"].wait_for_load_state("domcontentloaded")
        STATE["page"].wait_for_timeout(3000)
    return snapshot(w)


def fill(w, values: dict):
    p = _current(w)
    resume = config.profile().get("resume_pdf")
    done, failed = [], []
    for fid, val in values.items():
        f = STATE["fields"].get(fid)
        if not f:
            failed.append(f"{fid}: unknown field")
            continue
        try:
            if f.get("type") == "editable":
                el = p.locator(f'[data-jh="{fid}"]').first
                el.evaluate("e => { e.focus(); const r = document.createRange(); r.selectNodeContents(e); "
                            "const s = getSelection(); s.removeAllRanges(); s.addRange(r); }")  # overlay-safe focus
                p.keyboard.press("Meta+A")
                p.keyboard.press("Backspace")
                p.keyboard.type(str(val), delay=25)
                done.append(fid)
                continue
            ok = _set(p, f, val, resume)
            (done if ok else failed).append(fid)
        except Exception as e:
            failed.append(f"{fid}: {type(e).__name__}")
        p.wait_for_timeout(250)
    snap = snapshot(w)
    snap.update({"filled": done, "failed": failed})
    return snap


def _readable(path):
    """Fail fast with a clear message if the file can't be read. A Google Drive file that isn't
    marked "Available offline" can time out when read, and sites then get an empty or broken upload."""
    try:
        with open(path, "rb") as f:
            head = f.read(5)
    except OSError as e:
        raise RuntimeError(f"can't read {path} ({e.strerror}); if it is in Google Drive, mark the folder 'Available offline'") from e
    if not head:
        raise RuntimeError(f"{path} is empty or not downloaded yet; mark the Drive folder 'Available offline'")
    return path


def upload_resume(w, fid, path=None):
    """Upload a file into input [data-jh=fid]; defaults to the resume (pass path for e.g. a cover letter)."""
    p = _current(w)
    path = _readable(path or config.profile().get("resume_pdf"))
    p.locator(f'input[type=file][data-jh="{fid}"]').last.set_input_files(path)
    p.wait_for_timeout(4000)
    snap = snapshot(w)
    snap["uploaded"] = path
    return snap


def close_current(w):
    p = _current(w)
    p.close()
    STATE["page"] = None
    return {"closed": True}


def page_text(w, url, scrolls=8):
    """Open a page, scroll to load lazy lists, return its full visible text (used to sync applied history)."""
    site = _site(url)
    if site:
        count_view(db.connect(), site)
    p = w.new_page()
    p.goto(url, wait_until="domcontentloaded", timeout=60000)
    p.wait_for_timeout(5000)
    for _ in range(scrolls):
        p.mouse.wheel(0, 2500)
        # lists inside their own scroll panels (e.g. Naukri applied history) load more as the panel scrolls
        p.evaluate("""() => { for (const el of document.querySelectorAll('*')) {
            const s = getComputedStyle(el);
            if (/(auto|scroll)/.test(s.overflowY) && el.scrollHeight > el.clientHeight + 50) el.scrollTop = el.scrollHeight; } }""")
        p.wait_for_timeout(1800)
    txt = p.inner_text("body")
    STATE["page"] = p
    return {"url": p.url, "text": txt[:80000]}


LINKS_JS = """(pat) => { const rx = new RegExp(pat); const out = [], seen = new Set();
  for (const a of document.querySelectorAll('a[href]')) {
    const h = a.href; if (!rx.test(h) || seen.has(h)) continue; seen.add(h);
    const card = a.closest('article, li, [class*=jobTuple], [class*=srp-jobtuple], [class*=job-card], div[data-job-id]') || a.parentElement;
    out.push({href: h, text: (a.innerText || '').trim().slice(0, 140),
              card: (card ? card.innerText : '').replace(/\\s+\\n/g, '\\n').trim().slice(0, 600)}); }
  return out; }"""


def links(w, pattern=".", scrolls=0):
    """Every link on the current page whose URL matches `pattern`, with the text of its surrounding card."""
    p = _current(w)
    for _ in range(scrolls):
        p.mouse.wheel(0, 2500)
        p.wait_for_timeout(1200)
    return {"url": p.url, "links": p.evaluate(LINKS_JS, pattern)}


# ---- role/label based actions: work inside shadow DOM (Eightfold, Workday, web components) ----
def aria(w, max_chars=7000):
    p = _current(w)
    p.wait_for_timeout(800)
    try:
        tree = p.locator("body").aria_snapshot()
    except Exception as e:
        tree = f"(aria snapshot failed: {e})"
    return {"url": p.url, "title": p.title()[:120], "tabs": len(w.context().pages), "aria": tree[:max_chars]}


def click_role(w, role, name, exact=False, nth=0):
    p = _current(w)
    before = len(w.context().pages)
    loc = p.get_by_role(role, name=name, exact=exact).nth(nth)
    try:
        loc.scroll_into_view_if_needed(timeout=4000)
        loc.click(timeout=6000)
    except Exception:
        if role in ("radio", "checkbox"):  # styled inputs are often hidden behind their <label>
            loc.evaluate("e => { const l = e.id && document.querySelector(`label[for='${e.id}']`); (l || e).click(); }")
        else:
            loc.click(force=True, timeout=8000)
    p.wait_for_timeout(3000)
    if len(w.context().pages) > before:
        STATE["page"] = w.context().pages[-1]
        STATE["page"].wait_for_load_state("domcontentloaded")
        STATE["page"].wait_for_timeout(3000)
    return aria(w)


def type_role(w, role, name, text="", press=None, exact=False, nth=0):
    """Focus an element by role/name and type real keystrokes (Workday date spinbuttons, search prompts).
    press: optional key such as "Enter" or "Tab" sent after typing."""
    p = _current(w)
    if role != "keyboard":  # role "keyboard": type into whatever has focus (e.g. an open dropdown's search box)
        loc = p.get_by_role(role, name=name, exact=exact).nth(nth)
        loc.scroll_into_view_if_needed(timeout=4000)
        loc.click(timeout=6000)
    if text:
        p.keyboard.type(str(text), delay=60)
    if press:
        p.keyboard.press(press)
    p.wait_for_timeout(2000)
    return aria(w, max_chars=20000)


def fill_label(w, items: list):
    """items: [{"label": "...", "value": "...", "kind": "text|select|check|combo", "exact": false}]"""
    p = _current(w)
    out = []
    for it in items:
        lab, val, kind = it["label"], it.get("value"), it.get("kind", "text")
        try:
            loc = p.get_by_label(lab, exact=it.get("exact", False)).first
            if kind == "select":
                loc.select_option(label=val)
            elif kind == "check":
                loc.check(timeout=8000)
            elif kind == "combo":
                loc.click(); loc.fill(str(val)); p.wait_for_timeout(1200)
                p.get_by_role("option", name=str(val)).first.click(timeout=8000)
            else:
                loc.fill(str(val), timeout=8000)
            out.append(f"ok: {lab}")
        except Exception as e:
            out.append(f"FAILED: {lab} ({type(e).__name__})")
        p.wait_for_timeout(300)
    snap = aria(w)
    snap["results"] = out
    return snap


def upload_any(w):
    """Attach the resume to the first file input on the page (CSS locators pierce shadow DOM)."""
    p = _current(w)
    inputs = p.locator("input[type=file]")
    target = inputs.first
    # skip profile-photo inputs (e.g. SmartRecruiters puts an image-only input before the resume one)
    for i in range(inputs.count()):
        acc = (inputs.nth(i).get_attribute("accept") or "").lower()
        if not acc or not all(a.strip().startswith("image") or a.strip() in (".png", ".jpg", ".jpeg", ".gif") for a in acc.split(",")):
            target = inputs.nth(i)
            break
    target.set_input_files(_readable(config.profile().get("resume_pdf")))
    p.wait_for_timeout(5000)
    snap = aria(w)
    snap["uploaded"] = config.profile().get("resume_pdf")
    return snap


def frames(w):
    """List the current page's frame URLs (for forms embedded in an iframe: open the frame URL directly)."""
    p = _current(w)
    return {"url": p.url, "frames": [f.url for f in p.frames]}
