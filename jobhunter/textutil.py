import html as _html
import re
from datetime import datetime, timedelta, timezone

from bs4 import BeautifulSoup

BROWSER_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"
)


def html_to_text(s: str | None) -> str:
    if not s:
        return ""
    if "&lt;" in s:  # Greenhouse double-escapes its HTML
        s = _html.unescape(s)
    soup = BeautifulSoup(s, "html.parser")
    for br in soup.find_all("br"):
        br.replace_with("\n")
    for li in soup.find_all("li"):
        li.insert_before("\n• ")
    for tag in soup.find_all(["p", "div", "h1", "h2", "h3", "h4", "h5", "ul", "ol", "tr"]):
        tag.insert_after("\n")
    text = soup.get_text()
    text = text.replace("\xa0", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r" *\n *", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


_SUFFIX = re.compile(
    r"\b(private|pvt|limited|ltd|inc|incorporated|llp|llc|corp|corporation|co|company|"
    r"technologies|technology|solutions|services|software|india|group|labs|global|the|plc|gmbh)\b"
)


def company_key(name: str | None) -> str:
    if not name:
        return ""
    s = name.lower()
    s = re.sub(r"\(.*?\)", " ", s)
    s = re.sub(r"\s+(in|of)\s+india\b", " ", s)  # "Accenture in India", "WSP in India"
    s = s.replace("&", " and ")
    s = re.sub(r"[^a-z0-9+ ]", " ", s)
    base = re.sub(r"\s+", " ", s).strip()
    stripped = re.sub(r"\s+", " ", _SUFFIX.sub(" ", s)).strip()
    return stripped or base


def title_key(title: str | None) -> str:
    s = (title or "").lower()
    s = re.sub(r"\(.*?\)|\[.*?\]", " ", s)
    s = re.sub(r"[^a-z0-9+#. ]", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def iso_date(dt: datetime | None) -> str | None:
    if not dt:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%d")


def parse_any_date(v) -> str | None:
    """Accepts ISO strings, epoch millis, or Workday-style 'Posted 3 Days Ago'."""
    if v is None or v == "":
        return None
    if isinstance(v, (int, float)):
        ts = v / 1000 if v > 1e11 else v
        return iso_date(datetime.fromtimestamp(ts, tz=timezone.utc))
    s = str(v).strip()
    m = re.match(r"(\d{4}-\d{2}-\d{2})", s)
    if m:
        return m.group(1)
    low = s.lower()
    now = datetime.now(timezone.utc)
    if "today" in low or "just" in low or "hour" in low or "minute" in low:
        return iso_date(now)
    if "yesterday" in low:
        return iso_date(now - timedelta(days=1))
    m = re.search(r"(\d+)\+?\s*(day|week|month)", low)
    if m:
        n = int(m.group(1))
        mult = {"day": 1, "week": 7, "month": 30}[m.group(2)]
        return iso_date(now - timedelta(days=n * mult))
    return None


def days_ago(iso: str | None) -> int | None:
    if not iso:
        return None
    try:
        d = datetime.strptime(iso[:10], "%Y-%m-%d").replace(tzinfo=timezone.utc)
    except ValueError:
        return None
    return max(0, (datetime.now(timezone.utc) - d).days)
