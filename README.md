# job-radar

A private, zero-cost feed of fresh internships, new-grad jobs and funded opportunities. GitHub Actions refreshes it every 6 hours, and GitHub Pages serves it as an encrypted static site.

- **Today**: the best new items from every source in the last 24 hours, ranked for *your* profile.
- **Jobs**: early-career and India/remote roles taken directly from ~200 company career boards (Greenhouse, Lever, Ashby, SmartRecruiters, Workday) with exact posting times, plus HN "Who is hiring".
- **Telegram**: parsed referral-group posts. Personal key only.
- **Opportunities**: international fellowships, scholarships, summer schools, competitions and conferences from youth-opportunity sites, filtered for an Indian CS undergrad (rules plus an optional free LLM judge).
- **Programs**: about 30 residency, fellowship and accelerator pages, diffed every run so "applications open" shows up as a change.
- **Saved**: saved and applied items, on your device.

## How privacy works

The site is public, but the data isn't readable. Each run encrypts the data with AES-256-GCM, using a key derived from a passphrase (PBKDF2-SHA256, 600k iterations). Your browser decrypts it locally.

| File | Unlocked by | Shared with |
|---|---|---|
| `data.enc` | `SITE_PASSPHRASE` | You and the people you trust |
| `tg.enc` | `TG_PASSPHRASE` | **Only the group member.** Group posts are paid content: do not share this key |

"Remember on this device" stores the derived key, not the passphrase. **Lock** (sidebar or ⌘K) forgets it. To rotate a passphrase, change the secret and run the workflow.

## Setup

1. Push this repo to GitHub, public, named `job-radar`.
2. **Settings → Pages → Source: GitHub Actions.**
3. **Settings → Secrets and variables → Actions:** add the values from the local `secrets.env`:
   `TG_API_ID`, `TG_API_HASH`, `TG_SESSION`, `TG_GROUP`, `SITE_PASSPHRASE`, `TG_PASSPHRASE`.
   Optional: `DIGEST_BOT_TOKEN` and `DIGEST_CHAT_ID`, which send the top new matches to your Telegram after each run (create a bot with @BotFather and message it once).
4. **Actions → sync → Run workflow.** The site is then at `https://<user>.github.io/job-radar/`.
5. Delete `secrets.env` locally after the secrets are added.

**Security:**
- Keep yourself as the only collaborator, because anyone with write access can read secrets through a workflow change.
- `TG_SESSION` is full Telegram account access. If it ever leaks, end it in Telegram → Settings → Devices.

## Run locally

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
set -a; . ./secrets.env; set +a
.venv/bin/python -m radar.discover          # optional: re-detect company boards
.venv/bin/python -m radar.build             # or: radar.build boards opps  (only some sources)
cd out && python3 -m http.server 8765       # open http://127.0.0.1:8765
```

## Tuning

- **Companies:** add `{"name": "...", "tier": 1-3}` to `data/seed_companies.json` (add `"slugs": ["exact-slug"]` if known), then run discovery. Workday tenants go in `radar/discover.py → WORKDAY`.
- **Programs:** edit `data/programs.json`.
- **Opportunity sources:** edit `FEEDS` in `radar/opps.py`.
- **Ranking:** the weights are in `site/app.js → scoreJob / scoreOpp`. They're computed in the browser from each person's profile, so every user gets their own ranking.

## Costs and limits

- **Cost:** nothing. Unlimited Actions minutes on public repos, plus GitHub Pages, plus the GitHub Models free tier for the judge (if it's unavailable, rules alone are used).
- **Scheduling:** GitHub can run the schedule late, and it pauses after 60 days without commits. Each run commits `state/`, which prevents that.
- **Company boards:** auto-detected by slug, so a few may point at a same-name company. Check `data/companies.json` if a company looks wrong.
