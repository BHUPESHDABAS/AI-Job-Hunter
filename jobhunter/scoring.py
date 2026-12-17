"""Rule-based relevance, legitimacy and fit scoring (no LLM)."""
import re

from .textutil import days_ago

# ---------------- location ----------------
NCR = ["delhi", "gurgaon", "gurugram", "noida", "ghaziabad", "faridabad", "ncr", "national capital region"]
# Target metros outside NCR (user, 17 Dec 2026): Bengaluru, Mumbai, Pune, Hyderabad. Expected pay there is the
# outside-NCR figure in profile.yaml; jobs are never hidden for pay.
METRO_HIGH = ["bengaluru", "bangalore", "mumbai", "navi mumbai", "thane", "pune", "hyderabad", "secunderabad"]
OTHER_INDIA = ["chennai", "kolkata", "ahmedabad", "jaipur", "chandigarh", "mohali", "indore",
               "kochi", "coimbatore", "trivandrum", "thiruvananthapuram", "bhubaneswar", "lucknow", "nagpur",
               "vadodara", "surat", "mysore", "mysuru", "goa", "dehradun", "karnataka", "maharashtra", "telangana",
               "tamil nadu", "haryana", "uttar pradesh"]
LOC_POINTS = {"ncr": 15, "remote_india": 14, "metro_high": 11, "india_any": 10, "india_other": 3, "remote_unclear": 3}
LOC_LABEL = {"ncr": "Delhi NCR", "remote_india": "Remote (India)", "india_any": "India (unspecified)",
             "metro_high": "Bengaluru/Mumbai/Pune/Hyderabad", "india_other": "Other India city", "remote_unclear": "Remote (unclear)",
             "abroad": "Outside India"}


def _has(l: str, words) -> bool:
    return any(re.search(rf"\b{re.escape(w)}\b", l) for w in words)


FOREIGN = re.compile(
    r"\b(usa|u\.s\.|united states|us|canada|brazil|mexico|uk|united kingdom|england|london|poland|germany|france|"
    r"netherlands|spain|portugal|ireland|israel|singapore|japan|australia|philippines|thailand|bangkok|malaysia|"
    r"kuala lumpur|indonesia|vietnam|ho chi minh|uae|dubai|saudi|egypt|south africa|nigeria|kenya|argentina|colombia|"
    r"chile|sweden|denmark|norway|finland|switzerland|austria|italy|belgium|czech|romania|hungary|ukraine|turkey|"
    r"china|hong kong|taiwan|korea|new zealand|emea|americas|latam|europe|north america|apac only|"
    r"california|new york|texas|washington|seattle|san francisco|bay area|austin|boston|chicago|virginia|colorado|"
    r"georgia|illinois|massachusetts|indiana|indianapolis|maryland|denver|atlanta|dallas|bellevue|palo alto|"
    r"sao paulo|toronto|vancouver|berlin|amsterdam|paris|dublin|sydney|tokyo|manila|warsaw|lisbon|madrid)\b")


def classify_location(location: str | None, remote=None, description: str = "") -> str:
    l = (location or "").lower()
    if _has(l, NCR):
        return "ncr"
    india_in_loc = _has(l, ["india"] + METRO_HIGH + OTHER_INDIA)
    is_remote = bool(remote) or "remote" in l or "work from home" in l
    if not india_in_loc and FOREIGN.search(l):
        return "abroad"
    if is_remote and (india_in_loc or re.search(r"\bindia\b", (description or "")[:4000].lower())):
        return "remote_india"
    if _has(l, METRO_HIGH):
        return "metro_high"
    if _has(l, OTHER_INDIA):
        return "india_other"
    if _has(l, ["india"]):
        return "india_any"
    if is_remote:
        return "remote_unclear"
    if re.search(r"\b\d+\s+locations?\b", l) or not l.strip():
        return "india_any"  # multi-location / unknown; detail decides later
    return "abroad"


def location_maybe_india(location: str | None) -> bool:
    return classify_location(location) != "abroad"


