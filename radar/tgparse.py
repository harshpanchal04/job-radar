#!/usr/bin/env python3
"""Structured job store built from raw Telegram messages (posts table in jobs.db).

  build                         parse all messages -> jobs tables (idempotent, keeps your statuses)
  find [filters]                query jobs (see --help)
  show ID | open ID             full details | open apply link(s) in browser and mark 'opened'
  mark ID STATUS [--note ..]    applied | skip | later | interview | rejected | offer | new
  stats                         counts by batch / city / category
  serve                         browse in a web UI (Datasette) at http://127.0.0.1:8001

Schema (all in jobs.db):
  posts          raw Telegram messages (written by tg_jobs.py fetch)
  jobs           one row per unique job (company+role), normalised fields + fit score
  job_batches    job_id, year          (one row per eligible batch year)
  job_locations  job_id, city          (normalised: Bengaluru, Remote, PAN India, ...)
  job_skills     job_id, skill
  job_links      job_id, kind, url     (kind: form | jd | email | other)
  job_posts      job_id, msg_id        (every message that posted this job; reposts tracked)
  applications   job_key, status, note, updated_at   (survives rebuilds)
  jobs_fts       FTS5 full-text index over company, role, body
  v_jobs         flattened view: one row per job with batches/cities/skills/links joined
"""
import argparse, csv, hashlib, json, re, sqlite3, subprocess, sys, webbrowser
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
DB = HERE / "jobs.db"
RANKING_CSV = HERE.parent / "career-intel" / "bengaluru_ranked_by_ease.csv"

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs(
  id INTEGER PRIMARY KEY, job_key TEXT UNIQUE,
  company TEXT, role TEXT, category TEXT, employment TEXT,
  batch_raw TEXT, any_batch INTEGER, batch_min INTEGER, batch_max INTEGER,
  location_raw TEXT, is_bengaluru INTEGER, is_remote INTEGER,
  comp_kind TEXT, comp_raw TEXT, comp_monthly_min INTEGER, comp_monthly_max INTEGER,
  comp_lpa_min REAL, comp_lpa_max REAL, ppo_lpa REAL,
  exp_min REAL, exp_max REAL, duration_months REAL, work_mode TEXT,
  apply_url TEXT, jd_url TEXT, email TEXT,
  first_seen TEXT, last_seen TEXT, post_count INTEGER,
  fit_score REAL, fit_reasons TEXT, body TEXT, msg_id INTEGER);
CREATE TABLE IF NOT EXISTS job_batches(job_id INTEGER, year INTEGER, PRIMARY KEY(job_id, year));
CREATE TABLE IF NOT EXISTS job_locations(job_id INTEGER, city TEXT, PRIMARY KEY(job_id, city));
CREATE TABLE IF NOT EXISTS job_skills(job_id INTEGER, skill TEXT, PRIMARY KEY(job_id, skill));
CREATE TABLE IF NOT EXISTS job_links(job_id INTEGER, kind TEXT, url TEXT, PRIMARY KEY(job_id, url));
CREATE TABLE IF NOT EXISTS job_posts(job_id INTEGER, msg_id INTEGER, PRIMARY KEY(job_id, msg_id));
CREATE TABLE IF NOT EXISTS applications(job_key TEXT PRIMARY KEY, status TEXT, note TEXT, updated_at TEXT);
CREATE INDEX IF NOT EXISTS ix_jobs_cat ON jobs(category);
CREATE INDEX IF NOT EXISTS ix_jobs_score ON jobs(fit_score);
CREATE INDEX IF NOT EXISTS ix_jobs_last ON jobs(last_seen);
CREATE INDEX IF NOT EXISTS ix_batch_year ON job_batches(year);
CREATE INDEX IF NOT EXISTS ix_loc_city ON job_locations(city);
CREATE INDEX IF NOT EXISTS ix_skill ON job_skills(skill);
CREATE VIRTUAL TABLE IF NOT EXISTS jobs_fts USING fts5(company, role, body, content='jobs', content_rowid='id');
DROP VIEW IF EXISTS v_jobs;
CREATE VIEW v_jobs AS
SELECT j.id, j.fit_score, COALESCE(a.status,'new') AS status, j.company, j.role, j.category, j.employment,
  (SELECT group_concat(year, '/') FROM job_batches b WHERE b.job_id=j.id) AS batches, j.any_batch,
  (SELECT group_concat(city, ', ') FROM job_locations l WHERE l.job_id=j.id) AS cities,
  j.comp_raw, j.comp_monthly_min, j.comp_monthly_max, j.comp_lpa_min, j.comp_lpa_max, j.ppo_lpa,
  j.exp_min, j.exp_max, j.duration_months, j.work_mode,
  (SELECT group_concat(skill, ', ') FROM job_skills s WHERE s.job_id=j.id) AS skills,
  j.apply_url, j.jd_url, j.email, j.first_seen, j.last_seen, j.post_count, j.fit_reasons, a.note
