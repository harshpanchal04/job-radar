"""Telegram group -> job items (personal section, encrypted with TG_PASSPHRASE). Reuses tg-jobs parsing rules."""
import asyncio, json, os, re
from datetime import timedelta
from .common import NOW, iso, item, hid, job_features
from . import tgparse as P

DAYS = int(os.environ.get("TG_DAYS", "30"))


async def _fetch():
    from telethon import TelegramClient
    from telethon.sessions import StringSession
    cli = TelegramClient(StringSession(os.environ["TG_SESSION"]), int(os.environ["TG_API_ID"]), os.environ["TG_API_HASH"])
    await cli.connect()
    if not await cli.is_user_authorized():
        raise SystemExit("telegram: session not authorized")
    g = os.environ["TG_GROUP"]
    ent = None
    async for d in cli.iter_dialogs():  # StringSession has no entity cache: resolve via dialogs
        if str(d.id) == g or str(d.entity.id) == g.replace("-100", "", 1) or (d.name or "") == g:
            ent = d.entity
            break
    if ent is None:
        raise SystemExit("telegram: group not found in dialogs")
    msgs = []
    async for m in cli.iter_messages(ent, offset_date=NOW - timedelta(days=DAYS), reverse=True):
        if (m.message or "").strip():
            links = [e.url for e in (m.entities or []) if getattr(e, "url", None)]
            if m.reply_markup and getattr(m.reply_markup, "rows", None):
                links += [b.url for r in m.reply_markup.rows for b in r.buttons if getattr(b, "url", None)]
            msgs.append(dict(id=m.id, date=m.date.isoformat(), text=m.message.strip(), links=links))
    await cli.disconnect()
    return msgs


def parse(msgs):
    agg = {}
    for m in msgs:
        blocks = P.split_blocks(m["text"])
        for b in blocks:
            f = P.fields_of(b)
            if not f.get("company") or not f.get("role"):
                continue
            key = P.norm_key(f["company"], f["role"])
            urls = [u.rstrip(".,;)") for u in re.findall(r"https?://[^\s)\]>\"']+", b)]
            if len(blocks) == 1:
                urls += [u for u in m["links"] if u not in urls]
            emails = re.findall(r"[\w.+-]+@[\w-]+\.[\w.-]+", b)
            if key in agg:
                agg[key]["reposts"] += 1
                continue
            agg[key] = dict(f=f, body=b, urls=urls, emails=emails, date=m["date"], reposts=0)
    out = []
    for key, r in agg.items():
        f = r["f"]
        years, anyb = P.batches(f.get("batch"))
        cities = P.cities(f.get("location"))
        mo_lo, mo_hi, lpa_lo, lpa_hi, ppo = P.comp(f.get("comp"))
        emin, _ = P.experience(f.get("experience") or P.experience_from_body(r["body"]))
        cat = P.category(f["role"])
        feat = job_features(f["role"], r["body"], ", ".join(cities))
        apply = []
        for u in r["urls"]:
            k = P.classify_link(u)
            if k:
                apply.append(dict(kind={"form": "form", "jd": "ats", "other": "link"}.get(k, k), url=u))
        apply += [dict(kind="email", url="mailto:" + e.rstrip(".")) for e in r["emails"]]
        intern = feat["kind"] == "intern" or f.get("comp_kind") == "stipend"
        pay = None
        if mo_hi:
            pay = dict(text=f.get("comp"), monthly=mo_hi) if intern else dict(text=f.get("comp"), lpa=lpa_hi)
        out.append(item(id="t-" + hid(key), src="telegram", title=f["role"], org=f["company"],
                        url=(apply[0]["url"] if apply else ""), apply=apply, posted=iso(r["date"]),
                        location=f.get("location") or "", loc=feat["loc"], tracks=feat["tracks"] or ([cat] if cat else []),
                        early=True, senior=False, nontech=(cat in ("non-tech", "product", "design") or feat["nontech"]), kind="intern" if intern else "fulltime",
                        exp=emin, batch=years + (["any"] if anyb else []), pay=pay, tier=0,
                        body=r["body"][:900], meta=dict(reposts=r["reposts"], category=cat, ppo=ppo)))
    return out


def run():
    need = ("TG_SESSION", "TG_API_ID", "TG_API_HASH", "TG_GROUP")
    if not all(os.environ.get(k) for k in need):
        print("telegram: secrets missing, skipped")
        return []
    msgs = asyncio.run(_fetch())
    items = parse(msgs)
    print(f"telegram: {len(msgs)} messages -> {len(items)} jobs")
    return items