# ---------------- title ----------------
TITLE_POS = [
    (re.compile(r"full[\s-]?stack"), 25, "Full-stack role"),
    (re.compile(r"\b(gen\s?ai|generative ai|llm|ai|ml|machine learning|applied ai|ai/ml|agentic|rag)\b.*\b(engineer|developer|sde)\b|\b(ai|llm) (application|platform|solutions?)|forward[\s-]?deployed|\bai agents?\b"), 25, "AI engineering role"),
    (re.compile(r"\b(software|application|product) (engineer|developer)|\bsde\b|\bswe\b|\bsde[\s-]?(1|i|2|ii)\b|member of technical staff|\bmts\b"), 22, "Software engineer role"),
    (re.compile(r"back[\s-]?end|python (developer|engineer)|node(\.?js)? (developer|engineer)|api (developer|engineer)|django|fastapi"), 20, "Backend role"),
    (re.compile(r"front[\s-]?end|react(\.?js)? (developer|engineer)|ui (developer|engineer)"), 13, "Frontend role"),
    (re.compile(r"\b(developer|engineer|programmer)\b"), 10, "Generic developer title"),
]
TITLE_REJECT = re.compile(
    r"\b(staff|principal|lead|leader|manager|director|dir|asst dir|assistant director|avp|head|vp|vice president|architect|chief|cto|"
    r"intern|internship|trainee|apprentice|fresher|sde[\s-]?(3|iii|4|iv)|engineer[\s-]?(3|iii|4|iv)|developer[\s-]?(3|iii|4|iv)|"
    r"level\s*(3|4|5)|pmts|lmts|distinguished|fellow|"
    r"sales|pre[\s-]?sales|support|helpdesk|qa|quality|tester|testing|test engineer|sdet|automation test|"
    r"network|civil|mechanical|electrical|hardware|verification|physical design|analog|\brf\b|embedded|firmware|"
    r"vlsi|asic|fpga|mainframe|cobol|salesforce|sap|servicenow|oracle (apps|ebs|fusion)|recruiter|marketing|"
    r"accountant|teacher|tutor|seo|soc analyst|security analyst|data analyst|business analyst|product manager|"
    r"project manager|scrum|designer|ux|ui/ux|graphic|content|writer|customer|operations|site reliability|"
    r"data cent(er|re)|people systems|enterprise applications|erp|workday|jira|it support|desktop|system administrator|"
    r"dynamics 365|ms dynamics|d365|power apps|powerapps|power platform|sharepoint|rpa|uipath)\b"
)
TITLE_SENIOR = re.compile(r"\b(senior|sr\.?|snr|smts)\b")
TITLE_MID = re.compile(r"\b(sde[\s-]?(2|ii)|engineer[\s-]?(2|ii)|developer[\s-]?(2|ii)|swe[\s-]?(2|ii)|level\s*2)\b")
TITLE_STACK_MISMATCH = re.compile(
    r"(?<![a-z])(java(?!script)|\.net|dotnet|c#|php|laravel|golang|go developer|\(go\b|go and|ruby|rails|angular|ios|"
    r"android|flutter|swift|kotlin|react native|unity|c\+\+|scala|rust|magento|wordpress|shopify|drupal|power bi|"
    r"tableau|mulesoft|pega|guidewire)(?![a-z])"
)
MULTI_CITY_TITLE = re.compile(r"\b(in|at)\s+(\w+\s*,\s*){2,}\w+")


TITLE_ABBREV = [  # Naukri/LinkedIn posters abbreviate titles ("LLM Dataset and Post-Training Engr")
    (re.compile(r"\bengg?r?\.?(?=\s|$|,|-|\))"), "engineer"),
    (re.compile(r"\b(devlpr|dev)\.?(?=\s|$|,|-|\))"), "developer"),
    (re.compile(r"\bsw\b"), "software"),
]


def title_points(title: str):
    t = (title or "").lower()
    for rx, full in TITLE_ABBREV:
        t = rx.sub(full, t)
    if TITLE_REJECT.search(t):
        return None, f"Title excluded ({TITLE_REJECT.search(t).group(0)})"
    for rx, pts, label in TITLE_POS:
        if rx.search(t):
            return pts, label
    return None, "Title not a target role"


