"""Is the post still open? Free checks, cached in state/liveness.json.
- Company-board jobs: the board is re-read every run, so a missing job is closed by construction (nothing to do here).
- Telegram posts (last 14 days): check the apply link. Closed Google Form, ATS job removed, 404/410, 'position filled'.
- Community reports: GitHub issues titled 'closed: <item-id>' (counted per distinct reporter)."""
import json, os, re
from .common import STATE, http, http_json, pmap, age_days, now_iso, hid

CLOSED_TEXT = re.compile(r"no longer accepting responses|is not accepting responses|(job|position|posting|role) (is )?(no longer|not) "
                         r"(available|active|open)|has been (closed|filled)|this job (has )?expired|page (you|you're) looking for", re.I)
RECHECK_HOURS = 12
MAX_CHECKS = 400


def check_url(url):
    m = re.search(r"greenhouse\.io/(?:embed/job_app\?for=)?([\w-]+)/jobs/(\d+)", url)
    if m:
        st, _ = http(f"https://boards-api.greenhouse.io/v1/boards/{m.group(1)}/jobs/{m.group(2)}")
        return "closed" if st == 404 else "open" if st == 200 else "unknown"
    m = re.search(r"lever\.co/([^/]+)/([0-9a-f-]{36})", url)
    if m:
        st, _ = http(f"https://api.lever.co/v0/postings/{m.group(1)}/{m.group(2)}")
        return "closed" if st == 404 else "open" if st == 200 else "unknown"
    m = re.search(r"ashbyhq\.com/([^/]+)/([0-9a-f-]{36})", url)
    if m:
        d = http_json(f"https://api.ashbyhq.com/posting-api/job-board/{m.group(1)}")
        if d is None:
            return "unknown"
        return "open" if any(j.get("id") == m.group(2) for j in d.get("jobs", [])) else "closed"
    st, body = http(url, headers={"Accept": "text/html"}, timeout=15, retries=1)
    if st in (404, 410):
        return "closed"
    if st == 401:  # sign-in-only Google Form: can't tell
        return "unknown"
    if st == 200:
        return "closed" if CLOSED_TEXT.search(body[:300000].decode("utf-8", "replace")) else "open"
    return "unknown"


def apply_checks(items):
    cache = json.loads((STATE / "liveness.json").read_text()) if (STATE / "liveness.json").exists() else {}
    todo = []
    for i in items:
        if i["src"] != "telegram" or age_days(i.get("posted")) > 14:
            continue
        link = next((a["url"] for a in i.get("apply", []) if a["kind"] in ("form", "ats", "link")), None)
        if not link:
            continue
        k = hid(link)
        c = cache.get(k)
        if not c or c["status"] == "unknown" or age_days(c["checked"]) * 24 > RECHECK_HOURS:
            todo.append((k, link))
        i.setdefault("meta", {})["link_key"] = k
    todo = todo[:MAX_CHECKS]
    for (k, _), st in zip(todo, pmap(lambda t: check_url(t[1]), todo, workers=16)):
        prev = cache.get(k, {})
        cache[k] = dict(status=st if st != "unknown" else prev.get("status", "unknown"), checked=now_iso(),
                        closed_at=prev.get("closed_at") or (now_iso() if st == "closed" else None))
    for i in items:
        c = cache.get(i.get("meta", {}).get("link_key"))
        if c and c["status"] == "closed":
            i["meta"]["closed"] = dict(by="link", at=c.get("closed_at"))
    cache = {k: v for k, v in cache.items() if age_days(v["checked"]) <= 30}
    (STATE / "liveness.json").write_text(json.dumps(cache))
    n = sum(1 for i in items if i.get("meta", {}).get("closed"))
    print(f"liveness: checked {len(todo)} links, {n} posts closed")


def apply_reports(items):
    """Count 'closed: <id>' issues per item (distinct reporters). REPORTERS (comma list) restricts who counts."""
    repo, tok = os.environ.get("GITHUB_REPOSITORY"), os.environ.get("GITHUB_TOKEN")
    if not repo or not tok:
        return
    allow = {u.strip().lower() for u in os.environ.get("REPORTERS", "").split(",") if u.strip()}
    hdr = {"Authorization": f"Bearer {tok}", "Accept": "application/vnd.github+json"}
    by_id, to_close = {}, []
    for page in range(1, 6):
        d = http_json(f"https://api.github.com/repos/{repo}/issues?state=all&per_page=100&page={page}&sort=created&direction=desc", headers=hdr)
        if not d:
            break
        for iss in d:
            m = re.match(r"\s*closed:\s*([a-z]-[0-9a-z]+)", iss.get("title", ""), re.I)
            if not m or "pull_request" in iss:
                continue
            user = (iss.get("user") or {}).get("login", "").lower()
            if allow and user not in allow:
                continue
            by_id.setdefault(m.group(1), set()).add(user)
            if iss.get("state") == "open":
                to_close.append(iss["number"])
        if len(d) < 100:
            break
    for i in items:
        if i["id"] in by_id:
            i.setdefault("meta", {})["reports"] = len(by_id[i["id"]])
    for num in to_close[:50]:  # tidy: close processed report issues (counts persist; we read state=all)
        http(f"https://api.github.com/repos/{repo}/issues/{num}", headers=hdr, data={"state": "closed", "state_reason": "completed"}, method="PATCH")
    print(f"reports: {sum(len(v) for v in by_id.values())} reports on {len(by_id)} items")
