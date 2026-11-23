"""Shared helpers: HTTP, item schema, feature extraction (no model, no cost)."""
import hashlib, html, json, re, time, urllib.error, urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA, STATE, OUT = ROOT / "data", ROOT / "state", ROOT / "out"
UA = "Mozilla/5.0 (compatible; job-radar/1.0; personal job feed)"
NOW = datetime.now(timezone.utc)


def now_iso():
    return NOW.isoformat(timespec="seconds")


def http(url, data=None, headers=None, timeout=20, retries=2, method=None):
    h = {"User-Agent": UA, "Accept": "application/json, text/html;q=0.9, */*;q=0.8"}
    h.update(headers or {})
    body = json.dumps(data).encode() if isinstance(data, (dict, list)) else data
    if isinstance(data, (dict, list)):
        h["Content-Type"] = "application/json"
    for i in range(retries + 1):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, data=body, headers=h, method=method), timeout=timeout) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            if e.code in (404, 410, 401, 403, 422):
                return e.code, b""
            if i == retries:
                return e.code, b""
        except Exception:
            if i == retries:
                return 0, b""
        time.sleep(1.5 * (i + 1))
    return 0, b""


def http_json(url, **kw):
    st, b = http(url, **kw)
    if st != 200:
        return None
    try:
        return json.loads(b)
    except ValueError:
        return None


def pmap(fn, items, workers=16):
    with ThreadPoolExecutor(workers) as ex:
        return list(ex.map(fn, items))


def load_json(p, default):
    p = Path(p)
    return json.loads(p.read_text()) if p.exists() else default


def save_json(p, obj):
    Path(p).parent.mkdir(parents=True, exist_ok=True)
    Path(p).write_text(json.dumps(obj, ensure_ascii=False, separators=(",", ":")))


def hid(*parts):
    return hashlib.sha1("|".join(str(p) for p in parts).encode()).hexdigest()[:16]


def strip_html(s, limit=None):
    s = re.sub(r"(?is)<(script|style).*?</\1>", " ", s or "")
    s = re.sub(r"(?i)<br\s*/?>|</p>|</li>|</h\d>", "\n", s)
    s = html.unescape(re.sub(r"<[^>]+>", " ", s))
    s = re.sub(r"[ \t\r\f\v]+", " ", s)
    s = re.sub(r"\n\s*\n+", "\n", s).strip()
    return s[:limit] if limit else s


def iso(ts):
    """epoch seconds/ms or ISO string -> ISO UTC string."""
    if ts is None or ts == "":
        return None
    if isinstance(ts, (int, float)):
        if ts > 1e12:
            ts /= 1000
        return datetime.fromtimestamp(ts, timezone.utc).isoformat(timespec="seconds")
    try:
        return datetime.fromisoformat(str(ts).replace("Z", "+00:00")).astimezone(timezone.utc).isoformat(timespec="seconds")
    except ValueError:
        return None


def age_days(iso_s):
    if not iso_s:
        return 999
    return (NOW - datetime.fromisoformat(iso_s)).total_seconds() / 86400


# ---------------- features ----------------
EARLY = re.compile(r"\b(intern(ship)?s?|new[\s-]?grad(uate)?s?|graduate|grad\b|entry[\s-]?level|early[\s-]?career|junior|jr\.?|"
                   r"campus|university|student|fresher|trainee|apprentice(ship)?|resident|residency|fellow(ship)?|scholar|"
                   r"associate (software|engineer|developer|data|ml)|engineer\s*(i|1)\b|sde\s*-?\s*(i|1)\b|swe\s*-?\s*(i|1)\b|level\s*1|l1\b|"
                   r"2026|2027)\b", re.I)
SENIOR = re.compile(r"\b(senior|sr\.?|staff|principal|lead|leader|head|manager|director|vp|vice president|architect|chief|"
                    r"distinguished|ii|iii|iv|2|3|4|l[4-9])\b", re.I)