def quick_pass(title: str, location: str | None = None) -> bool:
    """Cheap pre-filter used by fetchers before fetching descriptions."""
    pts, _ = title_points(title)
    if pts is None:
        return False
    if location is not None and not location_maybe_india(location):
        return False
    return True


# ---------------- experience ----------------
EXP_RANGE = re.compile(r"(\d{1,2}(?:\.\d)?)\s*\+?\s*(?:-|–|—|to)\s*(\d{1,2}(?:\.\d)?)\s*\+?\s*(?:years|yrs|year|yr)", re.I)
EXP_PLUS = re.compile(r"(\d{1,2}(?:\.\d)?)\s*\+\s*(?:years|yrs|year|yr)", re.I)
EXP_MIN = re.compile(r"(?:minimum|at least|min\.?|over)\s*(?:of\s*)?(\d{1,2})\s*(?:\+\s*)?(?:years|yrs)", re.I)
EXP_PLAIN = re.compile(r"(\d{1,2})\s*(?:years|yrs)\s*(?:of\s*)?(?:relevant\s+|professional\s+|hands[- ]on\s+|industry\s+|work\s+)?(?:experience|exp)", re.I)


def extract_experience(text: str):
    if not text:
        return None, None
    found = []
    for rx, kind in ((EXP_RANGE, "range"), (EXP_PLUS, "plus"), (EXP_MIN, "min"), (EXP_PLAIN, "plain")):
        for m in rx.finditer(text):
            lo = float(m.group(1))
            hi = float(m.group(2)) if kind == "range" else None
            if lo > 20 or (hi is not None and hi > 25):
                continue
            found.append((m.start(), lo, hi))
    if not found:
        return None, None
    found.sort()
    _, lo, hi = found[0]  # first mention is usually the main requirement
    return lo, hi


def experience_points(lo):
    if lo is None:
        return 12, "Experience not stated"
    if lo <= 1:
        return 20, f"Asks {lo:g}+ yrs (you qualify)"
    if lo <= 2:
        return 18, f"Asks {lo:g}+ yrs (you qualify)"
    if lo <= 3:
        return 9, f"Asks {lo:g}+ yrs (stretch)"
    if lo <= 4:
        return 2, f"Asks {lo:g}+ yrs (big stretch)"
    return None, f"Asks {lo:g}+ yrs"


# ---------------- stack ----------------
SKILLS = {
    "Python": (r"\bpython\b", 4), "JavaScript": (r"\bjavascript\b|\bjs\b", 3), "TypeScript": (r"\btypescript\b|\bts\b", 3),
    "Node.js": (r"\bnode(\.?js)?\b|\bnodejs\b", 4), "Express": (r"\bexpress(\.?js)?\b", 2), "React": (r"\breact(\.?js)?\b", 4),
    "FastAPI": (r"\bfastapi\b", 3), "Flask": (r"\bflask\b", 2), "Django": (r"\bdjango\b", 2), "Vue": (r"\bvue(\.?js)?\b", 2),
    "Next.js": (r"\bnext(\.?js)\b", 1),
    "PostgreSQL": (r"\bpostgres(ql)?\b", 3), "MySQL": (r"\bmysql\b", 2), "MongoDB": (r"\bmongo(db)?\b", 2),
    "Redis": (r"\bredis\b", 2), "ClickHouse": (r"\bclickhouse\b", 1), "SQL": (r"\bsql\b", 2),
    "Docker": (r"\bdocker\b", 2), "Kubernetes": (r"\bkubernetes\b|\bk8s\b", 2), "GCP": (r"\bgcp\b|google cloud", 2),
    "AWS": (r"\baws\b", 1), "REST APIs": (r"\brest(ful)?\b", 2), "Microservices": (r"micro-?services", 1),
    "CI/CD": (r"ci/cd|github actions", 1), "Temporal": (r"\btemporal\b", 1),
    "LLMs": (r"\bllms?\b|large language model", 4), "GenAI": (r"gen\s?ai|generative ai", 3),
    "RAG": (r"\brag\b|retrieval[- ]augmented", 3), "LangChain": (r"langchain", 3), "LangGraph": (r"langgraph", 3),
    "OpenAI/Claude APIs": (r"openai|anthropic|claude|gemini", 2), "Prompt engineering": (r"prompt engineering|prompting", 2),
    "AI agents": (r"\bai agents?\b|agentic", 2), "NLP": (r"\bnlp\b|natural language", 2), "OCR": (r"\bocr\b", 2),
    "PyTorch": (r"pytorch", 2), "Vector DBs": (r"vector (db|database|store)|pinecone|weaviate|qdrant|pgvector|faiss|chroma", 2),
}
SKILLS_RX = {k: (re.compile(p, re.I), w) for k, (p, w) in SKILLS.items()}
MISMATCH = {
    "Java/Spring": r"\bjava\b(?!script)|spring boot", ".NET/C#": r"\.net\b|\bc#", "PHP": r"\bphp\b|laravel",
    "Go": r"\bgolang\b", "Ruby": r"\bruby\b|\brails\b", "Angular": r"\bangular\b", "iOS/Swift": r"\bios\b|\bswift\b",
    "Android/Kotlin": r"\bandroid\b|\bkotlin\b", "Flutter": r"\bflutter\b", "C++": r"c\+\+", "Salesforce": r"salesforce",
    "SAP": r"\bsap\b",
}
MISMATCH_RX = {k: re.compile(p, re.I) for k, p in MISMATCH.items()}


