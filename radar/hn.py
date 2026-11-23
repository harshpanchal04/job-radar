"""HN 'Ask HN: Who is hiring?' (monthly, founder-posted). Keep early-career or India/remote-global technical roles."""
import re
from .common import http_json, iso, strip_html, hid, item, job_features, age_days


def run():
    s = http_json("https://hn.algolia.com/api/v1/search_by_date?tags=story,author_whoishiring&query=%22who%20is%20hiring%22&hitsPerPage=2")
    hits = [h for h in (s or {}).get("hits", []) if "who is hiring" in h.get("title", "").lower()]
    if not hits:
        print("hn: no thread"); return []
    sid = hits[0]["objectID"]
    d = http_json(f"https://hn.algolia.com/api/v1/search?tags=comment,story_{sid}&hitsPerPage=1000") or {}
    out = []
    for c in d.get("hits", []):
        if c.get("parent_id") != int(sid) or not c.get("comment_text"):
            continue
        text = strip_html(c["comment_text"], 3000)
        head = text.split("\n", 1)[0]
        parts = [p.strip() for p in head.split("|")]
        org = parts[0][:60] if parts else "HN"
        role = next((p for p in parts[1:] if re.search(r"engineer|developer|intern|scientist|research|swe|sde|ml|ai|data|devops|sre", p, re.I)), "")
        f = job_features(role or head, text, head, remote_flag=bool(re.search(r"\bremote\b", head, re.I)))
        early = f["early"] or bool(re.search(r"\b(intern|new grad|junior|entry[- ]level|graduate)\b", text, re.I))
        geo = set(f["loc"]) & {"blr", "india", "remote-global"}
        if f["nontech"] or not (early or geo) or not f["tracks"]:
            continue
        url = next(iter(re.findall(r"https?://[^\s)<>\"']+", text)), f"https://news.ycombinator.com/item?id={c['objectID']}")
        out.append(item(id="h-" + c["objectID"], src="hn", title=(role or head)[:140], org=org, url=url,
                        apply=[dict(kind="link", url=url), dict(kind="hn", url=f"https://news.ycombinator.com/item?id={c['objectID']}")],
                        posted=iso(c.get("created_at")), location=head[:160], body=text[:1500], tier=1,
                        **dict(f, early=early)))
    print(f"hn: thread {sid} -> {len(out)} roles")
    return out
