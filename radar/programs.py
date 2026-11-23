"""Residency / fellowship / program page watcher. Diffs only 'signal lines' (apply/deadline/open/cohort/year mentions)
so cosmetic page changes don't create noise. State: state/programs.json."""
import json, re
from .common import DATA, STATE, http, strip_html, hid, item, now_iso, pmap

SIGNAL = re.compile(r"(appl(y|ication)s?|deadline|now open|open(ing)? (soon|now)|cohort|batch|register|registration|closes?|"
                    r"\b20(26|27)\b|summer|winter|call for)", re.I)
OPEN = re.compile(r"(applications? (are )?(now )?open|apply now|now accepting|registration (is )?open|open for applications)", re.I)
CLOSED = re.compile(r"(applications? (are )?(now )?closed|not (currently )?accepting|closed for 20)", re.I)


def check(p):
    st, b = http(p["url"], headers={"Accept": "text/html"}, timeout=25)
    if st != 200:
        return p, None
    text = strip_html(b.decode("utf-8", "replace"))
    lines = sorted({re.sub(r"\s+", " ", l).strip()[:220] for l in re.split(r"[\n.]", text) if 12 < len(l) < 400 and SIGNAL.search(l)})
    return p, lines


def run():
    progs = json.loads((DATA / "programs.json").read_text())
    st = json.loads((STATE / "programs.json").read_text()) if (STATE / "programs.json").exists() else {}
    out = []
    for p, lines in pmap(check, progs, workers=12):
        k = hid(p["url"])
        prev = st.get(k, {})
        if lines is None:
            status, added = prev.get("status", "unreachable"), []
            lines = prev.get("lines", [])
        else:
            added = [l for l in lines if l not in set(prev.get("lines", []))] if prev else []
            joined = " ".join(lines)
            status = "open" if OPEN.search(joined) and not CLOSED.search(joined) else "closed" if CLOSED.search(joined) else "watching"
        changed = bool(added)
        st[k] = dict(lines=lines[:80], status=status, last_change=now_iso() if changed or not prev else prev.get("last_change"),
                     added=added[:8] if changed else prev.get("added", []))
        out.append(item(id="p-" + k, src="program", cat="program", title=p["name"], org=p.get("org", ""), url=p["url"],
                        apply=[dict(kind="link", url=p["url"])], posted=st[k]["last_change"], tags=[p.get("cat", "program")] + p.get("tags", []),
                        summary=p.get("note", ""), meta=dict(status=status, added=st[k]["added"], who=p.get("who", "all"))))
    (STATE / "programs.json").write_text(json.dumps(st, ensure_ascii=False))
    print(f"programs: {len(out)} watched, {sum(1 for o in out if o['meta']['status']=='open')} open")
    return out