NONTECH = re.compile(r"\b(sales|account (executive|manager)|marketing|recruit(er|ing)|talent acquisition|legal|counsel|finance|"
                     r"accountant|payroll|hr\b|people partner|customer success|support specialist|office manager|executive assistant|"
                     r"business development|bdr|sdr|copywriter|content writer|designer|paralegal|procurement|audit|gtm|go-to-market|operations|ops|"
                     r"strategy|partnerships?|communications|public policy|policy|events|community manager|brand|growth marketing|revenue|"
                     r"compliance|risk analyst|treasury|tax|workplace|facilities|chief of staff|founder associate|product manager|"
                     r"product management|product analyst|product owner|product intern|product designer|product research|user research|ux|ui/ux|"
                     r"program manager|project manager|business analyst|research analyst|analyst intern)\b", re.I)
TRACKS = {
    "ai": r"\b(ai|ml|machine learning|deep learning|llm|genai|nlp|computer vision|research (engineer|scientist)|applied scientist|"
          r"data scien\w*|reinforcement|rlhf|inference|model|agents?)\b",
    "backend": r"\b(back[\s-]?end|server|api|distributed|platform engineer|systems?|java|golang|go developer|python developer)\b",
    "data": r"\b(data engineer\w*|analytics engineer|big data|etl|spark|data platform|data infra\w*)\b",
    "infra": r"\b(devops|sre|site reliability|infrastructure|infra|cloud|kubernetes|k8s|platform|security engineer|reliability)\b",
    "frontend": r"\b(front[\s-]?end|react|ui engineer|web developer)\b",
    "mobile": r"\b(android|ios|mobile|flutter)\b",
    "swe": r"\b(software|swe|sde|developer|engineer\w*|programmer|full[\s-]?stack|member of technical staff|mts)\b",
}
TRACK_RX = {k: re.compile(v, re.I) for k, v in TRACKS.items()}
IN_LOC = re.compile(r"\b(india|bengaluru|bangalore|blr|hyderabad|pune|mumbai|delhi|gurgaon|gurugram|noida|chennai|kolkata|ahmedabad)\b", re.I)
BLR = re.compile(r"\b(bengaluru|bangalore|blr)\b", re.I)
REMOTE = re.compile(r"\b(remote|anywhere|work from home|wfh|distributed)\b", re.I)
REMOTE_RESTRICT = re.compile(r"remote[^.\n]{0,25}\b(us|u\.s\.|usa|united states|canada|uk|europe|emea|eu|americas|latam)\b", re.I)
EXP = re.compile(r"(\d{1,2})\s*\+?\s*(?:-|–|to)?\s*(\d{1,2})?\s*\+?\s*(?:years?|yrs?)\b[^.\n]{0,40}?\b(?:experience|exp\b)", re.I)


def track_tags(text):
    tags = [k for k, rx in TRACK_RX.items() if rx.search(text)]
    if tags and tags != ["swe"] and "swe" in tags:
        tags.remove("swe")
    return tags


def loc_tags(loc_text, remote_flag=False):
    t = loc_text or ""
    tags = []
    if BLR.search(t):
        tags.append("blr")
    if IN_LOC.search(t):
        tags.append("india")
    if remote_flag or REMOTE.search(t):
        tags.append("remote-global" if not REMOTE_RESTRICT.search(t) and not tags else "remote")
        if REMOTE_RESTRICT.search(t):
            tags.append("remote-restricted")
    return tags


def exp_min(text):
    best = None
    for m in EXP.finditer(text or ""):
        v = int(m.group(1))
        if v <= 15:
            best = v if best is None else min(best, v)
    return best


def job_features(title, body="", loc_text="", remote_flag=False):
    t = title or ""
    early = bool(EARLY.search(t))
    senior = bool(SENIOR.search(t)) and not re.search(r"\b(intern|new grad|graduate)\b", t, re.I)
    nontech = bool(NONTECH.search(t)) and not TRACK_RX["swe"].search(t)
    tracks = track_tags(t) or track_tags((body or "")[:600])
    em = exp_min(body)
    kind = "intern" if re.search(r"\b(intern|internship|trainee|apprentice)\b", t, re.I) else "fulltime"
    return dict(early=early, senior=senior, nontech=nontech, tracks=tracks, exp=em, kind=kind,
                loc=loc_tags(loc_text, remote_flag))


def item(**kw):
    base = dict(id=None, src=None, cat="job", title="", org="", url="", apply=[], posted=None, first_seen=None,
                location="", loc=[], tracks=[], early=False, senior=False, nontech=False, kind="fulltime", exp=None,
                batch=[], pay=None, tier=0, tags=[], deadline=None, summary="", body="", meta={})
    base.update(kw)
    return base
