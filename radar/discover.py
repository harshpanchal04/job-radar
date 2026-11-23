"""Find each company's public job board (Greenhouse / Lever / Ashby / SmartRecruiters) by probing slugs.
Run weekly or on demand: python -m radar.discover [extra_names.csv]. Writes data/companies.json.
Seeds: data/seed_companies.json (name, tier) + YC companies hiring in India + manual Workday tenants."""
import json, re
from .common import DATA, http_json, pmap

TIER_OF = {"T1+": 3, "T1": 3, "T1-T2": 2, "T2-T1": 2, "T2": 1, "T3-T2": 1}

WORKDAY = [  # verified tenants (public cxs endpoint)
    dict(name="NVIDIA", ats="workday", host="nvidia.wd5.myworkdayjobs.com", tenant="nvidia", site="NVIDIAExternalCareerSite", tier=3),
    dict(name="Cisco", ats="workday", host="cisco.wd5.myworkdayjobs.com", tenant="cisco", site="Cisco_Careers", tier=2),
]


def candidates(name):
    base = re.sub(r"\s*\(.*?\)", "", name).strip().lower()
    base = re.sub(r"\b(inc|labs?|technologies|technology|ai|india|global|group|the)\b\.?", lambda m: m.group(0), base)
    words = re.findall(r"[a-z0-9]+", base)
    out = ["".join(words), "-".join(words)]
    trimmed = [w for w in words if w not in ("inc", "technologies", "technology", "india", "the", "group", "global")]
    out += ["".join(trimmed), "-".join(trimmed)]
    if len(trimmed) > 1:
        out.append(trimmed[0])
    return list(dict.fromkeys(s for s in out if len(s) >= 3))


def probe(entry):
    name = entry["name"]
    for slug in entry.get("slugs") or candidates(name):
        d = http_json(f"https://api.ashbyhq.com/posting-api/job-board/{slug}")
        if d and d.get("jobs"):
            return dict(entry, ats="ashby", slug=slug, n=len(d["jobs"]))
        d = http_json(f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs")
        if d and d.get("jobs"):
            return dict(entry, ats="greenhouse", slug=slug, n=len(d["jobs"]))
        d = http_json(f"https://api.lever.co/v0/postings/{slug}?mode=json&limit=1")
        if isinstance(d, list) and d:
            return dict(entry, ats="lever", slug=slug, n=None)
        d = http_json(f"https://api.smartrecruiters.com/v1/companies/{slug}/postings?limit=1")
        if d and d.get("totalFound"):
            return dict(entry, ats="smartrecruiters", slug=slug, n=d["totalFound"])
    return dict(entry, ats=None)


def main():
    seeds = json.loads((DATA / "seed_companies.json").read_text())
    yc = http_json("https://yc-oss.github.io/api/companies/hiring.json") or []
    for c in yc:
        if re.search(r"india|bengaluru|bangalore", str(c.get("all_locations")), re.I):
            seeds.append(dict(name=c["name"], tier=2, src="yc", slugs=[c.get("slug")] if c.get("slug") else None))
    seen, uniq = set(), []
    for s in seeds:
        k = re.sub(r"[^a-z0-9]", "", s["name"].lower())
        if k and k not in seen:
            seen.add(k)
            uniq.append({k2: v for k2, v in s.items() if v is not None})
    res = pmap(probe, uniq, workers=24)
    found = [r for r in res if r.get("ats")] + WORKDAY
    for r in found:
        r.pop("slugs", None)
    (DATA / "companies.json").write_text(json.dumps(sorted(found, key=lambda r: (-r.get("tier", 1), r["name"])), indent=1))
    miss = [r["name"] for r in res if not r.get("ats")]
    (DATA / "companies_unmatched.txt").write_text("\n".join(sorted(miss)))
    by = {}
    for r in found:
        by[r["ats"]] = by.get(r["ats"], 0) + 1
    print(f"probed {len(uniq)} companies -> {len(found)} boards {by}; unmatched {len(miss)}")


if __name__ == "__main__":
    main()
