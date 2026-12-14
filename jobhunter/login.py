"""One-time login: opens the dedicated Chrome profile with LinkedIn, Naukri and Instahyre login pages.
Log in to each tab normally, then close the window. Sessions are remembered in browser_profiles/main."""
import time

from .browser import launch

SITES = {
    "linkedin": ("https://www.linkedin.com/login", "linkedin.com", ["li_at"]),
    "naukri": ("https://www.naukri.com/nlogin/login", "naukri.com", ["nauk_at", "nauk_rt", "NKWAP"]),
    "instahyre": ("https://www.instahyre.com/login/", "instahyre.com", ["sessionid"]),
}


def status(ctx) -> dict:
    cookies = ctx.cookies()
    out = {}
    for site, (_, domain, names) in SITES.items():
        mine = [c for c in cookies if domain in c["domain"]]
        out[site] = {"logged_in_cookie": any(c["name"] in names for c in mine), "cookies": len(mine)}
    return out


def run(sites=None):
    from playwright.sync_api import sync_playwright
    sites = sites or list(SITES)
    with sync_playwright() as pw:
        ctx = launch(pw)
        first = ctx.pages[0] if ctx.pages else ctx.new_page()
        for i, s in enumerate(sites):
            page = first if i == 0 else ctx.new_page()
            page.goto(SITES[s][0], wait_until="domcontentloaded")
        print("Log in to each tab (use email + password / OTP rather than 'Sign in with Google' if Google complains).")
        print("When done, just close the Chrome window.")
        closed = {"v": False}
        ctx.on("close", lambda *_: closed.__setitem__("v", True))
        last = {}
        while not closed["v"]:
            try:
                last = status(ctx)
                if not ctx.pages:  # macOS: closing the window leaves Chrome running with no pages
                    break
                time.sleep(3)
            except Exception:
                break
        try:
            ctx.close()  # clean shutdown → cookies flushed to disk
        except Exception:
            pass
        for s in sites:
            st = last.get(s, {})
            print(f"  {s:10} {'✓ logged in' if st.get('logged_in_cookie') else '? not detected'} ({st.get('cookies', 0)} cookies)")
