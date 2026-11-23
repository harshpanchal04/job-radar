"""Optional Telegram bot digest: top new matches since the last run, sent to your own chat.
Secrets: DIGEST_BOT_TOKEN, DIGEST_CHAT_ID (skipped when absent). Uses the default profile (2026, Bengaluru/remote)."""
import html, os
from .common import http, age_days


def score(i):
    if i["src"] in ("opp", "program"):
        m = i.get("meta", {})
        return (4 if m.get("eligible") in ("yes", "likely") else 0) + (2 if m.get("tech") else 0) + (1 if m.get("funded") in ("full", "likely") else 0)
    s = 3 * i.get("early", False) + 2 * bool(set(i.get("tracks", [])) & {"swe", "backend", "data", "ai", "infra"})
    loc = set(i.get("loc", []))
    s += 3 if "blr" in loc else 2 if "india" in loc else 1 if "remote-global" in loc else 0
    s += 2 * min(i.get("tier", 0), 3) / 3 - 5 * i.get("senior", False) - 5 * (i.get("exp") or 0 >= 3)
    if i["src"] == "telegram" and i.get("batch") and "2026" not in map(str, i["batch"]) and "any" not in i["batch"]:
        s -= 10
    return s


def send(items):
    tok, chat = os.environ.get("DIGEST_BOT_TOKEN"), os.environ.get("DIGEST_CHAT_ID")
    if not tok or not chat:
        return
    fresh = [i for i in items if age_days(i.get("first_seen")) < 0.26 and i["src"] != "program"]
    top = sorted(fresh, key=score, reverse=True)[:6]
    if not top:
        return
    lines = [f"<b>job-radar</b>: {len(fresh)} new since last run"]
    for i in top:
        lines.append(f"• <a href=\"{html.escape(i['url'])}\">{html.escape(i['org'][:40])} | {html.escape(i['title'][:70])}</a>")
    site = os.environ.get("SITE_URL")
    if site:
        lines.append(f"\n<a href=\"{site}\">Open job-radar</a>")
    http(f"https://api.telegram.org/bot{tok}/sendMessage", data={"chat_id": chat, "text": "\n".join(lines),
         "parse_mode": "HTML", "disable_web_page_preview": True})