def stack_points(text: str):
    matched = [k for k, (rx, _) in SKILLS_RX.items() if rx.search(text)]
    weight = sum(SKILLS_RX[k][1] for k in matched)
    mismatches = [k for k, rx in MISMATCH_RX.items() if rx.search(text)]
    return min(30, round(weight * 1.4)), matched, weight, mismatches


# ---------------- legitimacy ----------------
RED_FLAGS = [
    (re.compile(r"registration fee|security deposit|training fee|refundable (fee|amount|deposit)|pay (a |the )?(fee|amount) (to|for)", re.I), "Asks candidate to pay"),
    (re.compile(r"whats\s?app|telegram", re.I), "WhatsApp/Telegram contact"),
    (re.compile(r"[\w.+-]+@(gmail|yahoo|hotmail|outlook|rediffmail)\.com", re.I), "Personal email address"),
    (re.compile(r"earn (up to|upto|₹|rs)|work from home and earn|no interview|direct joining", re.I), "Too-good-to-be-true wording"),
]
AGGREGATORS = re.compile(r"\b(jobgether|jooble|talent\.com|jobted|careerjet|whatjobs|remotive|himalayas|turing|crossover|hirist)\b", re.I)
COVER_REQ = re.compile(r"(cover letter[^.\n]{0,60}(required|mandatory|must)|(must|please|required to)[^.\n]{0,40}(include|attach|submit|send)[^.\n]{0,30}cover letter)", re.I)
AGENCY_TEXT = re.compile(r"\b(our client|for a client|one of our clients|on behalf of (our|a) client|leading mnc client|client of ours|for a leading (mnc|company))\b", re.I)
AGENCY_NAME = re.compile(r"(staffing|recruit|manpower|placement|hr services|hr solutions|talent solutions|talent acquisition|consultants|hiring|headhunt|\bjobs\b)", re.I)


def legitimacy(job: dict, desc: str):
    flags, red = [], False
    for rx, label in RED_FLAGS:
        if rx.search(desc):
            flags.append(label)
            red = True
    agency = bool(AGENCY_TEXT.search(desc) or AGENCY_NAME.search(job.get("company") or ""))
    if agency:
        flags.append("Likely staffing agency")
    multicity = bool(MULTI_CITY_TITLE.search(job.get("title") or ""))
    if multicity:
        flags.append("Multi-city spam title")
    return flags, red, agency, multicity


# ---------------- duplicates ----------------
_DEDUPE_NOISE = re.compile(
    r"\b(f2f|face to face|walk[\s-]?in|interview|immediate(ly)?|joiners?|urgent(ly)?|hiring|opening|vacancy|job|role|"
    r"remote|hybrid|on[\s-]?site|wfo|wfh|india|" + "|".join(re.escape(c) for c in NCR + METRO_HIGH + OTHER_INDIA) + r")\b")
