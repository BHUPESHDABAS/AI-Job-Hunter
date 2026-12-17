"""redirect_queue.py: rank the pending jobs that apply on a company's own site (LinkedIn/Naukri redirects
and careers-page jobs), best company first.

Sort order (each key only breaks ties of the one before):
  1. Company tier: 0 = big tech (FAANG/MAANG level), then tier 1, 2, 3, then unrated.
     Tier comes from the companies table (curated / dashboard), else Claude's company_tier for the job.
  2. Experience asked (exp_min): 0-1 yrs, then 2 yrs, then not stated, then 3 yrs (stretch).
  3. Freshness: posted within the last 3 days first, then newest posting first.

Flags (kept in order, checked before applying): !stack = off-stack title, !senior = senior title.
Left out (listed at the end with the reason): 4+ yrs asked, posted CTC under 10 LPA,
location outside Delhi NCR / remote / Bengaluru / Mumbai / Pune / Hyderabad.

Usage: python operator_tools/redirect_queue.py [--all] [--csv out.csv]
"""
import argparse, csv, datetime as dt, json, os, re, sqlite3, sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB = os.path.join(os.environ.get("JOBHUNTER_DATA") or os.path.join(ROOT, "data"), "jobhunter.db")

BIG_TECH = re.compile(r"\b(google|alphabet|meta|facebook|amazon|aws|apple|netflix|microsoft|nvidia)\b", re.I)
OK_LOC = re.compile(r"(?i)delhi|ncr|gurgaon|gurugram|noida|ghaziabad|faridabad|remote|work from home|anywhere|"
                    r"bengaluru|bangalore|mumbai|navi mumbai|thane|pune|hyderabad|secunderabad|^india$|india \(remote\)")
OFF_STACK = re.compile(r"(?i)(?<!\w)(\.net|c#)|\b(asp\.net|java(?!script)|scala|hadoop|golang|mulesoft|etl|shopify|html developer|"
                       r"noc|ran|fixedline|sre|linux|infra|databricks|data engineer|snowflake|compiler|geospatial)\b")
SENIOR = re.compile(r"(?i)\b(senior|sr\.?|lead|principal|staff|specialist)\b")
LPA = re.compile(r"(\d+(?:\.\d+)?)\s*-\s*(\d+(?:\.\d+)?)\s*Lacs", re.I)


def tier_of(row, llm):
    if BIG_TECH.search(row["company"] or ""):
        return 0
    if row["ctier"] in (1, 2, 3):
        return row["ctier"]
    t = (llm or {}).get("company_tier")
    return t if t in (1, 2, 3) else 4


def exp_rank(exp_min):
    if exp_min is None:
        return 2          # not stated: after 0-2, before the 3-yr stretch
    if exp_min <= 1:
        return 0
    if exp_min < 3:
        return 1
    if exp_min < 4:
        return 3
    return 9              # 4+ : excluded by the apply rules


def posted_date(row):
    s = row["posted_at"] or (row["first_seen"] or "")[:10]
    try:
        return dt.date.fromisoformat(s[:10])
    except ValueError:
        return dt.date(2000, 1, 1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--all", action="store_true", help="also list the excluded jobs")
    ap.add_argument("--csv", help="write the ranked queue to this CSV file")
    a = ap.parse_args()

    con = sqlite3.connect(DB)
    con.row_factory = sqlite3.Row
    rows = con.execute(
        """SELECT j.*, c.tier AS ctier FROM jobs j LEFT JOIN companies c ON c.key = j.company_key
           WHERE j.hidden = 0 AND j.duplicate_of IS NULL AND j.status IN ('new', 'shortlisted')""").fetchall()

    today = dt.date.today()
    queue, excluded = [], []
    for r in rows:
        meta = json.loads(r["meta"] or "{}")
        if r["source"] == "linkedin" and meta.get("easy_apply") is True:
            continue      # Easy Apply: handled in the LinkedIn round
        if r["source"] == "naukri" and not (meta.get("redirect") or meta.get("external_apply")):
            continue      # applies on Naukri itself: handled in the Naukri round
        llm = json.loads(r["llm"]) if r["llm"] else {}
        tier, er, posted = tier_of(r, llm), exp_rank(r["exp_min"]), posted_date(r)
        age = (today - posted).days
        why = []
        if er == 9:
            why.append(f"{r['exp_min']:g}+ yrs")
        m = LPA.search(r["salary_text"] or "")
        if m and float(m.group(2)) < 10:
            why.append(f"CTC {m.group(0)}")
        if r["location"] and not OK_LOC.search(r["location"]):
            why.append(f"location {r['location'][:30]}")
        item = dict(id=r["id"], company=r["company"], title=r["title"], location=r["location"] or "",
                    tier=tier, exp_min=r["exp_min"], exp_max=r["exp_max"], posted=posted.isoformat(), age=age,
                    fresh=age <= 3, flags=" ".join(f for f, rx in (("!stack", OFF_STACK), ("!senior", SENIOR)) if rx.search(r["title"] or "")), salary=r["salary_text"] or "", source=r["source"], why=", ".join(why))
        (excluded if why else queue).append(item)

    queue.sort(key=lambda j: (j["tier"], exp_rank(j["exp_min"]), not j["fresh"], -dt.date.fromisoformat(j["posted"]).toordinal()))
    tier_name = {0: "BigTech", 1: "Tier 1", 2: "Tier 2", 3: "Tier 3", 4: "Unrated"}

    def exp_txt(j):
        if j["exp_min"] is None:
            return "?"
        return f"{j['exp_min']:g}-{j['exp_max']:g}" if j["exp_max"] is not None else f"{j['exp_min']:g}+"

    print(f"{len(queue)} to apply, {len(excluded)} left out by the rules\n")
    print(f"{'#':>3} {'tier':8} {'exp':6} {'posted':10} {'company':26} {'title':44} location")
    for n, j in enumerate(queue, 1):
        print(f"{n:>3} {tier_name[j['tier']]:8} {exp_txt(j):6} {j['posted']}{'*' if j['fresh'] else ' '} "
              f"{j['company'][:26]:26} {j['title'][:44]:44} {j['location'][:24]:24} {j['flags']:14} [{j['id']}]")
    print("\n* = posted in the last 3 days   !stack = off-stack title   !senior = senior title (checked again before applying)")
    if a.all:
        print("\nLeft out:")
        for j in excluded:
            print(f"    {j['company'][:26]:26} {j['title'][:44]:44} -> {j['why']}   [{j['id']}]")
    if a.csv:
        with open(a.csv, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=list(queue[0].keys()) if queue else ["id"])
            w.writeheader()
            w.writerows(queue)
        print("\nwrote", a.csv)


if __name__ == "__main__":
    main()
