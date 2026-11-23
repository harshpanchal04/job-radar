"""Company job boards: Greenhouse, Lever, Ashby, SmartRecruiters, Workday. Exact posting timestamps."""
import re
from .common import (DATA, http_json, pmap, iso, age_days, strip_html, job_features, item, hid, now_iso)

KEEP_DAYS = 30


def _gh(c):
    d = http_json(f"https://boards-api.greenhouse.io/v1/boards/{c['slug']}/jobs?content=true")
    for j in (d or {}).get("jobs", []):
        yield dict(title=j.get("title"), url=j.get("absolute_url"), posted=iso(j.get("first_published") or j.get("updated_at")),
                   location=(j.get("location") or {}).get("name", ""), body=strip_html(j.get("content", ""), 4000),
                   remote=False, pay=None, ext=j.get("id"))


def _lever(c):
    d = http_json(f"https://api.lever.co/v0/postings/{c['slug']}?mode=json")
    for j in d or []:
        cat = j.get("categories") or {}
        loc = ", ".join(filter(None, [cat.get("location")] + (cat.get("allLocations") or [])))
        sal = j.get("salaryRange") or {}
        pay = dict(min=sal.get("min"), max=sal.get("max"), cur=sal.get("currency"), unit=sal.get("interval")) if sal.get("max") else None
        yield dict(title=j.get("text"), url=j.get("hostedUrl"), posted=iso(j.get("createdAt")), location=loc,
                   body=(j.get("descriptionPlain") or "")[:4000], remote=(j.get("workplaceType") == "remote"),
                   pay=pay, ext=j.get("id"), team=cat.get("team"))


def _ashby(c):
    d = http_json(f"https://api.ashbyhq.com/posting-api/job-board/{c['slug']}?includeCompensation=true")
    for j in (d or {}).get("jobs", []):
        if j.get("isListed") is False:
            continue
        locs = [j.get("location") or ""] + [s.get("location", "") for s in (j.get("secondaryLocations") or [])]
        comp = (j.get("compensation") or {}).get("compensationTierSummary")
        yield dict(title=j.get("title"), url=j.get("jobUrl"), posted=iso(j.get("publishedAt")), location=", ".join(filter(None, locs)),
                   body=(j.get("descriptionPlain") or "")[:4000], remote=bool(j.get("isRemote")),
                   pay=dict(text=comp) if comp else None, ext=j.get("id"), team=j.get("team"))


def _smart(c):
    d = http_json(f"https://api.smartrecruiters.com/v1/companies/{c['slug']}/postings?limit=100")
    for j in (d or {}).get("content", []):
        loc = j.get("location") or {}
        yield dict(title=j.get("name"), url=f"https://jobs.smartrecruiters.com/{c['slug']}/{j.get('id')}",
                   posted=iso(j.get("releasedDate")), location=", ".join(filter(None, [loc.get("city"), loc.get("country")])),
                   body="", remote=bool(loc.get("remote")), pay=None, ext=j.get("id"))


def _workday(c):
    base = f"https://{c['host']}/wday/cxs/{c['tenant']}/{c['site']}/jobs"
    for q in ("India", "intern", "graduate"):
        d = http_json(base, data={"appliedFacets": {}, "limit": 20, "offset": 0, "searchText": q})
        for j in (d or {}).get("jobPostings", []):
            po = (j.get("postedOn") or "").lower()
            m = re.search(r"(\d+)\+? days? ago", po)
            days = 0 if "today" in po else 1 if "yesterday" in po else int(m.group(1)) if m else 60
            from datetime import timedelta
            from .common import NOW
            yield dict(title=j.get("title"), url=f"https://{c['host']}/{c['site']}{j.get('externalPath', '')}",
                       posted=(NOW - timedelta(days=days)).isoformat(timespec="seconds"),
                       location=j.get("locationsText", ""), body="", remote=False, pay=None, ext=j.get("externalPath"))


ADAPTERS = {"greenhouse": _gh, "lever": _lever, "ashby": _ashby, "smartrecruiters": _smart, "workday": _workday}


def relevant(f, posted):
    """Keep: fresh, technical, not senior, and (early-career OR located India/remote)."""
    if age_days(posted) > KEEP_DAYS or f["nontech"] or not f["tracks"]:
        return False
    if f["senior"] and not f["early"]:
        return False
    return f["early"] or bool(set(f["loc"]) & {"blr", "india", "remote-global"})


def fetch_company(c):
    out, err = [], None
    try:
        for j in ADAPTERS[c["ats"]](c):
            if not j.get("title") or not j.get("url"):
                continue
            f = job_features(j["title"], j.get("body", ""), j.get("location", ""), j.get("remote"))
            if not relevant(f, j["posted"]):
                continue
            if f["exp"] is not None and f["exp"] >= 3 and not f["early"]:
                continue
            out.append(item(id="b-" + hid(c["ats"], c.get("slug") or c.get("tenant"), j.get("ext") or j["url"]), src="board",
                            title=j["title"], org=c["name"], url=j["url"], apply=[dict(kind="ats", url=j["url"])],
                            posted=j["posted"], location=j.get("location", ""), pay=j.get("pay"), tier=c.get("tier", 1),
                            body=(j.get("body") or "")[:900], meta=dict(ats=c["ats"], team=j.get("team")), **f))
    except Exception as e:  # one broken board must not kill the run
        err = f"{c['name']}: {type(e).__name__}"
    return out, err


def run():
    companies = [c for c in (DATA / "companies.json").exists() and __import__("json").loads((DATA / "companies.json").read_text()) or []
                 if c.get("ats") in ADAPTERS]
    res = pmap(fetch_company, companies, workers=24)
    items = [i for r, _ in res for i in r]
    errs = [e for _, e in res if e]
    print(f"boards: {len(companies)} companies -> {len(items)} relevant jobs ({len(errs)} errors)")
    return items