_REQ_ID = re.compile(r"\b(?:[a-z]{1,4}[-_]?\d{4,}|r\d{4,}|jr\d+|req\d+|\d{5,})\b")
_DEDUPE_SYN = [(r"generative ai|gen ai|gen-ai", "genai"), (r"full[\s-]?stack", "fullstack"), (r"back[\s-]?end", "backend"),
               (r"front[\s-]?end", "frontend"), (r"software development engineer|\bswe\b", "software engineer"),
               (r"\bdeveloper\b|\bprogrammer\b", "engineer"), (r"\bsr\b\.?", "senior"), (r"\bjr\b\.?", "junior"),
               (r"node\.?js", "node"), (r"react\.?js", "react"), (r"artificial intelligence", "ai"), (r"machine learning", "ml")]


def dedupe_title(title: str) -> str:
    """Normalised title for duplicate detection. Keeps seniority (Senior vs Associate are different jobs)."""
    s = (title or "").lower()
    s = _REQ_ID.sub(" ", s)
    for rx, rep in _DEDUPE_SYN:
        s = re.sub(rx, rep, s)
    s = re.sub(r"[^a-z0-9+#. ]", " ", s)
    s = _DEDUPE_NOISE.sub(" ", s)
    words = [w for w in s.split() if w not in ("in", "at", "for", "the", "and", "of", "-", "with")]
    return " ".join(sorted(set(words)))  # order-insensitive: "AI / ML Engineer" == "ML/AI Engineer"


# ---------------- application deadline ----------------
_MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}
_DL_KEY = re.compile(r"(last date(?: to apply| of application| for applications?| of submission)?|apply (?:by|before)|"
                     r"application deadline|applications? close[sd]?(?: on)?|closing date|deadline(?: to apply)?|"
                     r"walk[\s-]?in (?:date|on))", re.I)
_DL_DATES = [
    (re.compile(r"(\d{1,2})(?:st|nd|rd|th)?[\s\-/.,]+([a-z]{3,9})[a-z]*[\s\-/.,]*(\d{4})?", re.I), "dmy"),
    (re.compile(r"([a-z]{3,9})\s+(\d{1,2})(?:st|nd|rd|th)?,?\s*(\d{4})?", re.I), "mdy"),
    (re.compile(r"(\d{4})-(\d{2})-(\d{2})"), "iso"),
    (re.compile(r"(\d{1,2})[/\-.](\d{1,2})[/\-.](\d{2,4})"), "num"),  # Indian DD/MM/YYYY
]


def extract_deadline(text: str) -> str | None:
    """Finds 'Last date to apply: 15 Dec 2026' style deadlines → 'YYYY-MM-DD'."""
    from datetime import date
    if not text:
        return None
    today = date.today()
    for m in _DL_KEY.finditer(text):
        window = text[m.end(): m.end() + 45]
        for rx, kind in _DL_DATES:
            d = rx.search(window)
            if not d:
                continue
            try:
                if kind == "iso":
                    y, mo, da = int(d.group(1)), int(d.group(2)), int(d.group(3))
                elif kind == "num":
                    da, mo, y = int(d.group(1)), int(d.group(2)), int(d.group(3))
                    y = y + 2000 if y < 100 else y
                else:
                    a, b, y = d.group(1), d.group(2), d.group(3)
                    da, mon = (int(a), b) if kind == "dmy" else (int(b), a)
                    mo = _MONTHS.get(mon[:3].lower())
                    if not mo:
                        continue
                    y = int(y) if y else today.year
                result = date(y, mo, da)
                no_year = kind in ("dmy", "mdy") and not d.group(3)
                if no_year and (today - result).days > 60:  # "15th Jan" seen in December → next year
                    result = date(y + 1, mo, da)
                if abs((result - today).days) > 400:
                    continue
                return result.isoformat()
            except (ValueError, TypeError):
                continue
    return None