FROM jobs j LEFT JOIN applications a ON a.job_key=j.job_key;
"""

# ---------------- parsing ----------------
FIELD = re.compile(r"^\s*(?:\d+\)\s*)?([A-Za-z][A-Za-z /()]{1,25}?)\s*[-–:]\s*(.+?)\s*$")
KEYMAP = {"company": "company", "role": "role", "batch": "batch", "location": "location",
          "stipend": "comp", "salary": "comp", "ctc": "comp", "experience": "experience",
          "duration": "duration", "work mode": "work_mode", "ppo": "ppo", "joining": "joining",
          "employment type": "employment"}
COMPANY_LINE = re.compile(r"^\s*(?:\d+\)\s*)?company\s*[-–:]", re.I)


def split_blocks(text):
    lines = text.splitlines()
    starts = [i for i, l in enumerate(lines) if COMPANY_LINE.match(l)]
    if not starts:
        return [text]
    return ["\n".join(lines[a:b]) for a, b in zip(starts, starts[1:] + [len(lines)])]


def fields_of(block):
    f = {}
    for line in block.splitlines()[:16]:
        m = FIELD.match(line)
        if m:
            k = KEYMAP.get(m.group(1).strip().lower())
            if k and k not in f:
                f[k] = m.group(2).strip()
                if k == "comp":
                    f["comp_kind"] = m.group(1).strip().lower()
    return f


def batches(s):
    if not s:
        return [], 0
    years = sorted({int(y) for y in re.findall(r"\b(20[12]\d)\b", s)})
    anyb = int(bool(re.search(r"\b(any|all)\b", s, re.I)) and not years)
    return years, anyb


CITY_MAP = [(r"bangalore|bengaluru|blr", "Bengaluru"), (r"gurgaon|gurugram", "Gurugram"), (r"\bdelhi|ncr\b", "Delhi NCR"),
            (r"noida", "Noida"), (r"hyderabad", "Hyderabad"), (r"pune", "Pune"), (r"mumbai|navi mumbai", "Mumbai"),
            (r"chennai", "Chennai"), (r"kolkata", "Kolkata"), (r"ahmedabad", "Ahmedabad"), (r"jaipur", "Jaipur"),
            (r"kochi|cochin", "Kochi"), (r"indore", "Indore"), (r"chandigarh|mohali", "Chandigarh"),
            (r"remote|work from home|wfh", "Remote"), (r"pan india|anywhere in india", "PAN India")]


def cities(s):
    if not s:
        return []
    out = [name for rx, name in CITY_MAP if re.search(rx, s, re.I)]
    if not out:
        out = [re.split(r"[,(/]", s)[0].strip().title()[:30]]
    return out


NUM = re.compile(r"(\d+(?:[.,]\d+)*)\s*(k|l|lpa|lakhs?|lacs?)?", re.I)


def comp(s):
    """-> (monthly_min, monthly_max, lpa_min, lpa_max, ppo_lpa)"""
    if not s:
        return (None,) * 5
    ppo = None
    m = re.search(r"\(([^)]*)\)", s)
    if m and re.search(r"ppo|full[- ]?time", m.group(1), re.I):
        pn = [float(x.replace(",", "")) for x in re.findall(r"\d+(?:\.\d+)?", m.group(1))]
        ppo = max(pn) if pn else None
    main = re.sub(r"\([^)]*\)", "", s)
    nums = []
    for n, unit in NUM.findall(main):
        try:
            v = float(n.replace(",", ""))
        except ValueError:
            continue
        u = (unit or "").lower()
        if u == "k":
            v *= 1000
        nums.append((v, u))
    nums = [x for x in nums if x[0] > 0]
    if not nums:
        return (None, None, None, None, ppo)
    annual = bool(re.search(r"lpa|lakh|lac|per annum|p\.a|/\s*(yr|year|annum)|ctc", main, re.I))
    monthly = bool(re.search(r"month|/\s*m\b|\bpm\b|p\.m", main, re.I))
    vals = [v for v, _ in nums]
    if annual and not monthly:
        lp = [v / 1e5 if v >= 1000 else v for v in vals]
        lo, hi = min(lp), max(lp)
        return (round(lo * 1e5 / 12), round(hi * 1e5 / 12), round(lo, 2), round(hi, 2), ppo)
    if monthly and re.search(r"lakh|lac", main, re.I) and min(vals) >= 3:   # '6-8 Lakh/month' is almost always a typo for LPA
        lo, hi = min(vals), max(vals)
        return (round(lo * 1e5 / 12), round(hi * 1e5 / 12), round(lo, 2), round(hi, 2), ppo)
    if monthly or min(vals) >= 1000:
        mo = [v * 1e5 if v < 100 and re.search(r"lakh|lac|\bl\b", main, re.I) else v for v in vals]
        lo, hi = min(mo), max(mo)
        return (round(lo), round(hi), round(lo * 12 / 1e5, 2), round(hi * 12 / 1e5, 2), ppo)
    return (None, None, None, None, ppo)


EXP_PROSE = re.compile(r"(?:(?:minimum|min\.?|at least)\s*)?(\d+(?:\.\d+)?)\s*\+?\s*(?:[-–]|to)?\s*(\d+(?:\.\d+)?)?\s*\+?\s*(?:years?|yrs?)\b[^\n.]{0,25}?\b(?:experience|exp)\b"
                       r"|\b(?:experience|exp)\b[^\n.\d]{0,20}(\d+(?:\.\d+)?)\s*\+?\s*(?:[-–]|to)?\s*(\d+(?:\.\d+)?)?\s*(?:years?|yrs?)", re.I)


def experience_from_body(body):
    m = EXP_PROSE.search(body)
    if not m:
        return None
    g = [x for x in m.groups() if x]
    return m.group(0) if g else None


def experience(s):
    if not s:
        return None, None
    if re.search(r"fresher|no experience", s, re.I) and (not re.search(r"\d", s) or re.search(r"fresher\w*\s*(to|or|-|–|/)", s, re.I)):
        _, hi = experience(re.sub(r"fresher\w*", "", s, flags=re.I)) if re.search(r"\d", s) else (None, 0.0)
        return 0.0, hi
    parts = re.findall(r"(\d+(?:\.\d+)?)\s*(months?|mos?|years?|yrs?)?", s, re.I)
    vals = []
    unit_all = "month" if re.search(r"month", s, re.I) and not re.search(r"year|yr", s, re.I) else None
    for n, u in parts:
        v = float(n)
        u = (u or unit_all or "year").lower()
        vals.append(v / 12 if u.startswith("mo") else v)
    if not vals:
        return None, None
    if "+" in s and len(vals) == 1:
        return vals[0], None
    return min(vals), max(vals)


def duration(s):
    if not s:
        return None
    m = re.search(r"(\d+(?:\.\d+)?)\s*(months?|weeks?|years?)", s, re.I)
    if not m:
        return None
    v, u = float(m.group(1)), m.group(2).lower()
    return v / 4.33 if u.startswith("w") else v * 12 if u.startswith("y") else v


CATS = [("non-tech", r"sales|marketing|\bhr\b|human resource|recruit|talent acquisition|business development|\bbde\b|operations|account (manage|exec)|account(ant|s)|finance|financial|content|customer|support|\bmis\b|admin|legal|teach|tutor|social media|seo|graphic|founder|chief of staff|growth|category|merchandis|catalog|e-?commerce|relationship manager|voice|chat process|hub|creative|communications|\bpr\b|annotat|service desk|mba|project manage|sap |buying|trainer|mentor|telecaller|bpo|management trainee|strategy|brand|inventory|dispatch|coordinator|selection|production planning"),
        ("qa", r"\bqa\b|test|sdet|quality"),
        ("product", r"product (manager|management|analyst|owner|intern|research)|\bapm\b|program manager"),
        ("design", r"design|ui/ux|\bux\b"),
        ("devops", r"devops|\bsre\b|site reliability|cloud|platform|infra|kubernetes|network"),
        ("ai-ml", r"\bai\b|\bml\b|machine learning|\bllm|genai|gen ai|nlp|data scien|computer vision|deep learning|artificial|robot|research intern"),
        ("data-eng", r"data engineer|\betl\b|big data"),
        ("data-analyst", r"data analy|business analy|analytics|\bbi\b|power bi"),
        ("frontend", r"front[- ]?end|react|ui developer|angular"),
        ("backend", r"back[- ]?end|java developer|python (developer|intern)|golang|node|\bapi\b"),
        ("fullstack", r"full[- ]?stack|mern|mean"),
        ("mobile", r"android|ios|flutter|mobile|react native"),
        ("swe", r"software|\bsde|\bswe\b|developer|development intern|engineer|programmer|coding|ruby|rails|\bit intern|technical analyst|technology intern")]


def category(role):
    r = role or ""
    for name, rx in CATS:
        if re.search(rx, r, re.I):
            return name
    return "other"


SKILLS = {"python": r"\bpython\b", "java": r"\bjava\b", "golang": r"\bgolang\b|\bGo\b(?! to| through| ahead)",
          "c++": r"c\+\+", "javascript": r"javascript|\bjs\b", "typescript": r"typescript", "react": r"\breact\b",
          "node": r"node\.?js|\bnode\b", "sql": r"\bsql\b", "postgres": r"postgres", "mongodb": r"mongo",
          "aws": r"\baws\b", "gcp": r"\bgcp\b|google cloud", "azure": r"\bazure\b", "docker": r"docker",
          "kubernetes": r"kubernetes|\bk8s\b", "terraform": r"terraform", "pulumi": r"pulumi", "kafka": r"kafka",
          "spark": r"\bspark\b", "airflow": r"airflow", "trino": r"trino|presto", "llm": r"\bllms?\b",
          "rag": r"\brag\b", "langchain": r"langchain|langgraph", "pytorch": r"pytorch", "tensorflow": r"tensorflow",
          "nlp": r"\bnlp\b", "fastapi": r"fastapi", "django": r"django", "spring": r"spring", "redis": r"redis",
          "microservices": r"microservice", "linux": r"linux", "ci/cd": r"ci/cd|ci-cd|github actions|jenkins",
          "dsa": r"data structures|\bdsa\b|algorithms", "system design": r"system design", "agents": r"agentic|ai agents?|multi-agent"}
MY_HOOKS = {"kubernetes", "terraform", "pulumi", "kafka", "spark", "airflow", "trino", "llm", "rag", "agents",
            "python", "golang", "docker", "aws", "microservices", "system design"}


def classify_link(u):
    if u.startswith("mailto:"):
        return "email"
    if "referral-status" in u or "t.me/" in u:
        return None
    if re.search(r"docs\.google\.com/forms|forms\.gle|forms\.cloud\.microsoft|tally\.so|binary\.so", u):
        return "form"
    if re.search(r"greenhouse|lever\.co|ashbyhq|workday|smartrecruiters|careers|/jobs?/|internshala|naukri|linkedin\.com/jobs|wellfound|pyjamahr|applytojob|klimb|keka|zoho\.com/recruit|darwinbox", u, re.I):
        return "jd"
    return "other"


def norm_key(company, role):
    c = re.sub(r"\b(pvt|private|ltd|limited|inc|llp|technologies|technology|solutions|labs|india)\b", "", (company or "").lower())
    c = re.sub(r"[^a-z0-9]", "", c)
    r = re.sub(r"[^a-z0-9]", "", re.sub(r"\(.*?\)", "", (role or "").lower()))
    return f"{c}|{r}"


def load_companies():
    comps = []
    if RANKING_CSV.exists():
        for r in csv.DictReader(open(RANKING_CSV)):
            name = re.sub(r"\s*\(.*?\)", "", r["company"]).strip()
            if len(name) >= 3:
                comps.append((re.sub(r"[^a-z0-9]", "", name.lower()), r))
    return comps


RESTRICTED = re.compile(r"\b(IIT|NIT|IIIT|BITS|IIM)s?\b[^\n]{0,25}\bonly\b|\bonly\b[^\n]{0,15}\b(IIT|NIT|IIIT|BITS)", re.I)
GOOD_CATS = {"swe", "backend", "fullstack", "data-eng", "ai-ml", "devops"}


def fit(j, years, anyb, cities_, skills, companies, now):
    s, why = 0.0, []
    if "2026" in [str(y) for y in years] or anyb:
        s += 4; why.append("2026 ok +4")
    elif years:
        s -= 10; why.append(f"batch {'/'.join(map(str, years))} -10")
    if "Bengaluru" in cities_:
        s += 3; why.append("BLR +3")
    elif "Remote" in cities_:
        s += 2; why.append("remote +2")
    elif "PAN India" in cities_:
        s += 1; why.append("PAN India +1")
    elif cities_:
        s -= 1; why.append("other city -1")
    cat = j["category"]
    if cat in GOOD_CATS:
        s += 3; why.append(f"{cat} +3")
    elif cat in ("frontend", "data-analyst", "mobile"):
        s += 1; why.append(f"{cat} +1")
    elif cat == "non-tech":
        s -= 10; why.append("non-tech -10")
    if j["exp_min"] is not None and j["exp_min"] > 1:
        s -= 6; why.append(f"exp {j['exp_min']:g}y+ -6")
    lpa = j["comp_lpa_max"]
    if lpa:
        pts = 3 if lpa >= 20 else 2 if lpa >= 12 else 1 if lpa >= 6 else 0
        if pts:
            s += pts; why.append(f"pay {lpa:g} LPA-equiv +{pts}")
    if j["ppo_lpa"] and j["ppo_lpa"] >= 10:
        s += 1; why.append(f"PPO {j['ppo_lpa']:g} LPA +1")
    hooks = sorted(MY_HOOKS & set(skills))
    if hooks:
        p = min(3, len(hooks)); s += p; why.append(f"skills {','.join(hooks)} +{p}")
    ck = re.sub(r"[^a-z0-9]", "", (j["company"] or "").lower())
    for key, r in companies:
        if ck and (ck == key or (len(key) >= 5 and key in ck)):
            p = 1 + (1 if r["effort_label"] in ("Easiest", "Easy") else 0)
            s += p; why.append(f"on BLR list +{p}"); break
    if RESTRICTED.search(j["role"] + " " + j["body"][:400]):
        s -= 5; why.append("college-restricted -5")
    if j["last_seen"] and datetime.fromisoformat(j["last_seen"]) > now - timedelta(days=7):
        s += 1; why.append("fresh +1")
    return s, "; ".join(why)


def build(_args=None):
    con = sqlite3.connect(DB)
    con.row_factory = sqlite3.Row
    con.executescript(SCHEMA)
    companies = load_companies()
    now = datetime.now(timezone.utc)
    msgs = con.execute("SELECT msg_id, date, text, links FROM posts WHERE length(text) >= 40 ORDER BY date").fetchall()
    for t in ("job_batches", "job_locations", "job_skills", "job_links", "job_posts", "jobs"):
        con.execute(f"DELETE FROM {t}")
    con.execute("INSERT INTO jobs_fts(jobs_fts) VALUES('delete-all')")
    agg = {}
    unparsed = 0
    for m in msgs:
        msg_links = json.loads(m["links"])
        blocks = split_blocks(m["text"])
        for b in blocks:
            f = fields_of(b)
            if not f.get("company") or not f.get("role"):
                unparsed += 1
                continue
            key = norm_key(f["company"], f["role"])
            # links: those inside this block; single-job messages also get button/entity links
            blinks = [l.rstrip(".,;)") for l in re.findall(r"https?://[^\s)\]>\"']+", b)]
            blinks += [f"mailto:{e}" for e in re.findall(r"[\w.+-]+@[\w-]+\.[\w.-]+", b)]
            if len(blocks) == 1:
                blinks += [l for l in msg_links if l not in blinks]
            rec = agg.get(key)
            if rec:
                rec["msg_ids"].append(m["msg_id"]); rec["last_seen"] = m["date"]; rec["post_count"] += 1
                rec["links"] += [l for l in blinks if l not in rec["links"]]
                continue
            agg[key] = dict(f=f, body=b, links=blinks, msg_ids=[m["msg_id"]], first_seen=m["date"],
                            last_seen=m["date"], post_count=1)

    used_ids = set()
    for key, rec in agg.items():
        f = rec["f"]
        jid = int(hashlib.sha1(key.encode()).hexdigest()[:8], 16) % 900000 + 100000   # stable 6-digit id
        while jid in used_ids:
            jid += 1
        used_ids.add(jid)
        years, anyb = batches(f.get("batch"))
        cs = cities(f.get("location"))
        mo_lo, mo_hi, lpa_lo, lpa_hi, ppo = comp(f.get("comp"))
        if f.get("ppo") and not ppo:
            pn = re.findall(r"(\d+(?:\.\d+)?)\s*lpa", f["ppo"], re.I)
            ppo = max(map(float, pn)) if pn else None
        emin, emax = experience(f.get("experience") or experience_from_body(rec["body"]))
        role = f["role"]
        employment = "intern" if re.search(r"intern|trainee|apprentice", role, re.I) or f.get("comp_kind") == "stipend" else "full-time"
        skills = sorted(k for k, rx in SKILLS.items() if re.search(rx, rec["body"], 0 if k == "golang" else re.I))
        links = [(classify_link(u), u) for u in rec["links"]]
        links = [(k, u) for k, u in links if k]
        first = lambda kind: next((u for k, u in links if k == kind), None)
        j = dict(id=jid, job_key=key, company=f["company"][:80], role=role[:120], category=category(role), employment=employment,
                 batch_raw=f.get("batch"), any_batch=anyb, batch_min=min(years) if years else None,
                 batch_max=max(years) if years else None, location_raw=f.get("location"),
                 is_bengaluru=int("Bengaluru" in cs), is_remote=int("Remote" in cs), comp_kind=f.get("comp_kind"),
                 comp_raw=f.get("comp"), comp_monthly_min=mo_lo, comp_monthly_max=mo_hi, comp_lpa_min=lpa_lo,
                 comp_lpa_max=lpa_hi, ppo_lpa=ppo, exp_min=emin, exp_max=emax, duration_months=duration(f.get("duration")),
                 work_mode=f.get("work_mode"), apply_url=first("form") or first("jd") or first("other"),
                 jd_url=first("jd"), email=(first("email") or "").replace("mailto:", "") or None,
                 first_seen=rec["first_seen"], last_seen=rec["last_seen"], post_count=rec["post_count"],
                 body=rec["body"], msg_id=rec["msg_ids"][-1])
        j["fit_score"], j["fit_reasons"] = fit(j, years, anyb, cs, skills, companies, now)
        cols = ",".join(j); qs = ",".join("?" * len(j))
        con.execute(f"INSERT INTO jobs({cols}) VALUES({qs})", list(j.values()))
        con.executemany("INSERT OR IGNORE INTO job_batches VALUES(?,?)", [(jid, y) for y in years])
        con.executemany("INSERT OR IGNORE INTO job_locations VALUES(?,?)", [(jid, c) for c in cs])
        con.executemany("INSERT OR IGNORE INTO job_skills VALUES(?,?)", [(jid, s) for s in skills])
        con.executemany("INSERT OR IGNORE INTO job_links VALUES(?,?,?)", [(jid, k, u) for k, u in links])
        con.executemany("INSERT OR IGNORE INTO job_posts VALUES(?,?)", [(jid, mid) for mid in rec["msg_ids"]])
    con.execute("INSERT INTO jobs_fts(jobs_fts) VALUES('rebuild')")
    con.commit()
    n = con.execute("SELECT count(*) FROM jobs").fetchone()[0]
    reposts = sum(r["post_count"] - 1 for r in agg.values())
    print(f"{len(msgs)} messages -> {n} unique jobs ({reposts} reposts merged, {unparsed} blocks without company/role skipped)")
    return con


# ---------------- querying ----------------
def find(args):
    con = sqlite3.connect(DB); con.row_factory = sqlite3.Row
    where, params = ["1=1"], []
    if args.batch:
        where.append("(j.any_batch=1 OR j.id IN (SELECT job_id FROM job_batches WHERE year=?))"); params.append(args.batch)
    if args.city:
        where.append("j.id IN (SELECT job_id FROM job_locations WHERE city LIKE ?)"); params.append(f"%{args.city}%")
    if args.remote:
        where.append("j.is_remote=1")
    if args.cat:
        cats = args.cat.split(","); where.append(f"j.category IN ({','.join('?'*len(cats))})"); params += cats
    if args.intern:
        where.append("j.employment='intern'")
    if args.ft:
        where.append("j.employment='full-time'")
    if args.min_score is not None:
        where.append("j.fit_score>=?"); params.append(args.min_score)
    if args.min_lpa:
        where.append("j.comp_lpa_max>=?"); params.append(args.min_lpa)
    if args.skill:
        where.append("j.id IN (SELECT job_id FROM job_skills WHERE skill=?)"); params.append(args.skill.lower())
    if args.days:
        where.append("j.last_seen>=?"); params.append((datetime.now(timezone.utc) - timedelta(days=args.days)).isoformat())
    if args.q:
        where.append("j.id IN (SELECT rowid FROM jobs_fts WHERE jobs_fts MATCH ?)"); params.append(args.q)
    if not args.all_status:
        where.append("COALESCE(a.status,'new') IN ('new','later','opened')")
    sql = f"""SELECT j.*, COALESCE(a.status,'new') status,
                (SELECT group_concat(year,'/') FROM job_batches b WHERE b.job_id=j.id) batches,
                (SELECT group_concat(city,', ') FROM job_locations l WHERE l.job_id=j.id) cities
              FROM jobs j LEFT JOIN applications a ON a.job_key=j.job_key
              WHERE {' AND '.join(where)} ORDER BY {args.sort} DESC LIMIT ?"""
    rows = con.execute(sql, params + [args.limit]).fetchall()
    print(f"{'ID':>6} {'Fit':>4} {'Kind':6} {'Cat':12} {'Pay':>10} {'Batch':9} {'City':14} Company | Role")
    for r in rows:
        pay = f"{r['comp_monthly_max']/1000:.0f}k/mo" if r["employment"] == "intern" and r["comp_monthly_max"] else \
              (f"{r['comp_lpa_max']:g} LPA" if r["comp_lpa_max"] else "-")
        print(f"{r['id']:>6} {r['fit_score']:>4.0f} {r['employment'][:6]:6} {r['category'][:12]:12} {pay:>10} "
              f"{batch_short(r):9} {(r['cities'] or '?')[:14]:14} "
              f"{r['company'][:28]} | {r['role'][:50]}")
    print(f"\n{len(rows)} shown. `python jobdb.py show ID` for details, `open ID` to apply.")


def batch_short(r):
    if r["any_batch"]:
        return "any"
    if not r["batch_min"]:
        return "?"
    a, b = r["batch_min"] % 100, r["batch_max"] % 100
    return f"{a}" if a == b else f"{a}-{b}"


def get(con, jid):
    con.row_factory = sqlite3.Row
    r = con.execute("SELECT * FROM v_jobs WHERE id=?", (int(jid),)).fetchone()
    if not r:
        sys.exit(f"No job {jid}")
    return r


def show(args):
    con = sqlite3.connect(DB); r = get(con, args.id)
    for k in r.keys():
        if r[k] not in (None, "") and k != "body":
            print(f"{k:>16}: {r[k]}")
    body = con.execute("SELECT body FROM jobs WHERE id=?", (int(args.id),)).fetchone()[0]
    print("\n" + body)


def set_status(con, jid, status, note=None):
    key = con.execute("SELECT job_key FROM jobs WHERE id=?", (int(jid),)).fetchone()[0]
    con.execute("""INSERT INTO applications(job_key,status,note,updated_at) VALUES(?,?,?,?)
                   ON CONFLICT(job_key) DO UPDATE SET status=excluded.status,
                   note=COALESCE(excluded.note, applications.note), updated_at=excluded.updated_at""",
                (key, status, note, datetime.now().isoformat(timespec="seconds")))
    con.commit()


def open_(args):
    con = sqlite3.connect(DB); r = get(con, args.id)
    urls = [u for u in (r["apply_url"], r["jd_url"]) if u]
    if not urls and r["email"]:
        urls = [f"mailto:{r['email']}"]
    if not urls:
        sys.exit("No link or email. Use `show`.")
    for u in dict.fromkeys(urls):
        webbrowser.open(u); print("Opened", u)
    set_status(con, args.id, "opened")


def mark(args):
    con = sqlite3.connect(DB); set_status(con, args.id, args.status, args.note); print(f"{args.id} -> {args.status}")


def stats(_):
    con = sqlite3.connect(DB)
    q = lambda s: con.execute(s).fetchall()
    print("jobs:", q("SELECT count(*) FROM jobs")[0][0], "| intern/FT:", q("SELECT employment,count(*) FROM jobs GROUP BY 1"))
    print("batch years:", q("SELECT year,count(*) FROM job_batches GROUP BY 1 ORDER BY 1"))
    print("top cities:", q("SELECT city,count(*) c FROM job_locations GROUP BY 1 ORDER BY c DESC LIMIT 10"))
    print("categories:", q("SELECT category,count(*) c FROM jobs GROUP BY 1 ORDER BY c DESC"))
    print("pay parsed / jobs:", q("SELECT sum(comp_lpa_max IS NOT NULL), count(*) FROM jobs")[0],
          "| exp parsed:", q("SELECT sum(exp_min IS NOT NULL) FROM jobs")[0][0])
    print("links:", q("SELECT kind,count(*) FROM job_links GROUP BY 1"))
    print("for you (2026 ok, fit>=10):", q("SELECT count(*) FROM jobs WHERE fit_score>=10")[0][0])


def serve(_):
    exe = HERE / ".venv" / "bin" / "datasette"
    subprocess.run([str(exe), str(DB), "--port", "8001", "--open", "--setting", "default_page_size", "50"])


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = p.add_subparsers(dest="cmd", required=True)
    sp.add_parser("build"); sp.add_parser("stats"); sp.add_parser("serve")
    f = sp.add_parser("find")
    f.add_argument("--batch", type=int, help="eligible batch year, e.g. 2026 (includes 'any batch')")
    f.add_argument("--city", help="e.g. Bengaluru, Remote, Pune")
    f.add_argument("--remote", action="store_true")
    f.add_argument("--cat", help="comma list: swe,backend,fullstack,frontend,ai-ml,data-eng,data-analyst,devops,qa,mobile,product,design,non-tech,other")
    f.add_argument("--intern", action="store_true"); f.add_argument("--ft", action="store_true")
    f.add_argument("--min-score", type=float); f.add_argument("--min-lpa", type=float, help="annualised, stipends x12")
    f.add_argument("--skill"); f.add_argument("--days", type=int, help="posted in last N days")
    f.add_argument("--q", help="full-text search, e.g. 'kubernetes OR terraform'")
    f.add_argument("--sort", default="fit_score", choices=["fit_score", "last_seen", "comp_lpa_max", "post_count"])
    f.add_argument("--limit", type=int, default=40); f.add_argument("--all-status", action="store_true")
    for name in ("show", "open"):
        x = sp.add_parser(name); x.add_argument("id")
    m = sp.add_parser("mark"); m.add_argument("id")
    m.add_argument("status", choices=["applied", "skip", "later", "interview", "rejected", "offer", "new", "opened"])
    m.add_argument("--note")
    a = p.parse_args()
    {"build": build, "find": find, "show": show, "open": open_, "mark": mark, "stats": stats, "serve": serve}[a.cmd](a)


if __name__ == "__main__":
    main()
