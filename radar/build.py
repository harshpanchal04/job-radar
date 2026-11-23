"""Orchestrator: run every source, merge, mark first-seen, encrypt, write the static site to out/.
Shared bundle (SITE_PASSPHRASE): boards, hn, programs, opps. Personal bundle (TG_PASSPHRASE): telegram."""
import json, os, shutil, sys, time
from .common import ROOT, OUT, STATE, now_iso, age_days, load_json, save_json
from . import boards, hn, programs, opps, telegram_src, digest, liveness
from .crypto import encrypt


def safe(name, fn):
    t = time.time()
    try:
        r = fn()
        return r, dict(ok=True, n=len(r), secs=round(time.time() - t, 1))
    except SystemExit as e:
        print(f"{name}: {e}")
    except Exception as e:  # keep the site alive when one source breaks
        print(f"{name}: FAILED {type(e).__name__}: {e}")
    return [], dict(ok=False, n=0, secs=round(time.time() - t, 1))


def main():
    only = set(sys.argv[1:])
    runs = {"boards": boards.run, "hn": hn.run, "programs": programs.run, "opps": opps.run, "telegram": telegram_src.run}
    res, health = {}, {}
    for k, fn in runs.items():
        if only and k not in only:
            res[k], health[k] = [], dict(ok=None, n=0, secs=0)
            continue
        res[k], health[k] = safe(k, fn)

    for name, fn in (("liveness", lambda: liveness.apply_checks(res["telegram"]) or []),
                     ("reports", lambda: liveness.apply_reports([i for v in res.values() for i in v]) or [])):
        safe(name, fn)

    seen = load_json(STATE / "seen.json", {})
    for items in res.values():
        for i in items:
            i["first_seen"] = seen.setdefault(i["id"], i.get("first_seen") or now_iso())
    seen = {k: v for k, v in seen.items() if age_days(v) <= 60}
    save_json(STATE / "seen.json", seen)

    meta = dict(generated=now_iso(), health=health, v=1, repo=os.environ.get("GITHUB_REPOSITORY", ""))
    shared = dict(meta=meta, items=res["boards"] + res["hn"] + res["programs"] + res["opps"])
    personal = dict(meta=meta, items=res["telegram"])

    if OUT.exists():
        shutil.rmtree(OUT)
    shutil.copytree(ROOT / "site", OUT)
    sp, tp = os.environ.get("SITE_PASSPHRASE"), os.environ.get("TG_PASSPHRASE")
    if not sp:
        raise SystemExit("SITE_PASSPHRASE missing")
    (OUT / "data.enc").write_text(json.dumps(encrypt(shared, sp)))
    if tp and personal["items"]:
        (OUT / "tg.enc").write_text(json.dumps(encrypt(personal, tp, "personal")))
    (OUT / "status.json").write_text(json.dumps(dict(generated=meta["generated"], ok={k: v["ok"] for k, v in health.items()})))
    (STATE / "last-run.txt").write_text(meta["generated"] + "\n")
    if os.environ.get("RADAR_DEBUG_PLAIN"):  # local only: unencrypted copy for inspection, never deployed by CI
        (ROOT / "plain.json").write_text(json.dumps(dict(shared=shared, personal=personal), ensure_ascii=False))
    digest.send(shared["items"] + personal["items"])
    print("built:", {k: v["n"] for k, v in health.items()})


if __name__ == "__main__":
    main()