# ---------------- pay ----------------
def pay_floor_lpa(job: dict):
    """Lower end of the pay range in LPA, from the listed salary (e.g. '12-18 Lacs PA') or Claude's estimate."""
    import json as _j
    txt = (job.get("salary_text") or "")
    m = re.search(r"(\d+(?:\.\d+)?)\s*-\s*(\d+(?:\.\d+)?)\s*(?:lacs?|lakhs?|lpa)", txt, re.I)
    if m:
        return float(m.group(1))
    llm = job.get("llm")
    if isinstance(llm, str):
        try:
            llm = _j.loads(llm)
        except ValueError:
            llm = None
    est = (llm or {}).get("est_base_lpa") if isinstance(llm, dict) else None
    m = re.match(r"\s*(\d+(?:\.\d+)?)", str(est or ""))
    return float(m.group(1)) if m else None


PAY_EXPECTED_LPA = 12  # "around your expected figure" (target base in NCR)


# ---------------- priority ----------------
PRIORITY_LABEL = {1: "Top priority", 2: "Good match", 3: "Low match"}
MATCH_SCORE = 55


def priority(final_score, tier, pay_lpa, exp_min, verdict=None) -> int:
    """1 = stable (tier 1/2) or well-paying company AND matches your experience/skills;
    2 = matches, but tier 3 / unknown company with no pay signal; 3 = weak match."""
    matches = (final_score or 0) >= MATCH_SCORE and (exp_min is None or exp_min <= 3) and verdict != "skip"
    if not matches:
        return 3
    if tier in (1, 2) or (pay_lpa is not None and pay_lpa >= PAY_EXPECTED_LPA):
        return 1
    return 2


# ---------------- main ----------------
def score_job(job: dict, company: dict | None, current_company_key: str = "") -> dict:
    """Returns dict(rule_score, breakdown, flags, reject, exp_min, exp_max, loc_class)."""
    title = job.get("title") or ""
    desc = job.get("description") or ""
    text = f"{title}\n{desc}"
    breakdown, flags = [], []
    reject = None

    if current_company_key and job.get("company_key") == current_company_key:
        reject = "Your current employer"
    if AGGREGATORS.search(job.get("company") or ""):
        reject = reject or "Job aggregator (not the actual employer)"

    tpts, tlabel = title_points(title)
    if tpts is None:
        reject = reject or tlabel
        tpts = 0
    breakdown.append([tlabel, tpts])

    loc_class = classify_location(job.get("location"), job.get("remote"), desc)
    if loc_class == "abroad":
        reject = reject or "Outside India"
    lpts = LOC_POINTS.get(loc_class, 0)
    breakdown.append([f"Location: {LOC_LABEL.get(loc_class, loc_class)}", lpts])

    meta = job.get("meta") or {}
    lo, hi = extract_experience(f"{title}\n{desc}")
    epts, elabel = experience_points(lo)
    if epts is None:
        reject = reject or elabel
        epts = 0
    seniority = (meta.get("seniority") or "").lower()
    if seniority in ("director", "executive"):
        reject = reject or f"Seniority: {seniority}"
    elif seniority in ("entry level", "associate"):
        epts += 3
        elabel += f" · {seniority}"
    breakdown.append([elabel, epts])

    spts, matched, weight, mismatches = stack_points(text)
    breakdown.append([f"Stack match: {', '.join(matched[:8]) or 'none'}", spts])

    age = days_ago(job.get("posted_at"))
    if age is None:
        fpts, flabel = 5, "Posting date unknown"
    else:
        fpts = 10 if age <= 3 else 8 if age <= 7 else 5 if age <= 14 else 2 if age <= 21 else 0
        flabel = f"Posted {age}d ago"
    breakdown.append([flabel, fpts])

    score = tpts + lpts + epts + spts + fpts

    tl = title.lower()
    if TITLE_SENIOR.search(tl):
        score -= 15
        breakdown.append(["'Senior' in title", -15])
    elif TITLE_MID.search(tl):
        score -= 4
        breakdown.append(["SDE-2 level title", -4])
    m = TITLE_STACK_MISMATCH.search(tl)
    if m:
        score -= 12
        breakdown.append([f"Title stack mismatch ({m.group(0)})", -12])
    elif len(mismatches) >= 2 and weight < 10:
        score -= 12
        breakdown.append([f"Primary stack looks like {', '.join(mismatches[:3])}", -12])

    lflags, red, agency, multicity = legitimacy(job, desc)
    if meta.get("consultant") and not agency:  # Naukri marks consultant/agency postings
        agency = True
        lflags.append("Likely staffing agency")
    flags += lflags
    if red:
        score -= 40
        breakdown.append(["Scam red flag", -40])
        reject = reject or "Scam red flags: " + ", ".join(f for f in lflags if f not in ("Likely staffing agency", "Multi-city spam title"))
    if agency:
        score -= 5
        breakdown.append(["Staffing agency", -5])
    if multicity:  # one opening re-posted under many titles/cities by an agency → hide entirely
        score -= 20
        breakdown.append(["Multi-city spam title", -20])
        reject = reject or "Multi-city agency spam posting"

    if meta.get("recommended"):  # the portal itself matched this job to your profile/preferences
        score += 5
        breakdown.append([f"Recommended for your profile ({meta['recommended']})", 5])
        flags.append("Profile match")
    if meta.get("top_applicant"):
        score += 5
        breakdown.append(["LinkedIn: you'd be a top applicant", 5])
        flags.append("Top applicant")
    if meta.get("under_10"):
        score += 5
        breakdown.append(["Under 10 applicants on LinkedIn (high reply chance)", 5])
        flags.append("Under 10 applicants")
    if meta.get("in_network"):
        score += 4
        breakdown.append(["In your LinkedIn network (ask for a referral)", 4])
        flags.append("In your network")
    ac = meta.get("apply_count")
    if isinstance(ac, int) and ac < 50:
        score += 3
        breakdown.append([f"Only {ac} applicants on Naukri", 3])
        flags.append(f"{ac} applicants")

    if job.get("source_kind") == "ats":
        score += 3
        breakdown.append(["Verified: company's own careers page", 3])

    # Company stability and pay. Tier 1/2 = stable → strongest boost. A tier 3 / unknown company that pays
    # around your expected figure is treated like tier 2 (well-paying startups are welcome).
    tier = (company or {}).get("tier")
    lo_pay = pay_floor_lpa(job)
    pays_ok = lo_pay is not None and lo_pay >= PAY_EXPECTED_LPA
    if tier == 1:
        score += 10
        breakdown.append(["Tier 1 company (stable)", 10])
    elif tier == 2:
        score += 6
        breakdown.append(["Tier 2 company (established)", 6])
    elif pays_ok:
        score += 4
        breakdown.append([f"{'Tier 3' if tier == 3 else 'Unrated'} company, but pays ~{lo_pay:g}+ LPA (treated like tier 2)", 4])
    elif tier == 3:
        score -= 3
        breakdown.append(["Tier 3 company (early stage)", -3])
    if lo_pay is not None and lo_pay >= 15:
        score += 6
        breakdown.append([f"Pays well (~{lo_pay:g}+ LPA)", 6])
    elif pays_ok:
        score += 3
        breakdown.append([f"Pays ~{lo_pay:g}+ LPA (around your expectation)", 3])

    cl = meta.get("cover_letter")
    if cl is None and COVER_REQ.search(desc):
        cl = "required"
    if cl == "required":
        flags.append("Cover letter required")
    elif cl == "optional":
        flags.append("Cover letter optional")

    if len(desc) < 200:
        # Title-only scores are unreliable (no experience/stack info) — keep them below described jobs.
        flags.append("No description yet")
        if score > 55:
            breakdown.append(["No description yet — score capped at 55", 55 - score])
            score = 55

    apply_by = meta.get("apply_by") or extract_deadline(desc)

    return {
        "apply_by": apply_by,
        "rule_score": max(0, min(100, score)),
        "breakdown": breakdown,
        "flags": flags,
        "reject": reject,
        "exp_min": lo,
        "exp_max": hi,
        "loc_class": loc_class,
    }
