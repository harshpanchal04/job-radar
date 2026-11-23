// job-radar — zero-dependency client. Decrypts data in the browser, scores per-user profile, renders the feed.
const $ = (s, el = document) => el.querySelector(s);
const ls = {
  get(k, d) { try { const v = localStorage.getItem("jr:" + k); return v == null ? d : JSON.parse(v); } catch { return d; } },
  set(k, v) { try { localStorage.setItem("jr:" + k, JSON.stringify(v)); } catch {} },
  del(k) { try { localStorage.removeItem("jr:" + k); } catch {} },
};
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const safeUrl = (u) => (/^(https?:|mailto:)/i.test(u || "") ? u : "#");
const b64 = { to: (buf) => btoa(String.fromCharCode(...new Uint8Array(buf))), from: (s) => Uint8Array.from(atob(s), (c) => c.charCodeAt(0)) };
const NOW = Date.now();
const ago = (iso) => { if (!iso) return ""; const m = (NOW - Date.parse(iso)) / 6e4; if (m < 60) return Math.max(1, m | 0) + "m"; const h = m / 60; if (h < 24) return (h | 0) + "h"; const d = h / 24; return d < 30 ? (d | 0) + "d" : ((d / 30) | 0) + "mo"; };
const ageH = (iso) => (iso ? (NOW - Date.parse(iso)) / 36e5 : 1e9);
const daysTo = (d) => (d ? Math.ceil((Date.parse(d) - NOW) / 864e5) : null);
const hue = (s) => { let h = 0; for (const c of s || "?") h = (h * 31 + c.charCodeAt(0)) % 360; return h; };

// ---------- icons ----------
const I = {
  today: '<path d="M12 3v2M12 19v2M3 12h2M19 12h2M5.6 5.6l1.4 1.4M17 17l1.4 1.4M5.6 18.4 7 17M17 7l1.4-1.4"/><circle cx="12" cy="12" r="4"/>',
  jobs: '<rect x="3" y="7" width="18" height="13" rx="2"/><path d="M8 7V5a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2M3 13h18"/>',
  tg: '<path d="M21 4 3 11l6 2 2 6 3-4 5 4 2-15Z"/><path d="m9 13 8-6"/>',
  opps: '<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3a14 14 0 0 1 0 18M12 3a14 14 0 0 0 0 18"/>',
  prog: '<path d="M4 19V5a2 2 0 0 1 2-2h12v18H6a2 2 0 0 1-2-2Z"/><path d="M8 7h6M8 11h8"/>',
  saved: '<path d="M6 3h12v18l-6-4-6 4V3Z"/>',
  search: '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/>',
  bookmark: '<path d="M6 3h12v18l-6-4-6 4V3Z"/>',
  check: '<path d="m5 12 5 5L20 7"/>',
  eye: '<path d="M3 3l18 18M10.6 10.6a2 2 0 0 0 2.8 2.8M9.9 5.1A10 10 0 0 1 22 12a14 14 0 0 1-2.2 3M6.1 6.1A14 14 0 0 0 2 12s3.5 7 10 7a9.7 9.7 0 0 0 4-.9"/>',
  ext: '<path d="M14 4h6v6M20 4l-9 9M19 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1h5"/>',
  x: '<path d="M6 6l12 12M18 6 6 18"/>',
  user: '<circle cx="12" cy="8" r="4"/><path d="M4 21a8 8 0 0 1 16 0"/>',
  moon: '<path d="M21 13A9 9 0 1 1 11 3a7 7 0 0 0 10 10Z"/>',
  key: '<circle cx="8" cy="15" r="4"/><path d="m11 12 9-9M17 6l3 3"/>',
  lock: '<rect x="4" y="11" width="16" height="10" rx="2"/><path d="M8 11V7a4 4 0 0 1 8 0v4"/>',
  flag: '<path d="M5 21V4M5 4h11l-2 4 2 4H5"/>',
};
const ic = (n, cls = "") => `<svg class="${cls}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">${I[n]}</svg>`;

// ---------- crypto ----------
async function deriveKey(pass, saltB64, iter) {
  const base = await crypto.subtle.importKey("raw", new TextEncoder().encode(pass), "PBKDF2", false, ["deriveKey"]);
  return crypto.subtle.deriveKey({ name: "PBKDF2", hash: "SHA-256", salt: b64.from(saltB64), iterations: iter }, base, { name: "AES-GCM", length: 256 }, true, ["decrypt"]);
}
const importRaw = (raw) => crypto.subtle.importKey("raw", b64.from(raw), "AES-GCM", true, ["decrypt"]);
async function decrypt(blob, key) {
  const pt = await crypto.subtle.decrypt({ name: "AES-GCM", iv: b64.from(blob.iv) }, key, b64.from(blob.ct));
  return JSON.parse(new TextDecoder().decode(pt));
}
async function fetchBlob(name) { const r = await fetch(name + "?t=" + Math.floor(NOW / 6e4), { cache: "no-store" }); if (!r.ok) throw new Error(name + " " + r.status); return r.json(); }

// ---------- state ----------
const DEFAULT_PROFILE = { name: "", grad: 2026, locs: ["blr", "india", "remote"], tracks: ["swe", "backend", "data", "ai", "infra"], kinds: ["intern", "fulltime"], women: false };
const S = {
  shared: null, personal: null, items: [], view: ls.get("view", "today"), q: "", sel: null, limit: 120,
  profile: ls.get("profile", null), marks: ls.get("marks", {}), lastVisit: ls.get("lastVisit", 0),
  reported: new Set(ls.get("reported", [])), snaps: ls.get("snaps", {}),
  f: Object.assign({ fresh: "7d", kind: "all", locs: [], tracks: [], srcs: [], hideDone: true, hideClosed: true, trust: true, trustMin: 1, sort: "score", elig: "good", fees: "nofee", ofresh: "all", odue: "any", country: "", cats: [], funded: false, pstatus: "all" }, ls.get("filters", {})),
};
const saveF = () => ls.set("filters", S.f);
const mark = (id) => S.marks[id] || null;
const closedWhy = (i) => (i.meta?.closed ? "Link closed" : S.reported.has(i.id) ? "You reported closed" : S.f.trust && (i.meta?.reports || 0) >= S.f.trustMin ? `Reported closed ×${i.meta.reports}` : (i.deadline && daysTo(i.deadline) < 0) ? "Deadline passed" : null);
function reportClosed(id) {
  S.reported.add(id); ls.set("reported", [...S.reported]);
  const repo = S.shared?.meta?.repo;
  if (repo) window.open(`https://github.com/${repo}/issues/new?title=${encodeURIComponent("closed: " + id)}&body=${encodeURIComponent("Reported from job-radar. Submit to share with everyone who trusts community reports.")}`, "_blank", "noopener");
  toast(repo ? "Hidden for you · submit the issue to tell others" : "Hidden for you"); render();
}
function setMark(id, m) { if (S.marks[id] === m) delete S.marks[id]; else S.marks[id] = m; ls.set("marks", S.marks);
  const it = S.items.find((x) => x.id === id); if (it && (m === "save" || m === "applied")) { const { body, _sc, ...snap } = it; S.snaps[id] = snap; ls.set("snaps", S.snaps); } toast(S.marks[id] ? { save: "Saved", applied: "Marked applied", hide: "Hidden" }[m] : "Cleared"); render(); }

// ---------- scoring ----------
function scoreJob(i, p) {
  const R = []; let s = 0;
  if (i.early) { s += 3; R.push(["+3", "Early-career role"]); }
  const loc = new Set(i.loc || []);
  if (loc.has("blr") && p.locs.includes("blr")) { s += 3; R.push(["+3", "Bengaluru"]); }
  else if (loc.has("india") && (p.locs.includes("india") || p.locs.includes("blr"))) { s += 2; R.push(["+2", "India"]); }
  else if ((loc.has("remote-global") || loc.has("remote")) && p.locs.includes("remote") && !loc.has("remote-restricted")) { s += 2; R.push(["+2", "Remote"]); }
  else if (p.locs.includes("anywhere")) { s += 1; R.push(["+1", "Anywhere"]); }
  else if (loc.size) { s -= 2; R.push(["-2", "Outside your locations"]); }
  const tr = (i.tracks || []).filter((t) => p.tracks.includes(t) || (t === "swe" && p.tracks.length));
  if (tr.length) { s += 2; R.push(["+2", "Track: " + tr.join(", ")]); }
  if (i.tier) { const t = Math.min(i.tier, 3); s += t * 0.7; R.push(["+" + (t * 0.7).toFixed(1), "Company tier " + t]); }
  const h = ageH(i.posted); if (h < 24) { s += 2; R.push(["+2", "Posted in last 24h"]); } else if (h < 72) { s += 1; R.push(["+1", "Posted in last 3 days"]); }
  if (i.pay) { s += 1; R.push(["+1", "Pay listed"]); }
  if (i.senior) { s -= 5; R.push(["-5", "Senior title"]); }
  if (i.exp != null && i.exp >= 2) { s -= i.exp >= 3 ? 5 : 2; R.push([i.exp >= 3 ? "-5" : "-2", `Asks ${i.exp}+ years`]); }
  if (i.src === "telegram" && i.batch?.length && !i.batch.includes("any") && !i.batch.map(String).includes(String(p.grad))) { s -= 10; R.push(["-10", `Batch ${i.batch.join("/")} (you: ${p.grad})`]); }
  if (!p.kinds.includes(i.kind)) { s -= 3; R.push(["-3", i.kind === "intern" ? "Internship" : "Full-time"]); }
  if (i.nontech) { s -= 6; R.push(["-6", "Non-engineering"]); }
  return { s, R };
}
function scoreOpp(i, p) {
  const m = i.meta || {}; const R = []; let s = 0;
  if (m.eligible === "yes") { s += 5; R.push(["+5", "Eligible (judge)"]); } else if (m.eligible === "likely") { s += 4; R.push(["+4", "Likely eligible"]); } else if (m.eligible === "no") { s -= 8; R.push(["-8", "Not eligible"]); }
  if (m.tech) { s += 3; R.push(["+3", "Tech / CS relevant"]); }
  if (m.fees === "fee") { s -= 4; R.push(["-4", "Charges an application/participation fee"]); } else if (m.fees === "free") { s += 1; R.push(["+1", "No application fee"]); }
  if (m.funded === "full" || m.funded === "likely") { s += 2; R.push(["+2", "Funded"]); } else if (m.funded === "partial") { s += 1; R.push(["+1", "Partly funded"]); }
  const d = daysTo(i.deadline); if (d != null && d >= 0 && d <= 21) { s += 1; R.push(["+1", `Deadline in ${d}d`]); }
  if ((i.tags || []).includes("women") && !p.women) { s -= 6; R.push(["-6", "Women-only"]); }
  if (ageH(i.first_seen) < 48) { s += 1; R.push(["+1", "New"]); }
  (m.reasons || []).forEach((r) => R.push(["·", r]));
  if (m.why) R.push(["·", m.why]);
  return { s, R };
}
function scoreProg(i, p) {
  const m = i.meta || {}; let s = 0; const R = [];
  if (m.status === "open") { s += 5; R.push(["+5", "Applications look open"]); }
  if ((m.added || []).length && ageH(i.posted) < 24 * 14) { s += 3; R.push(["+3", "Page changed recently"]); }
  if (m.who === "women" && !p.women) { s -= 6; R.push(["-6", "Women-focused"]); }
  return { s, R };
}
const score = (i) => (i._sc ??= (i.src === "opp" ? scoreOpp : i.src === "program" ? scoreProg : scoreJob)(i, S.profile || DEFAULT_PROFILE));

// ---------- views & filters ----------
const VIEWS = [
  { id: "today", label: "Today", icon: "today", sub: "Best new items from every source, last 24 hours" },
  { id: "jobs", label: "Jobs", icon: "jobs", sub: "Company career pages + HN, early-career and India/remote" },
  { id: "telegram", label: "Telegram", icon: "tg", sub: "Referral group posts (personal key)", personal: true },
  { id: "opps", label: "Opportunities", icon: "opps", sub: "International fellowships, scholarships, competitions, summer schools" },
  { id: "programs", label: "Programs", icon: "prog", sub: "Residencies, fellowships and accelerators we watch for openings" },
  { id: "saved", label: "Saved", icon: "saved", sub: "Saved and applied, on this device" },
];
const FRESH = { "24h": 24, "3d": 72, "7d": 168, "30d": 720, all: 1e9 };
const isJob = (i) => ["board", "hn", "telegram"].includes(i.src);
const isNew = (i) => i.first_seen && Date.parse(i.first_seen) > S.lastVisit;
function base(view) {
  const it = S.items;
  switch (view) {
    case "today": {
      const fresh = (i) => (i.src === "opp" ? ageH(i.first_seen) < 30 || ageH(i.posted) < 30 : ageH(i.posted) < 30);
      const good = it.filter((i) => fresh(i) && !i.nontech && score(i).s >= 5).sort((a, b) => score(b).s - score(a).s);
      return [...good.filter(isJob).slice(0, 40), ...good.filter((i) => i.src === "opp").slice(0, 15)];
    }
    case "jobs": return it.filter((i) => i.src === "board" || i.src === "hn");
    case "telegram": return it.filter((i) => i.src === "telegram");
    case "opps": return it.filter((i) => i.src === "opp");
    case "programs": return it.filter((i) => i.src === "program");
    case "saved": {
      const have = new Set(it.map((i) => i.id));
      const gone = Object.keys(S.marks).filter((id) => (S.marks[id] === "save" || S.marks[id] === "applied") && !have.has(id) && S.snaps[id]).map((id) => ({ ...S.snaps[id], _gone: true }));
      return [...it.filter((i) => mark(i.id) === "save" || mark(i.id) === "applied"), ...gone];
    }
  }
  return it;
}
function visible(view = S.view) {
  const f = S.f, q = S.q.trim().toLowerCase();
  let xs = base(view);
  if (view !== "saved" && f.hideDone) xs = xs.filter((i) => !mark(i.id) || mark(i.id) === "save");
  xs = xs.filter((i) => mark(i.id) !== "hide" || view === "saved");
  if (view !== "saved" && S.f.hideClosed) xs = xs.filter((i) => !closedWhy(i));
  if (q) xs = xs.filter((i) => (i.title + " " + i.org + " " + i.location + " " + (i.summary || "") + " " + (i.tags || []).join(" ")).toLowerCase().includes(q));
  if (view === "jobs" || view === "telegram") {
    xs = xs.filter((i) => ageH(i.posted) <= FRESH[f.fresh]);
    if (f.kind !== "all") xs = xs.filter((i) => i.kind === f.kind);
    if (f.locs.length) xs = xs.filter((i) => f.locs.some((l) => (i.loc || []).includes(l) || (l === "remote" && (i.loc || []).some((x) => x.startsWith("remote")))));
    if (f.tracks.length) xs = xs.filter((i) => f.tracks.some((t) => (i.tracks || []).includes(t)));
    if (view === "jobs" && f.srcs.length) xs = xs.filter((i) => f.srcs.includes(i.src));
  }
  if (view === "opps") {
    if (f.elig === "good") xs = xs.filter((i) => ["yes", "likely"].includes(i.meta?.eligible));
    else if (f.elig === "maybe") xs = xs.filter((i) => i.meta?.eligible !== "no");
    if (f.cats.length) xs = xs.filter((i) => f.cats.includes((i.tags || [])[0]));
    if (f.funded) xs = xs.filter((i) => ["full", "likely", "partial"].includes(i.meta?.funded));
    if (f.country) xs = xs.filter((i) => i.meta?.country === f.country);
    xs = xs.filter((i) => ageH(i.first_seen || i.posted) <= FRESH[f.ofresh] || ageH(i.posted) <= FRESH[f.ofresh]);
    if (f.odue !== "any") xs = xs.filter((i) => { const d = daysTo(i.deadline); return d != null && d >= 0 && d <= +f.odue; });
    if (f.fees === "nofee") xs = xs.filter((i) => !["fee", "mixed"].includes(i.meta?.fees));
    else if (f.fees === "free") xs = xs.filter((i) => i.meta?.fees === "free");
    if (!S.profile?.women) xs = xs.filter((i) => !(i.tags || []).includes("women"));
  }
  if (view === "programs" && f.pstatus !== "all") xs = xs.filter((i) => i.meta?.status === f.pstatus);
  const sorts = {
    score: (a, b) => score(b).s - score(a).s || ageH(a.posted) - ageH(b.posted),
    new: (a, b) => Date.parse(b.posted || 0) - Date.parse(a.posted || 0),
    pay: (a, b) => payVal(b) - payVal(a),
    deadline: (a, b) => (a.deadline || "9999").localeCompare(b.deadline || "9999"),
  };
  return xs.sort(sorts[view === "today" ? "score" : f.sort] || sorts.score);
}
function payVal(i) { const p = i.pay; if (!p) return 0; if (p.lpa) return p.lpa * 1e5; if (p.monthly) return p.monthly * 12; if (p.max) return p.max * (p.cur === "INR" ? 1 : 83); return 1; }
const counts = () => Object.fromEntries(VIEWS.map((v) => [v.id, visible(v.id).length]));
const newCounts = () => Object.fromEntries(VIEWS.map((v) => [v.id, base(v.id).filter(isNew).length]));

// ---------- render: pieces ----------
const srcTag = (i) => ({ board: `<span class="tag">${esc(i.meta?.ats || "careers")}</span>`, hn: '<span class="tag warn">HN</span>', telegram: '<span class="tag tg">Telegram</span>', opp: `<span class="tag">${esc(i.org)}</span>`, program: '<span class="tag acc">Program</span>' }[i.src] || "");
function payTag(i) { const p = i.pay; if (!p) return ""; if (p.monthly) return `<span class="tag good num">₹${Math.round(p.monthly / 1000)}k/mo</span>`; if (p.lpa) return `<span class="tag good num">${p.lpa} LPA</span>`; if (p.text) return `<span class="tag good">${esc(String(p.text).slice(0, 28))}</span>`; if (p.max) return `<span class="tag good num">${esc(p.cur || "")} ${Math.round(p.min / 1000)}k–${Math.round(p.max / 1000)}k</span>`; return ""; }
function locTag(i) { const l = i.loc || []; const lab = l.includes("blr") ? "Bengaluru" : l.includes("india") ? "India" : l.includes("remote-global") ? "Remote" : l.includes("remote") ? "Remote (restricted)" : (i.location || "").split(/[,;|]/)[0].slice(0, 22); return lab ? `<span class="tag">${esc(lab)}</span>` : ""; }
function tagsFor(i) {
  if (i.src === "opp") {
    const m = i.meta || {}, d = daysTo(i.deadline);
    return [`<span class="tag acc">${esc((i.tags || [])[0] || "opportunity")}</span>`,
      m.eligible === "yes" || m.eligible === "likely" ? '<span class="tag good">Likely eligible</span>' : m.eligible === "no" ? '<span class="tag bad">Not eligible</span>' : '<span class="tag">Check eligibility</span>',
      m.funded === "full" || m.funded === "likely" ? '<span class="tag good">Funded</span>' : "",
      m.fees === "free" ? '<span class="tag good">No fee</span>' : m.fees === "fee" ? '<span class="tag bad">Application fee</span>' : m.fees === "mixed" ? '<span class="tag warn">Fee unclear</span>' : "", m.tech ? '<span class="tag">Tech</span>' : "", m.country && m.country !== "Unspecified" ? `<span class="tag">${esc(m.country)}</span>` : "",
      d != null ? `<span class="tag ${d <= 7 ? "bad" : d <= 21 ? "warn" : ""}">${d < 0 ? "Closed" : "Due " + new Date(i.deadline).toLocaleDateString(undefined, { day: "numeric", month: "short" })}</span>` : ""].join("");
  }
  if (i.src === "program") {
    const st = i.meta?.status; return [`<span class="tag ${st === "open" ? "good" : st === "closed" ? "bad" : ""}">${st === "open" ? "Open" : st === "closed" ? "Closed" : st === "unreachable" ? "Unreachable" : "Watching"}</span>`,
      `<span class="tag">${esc((i.tags || [])[0])}</span>`, (i.meta?.added || []).length ? '<span class="tag acc">Changed</span>' : ""].join("");
  }
  return [i.kind === "intern" ? '<span class="tag acc">Internship</span>' : '<span class="tag">Full-time</span>', locTag(i), payTag(i),
    i.batch?.length ? `<span class="tag">${esc(i.batch.join("/"))}</span>` : "", (i.tracks || []).slice(0, 2).map((t) => `<span class="tag">${esc(t)}</span>`).join(""),
    i.meta?.reposts ? `<span class="tag warn">Reposted ×${i.meta.reposts}</span>` : ""].join("");
}
function scoreBars(i) { const s = score(i).s; const n = Math.max(0, Math.min(5, Math.round(s / 3))); return `<span class="score" title="Fit ${s.toFixed(1)}">${[0, 1, 2, 3, 4].map((k) => `<i class="${k < n ? "on" : ""}"></i>`).join("")}</span>`; }
function card(i, idx) {
  const m = mark(i.id), initial = (i.org || "?").trim()[0]?.toUpperCase() || "?";
  return `<article class="card ${S.sel === i.id ? "sel" : ""} ${m === "applied" ? "done" : ""}" data-id="${esc(i.id)}" style="animation-delay:${Math.min(idx, 12) * 18}ms" tabindex="-1">
    <div class="av" style="background:hsl(${hue(i.org)} 55% 48%)">${esc(initial)}</div>
    <div><div class="org">${i._gone ? '<span class="tag bad">No longer listed</span>' : closedWhy(i) ? `<span class="tag bad">${esc(closedWhy(i))}</span>` : ""}${isNew(i) ? '<span class="newdot" title="New since last visit"></span>' : ""}<b>${esc(i.org)}</b>${srcTag(i)}</div>
      <div class="t">${esc(i.title)}</div><div class="tags">${tagsFor(i)}</div></div>
    <div class="right"><span class="age num">${ago(i.src === "program" ? i.posted : i.posted || i.first_seen)}</span>${scoreBars(i)}
      <div class="acts"><button class="ico ${m === "save" ? "on" : ""}" data-act="save" title="Save (s)">${ic("bookmark")}</button>
      <button class="ico ${m === "applied" ? "on" : ""}" data-act="applied" title="Applied (a)">${ic("check")}</button>
      <button class="ico" data-act="hide" title="Hide (x)">${ic("eye")}</button></div></div></article>`;
}
function filterBar() {
  const f = S.f, v = S.view, seg = (key, opts) => `<div class="seg">${opts.map(([val, lab]) => `<button data-f="${key}" data-v="${val}" class="${f[key] === val ? "on" : ""}">${lab}</button>`).join("")}</div>`;
  const chips = (key, opts) => opts.map(([val, lab]) => `<button class="chip ${f[key].includes(val) ? "on" : ""}" data-chip="${key}" data-v="${val}">${lab}</button>`).join("");
  const sort = (opts) => `<select class="sel" data-sort aria-label="Sort">${opts.map(([val, lab]) => `<option value="${val}" ${f.sort === val ? "selected" : ""}>${lab}</option>`).join("")}</select>`;
  if (v === "jobs" || v === "telegram")
    return `${seg("fresh", [["24h", "24h"], ["3d", "3d"], ["7d", "7d"], ["30d", "30d"]])}${seg("kind", [["all", "All"], ["intern", "Intern"], ["fulltime", "Full-time"]])}
      ${chips("locs", [["blr", "Bengaluru"], ["india", "India"], ["remote", "Remote"]])}${chips("tracks", [["swe", "SWE"], ["backend", "Backend"], ["data", "Data"], ["ai", "AI"], ["infra", "Infra"], ["frontend", "Frontend"]])}
      ${v === "jobs" ? chips("srcs", [["board", "Careers"], ["hn", "HN"]]) : ""}<button class="chip ${f.hideClosed ? "on" : ""}" data-toggle="hideClosed">Hide closed</button><span class="spacer"></span>${sort([["score", "Best fit"], ["new", "Newest"], ["pay", "Pay"]])}`;
  if (v === "opps") {
    const cc = {}; base("opps").forEach((i) => { const c = i.meta?.country || "Unspecified"; cc[c] = (cc[c] || 0) + 1; });
    const csel = `<select class="sel" data-country aria-label="Country"><option value="">All countries</option>${Object.entries(cc).sort((a, b) => b[1] - a[1]).map(([c, n]) => `<option value="${esc(c)}" ${f.country === c ? "selected" : ""}>${esc(c)} (${n})</option>`).join("")}</select>`;
    const dsel = `<select class="sel" data-odue aria-label="Deadline"><option value="any">Any deadline</option>${[["7", "Due in 7 days"], ["14", "Due in 14 days"], ["30", "Due in 30 days"], ["60", "Due in 60 days"]].map(([v, l]) => `<option value="${v}" ${f.odue === v ? "selected" : ""}>${l}</option>`).join("")}</select>`;
    return `${seg("ofresh", [["24h", "24h"], ["3d", "3d"], ["7d", "7d"], ["30d", "30d"], ["all", "All"]])}${csel}${dsel}${seg("elig", [["good", "Likely eligible"], ["maybe", "Not excluded"], ["all", "All"]])}${seg("fees", [["any", "Any fee"], ["nofee", "No application fee"], ["free", "Confirmed free"]])}
      ${chips("cats", [["internship", "Internships"], ["fellowship", "Fellowships"], ["summer school", "Summer schools"], ["scholarship", "Scholarships"], ["competition", "Competitions"], ["hackathon", "Hackathons"], ["conference", "Conferences"], ["grant", "Grants"]])}
      <button class="chip ${f.funded ? "on" : ""}" data-toggle="funded">Funded</button><span class="spacer"></span>${sort([["score", "Best fit"], ["deadline", "Deadline"], ["new", "Newest"]])}`;
  }
  if (v === "programs") return seg("pstatus", [["all", "All"], ["open", "Open"], ["watching", "Watching"], ["closed", "Closed"]]);
  if (v === "today") return `<span class="sub" style="color:var(--ink-3);font-size:13px">Ranked for ${esc(S.profile?.name || "you")} · ${S.profile?.grad} · ${(S.profile?.locs || []).join(", ")}</span><span class="spacer"></span><button class="btn sm ghost" data-cmd="profile">${ic("user")} Edit profile</button>`;
  return "";
}
function detail() {
  const i = S.items.find((x) => x.id === S.sel);
  if (!i) return `<aside class="detail"><div class="empty-d"><div class="radar"></div><div>Select an item to see details,<br>why it ranks, and how to apply.</div><div><span class="kbd">j</span> <span class="kbd">k</span> to move · <span class="kbd">o</span> to open</div></div></aside>`;
  const { s, R } = score(i), m = mark(i.id);
  const applies = (i.apply?.length ? i.apply : [{ kind: "link", url: i.url }]).slice(0, 4).map((a, k) =>
    `<a class="btn ${k === 0 ? "accent" : ""}" href="${esc(safeUrl(a.url))}" target="_blank" rel="noopener noreferrer">${{ form: "Referral form", ats: "Apply on careers page", email: "Email resume", hn: "HN post", link: "Open" }[a.kind] || "Open"} ${ic("ext")}</a>`).join("");
  const added = i.src === "program" && (i.meta?.added || []).length ? `<div class="why"><h4>What changed on the page</h4><ul>${i.meta.added.map((l) => `<li>${esc(l)}</li>`).join("")}</ul></div>` : "";
  return `<aside class="detail open"><button class="ico x" data-cmd="close" title="Close (Esc)">${ic("x")}</button>
    <div class="row"><div class="av" style="background:hsl(${hue(i.org)} 55% 48%)">${esc((i.org || "?")[0].toUpperCase())}</div><div><b>${esc(i.org)}</b><div class="meta" style="margin:0">${esc(i.location || "")}</div></div></div>
    <h3>${esc(i.title)}</h3><div class="meta">${i.posted ? "Posted " + ago(i.posted) + " ago" : ""}${i.deadline ? " · Deadline " + esc(i.deadline) : ""}</div>
    <div class="tags">${tagsFor(i)}</div>
    <div class="applies">${applies}</div>
    <div class="row" style="gap:6px"><button class="btn sm ${m === "save" ? "accent" : ""}" data-act="save" data-id="${esc(i.id)}">${ic("bookmark")} ${m === "save" ? "Saved" : "Save"}</button>
      <button class="btn sm ${m === "applied" ? "accent" : ""}" data-act="applied" data-id="${esc(i.id)}">${ic("check")} ${m === "applied" ? "Applied" : "Mark applied"}</button>
      <button class="btn sm ghost" data-act="hide" data-id="${esc(i.id)}">${ic("eye")} Hide</button>
      ${i.src !== "program" ? `<button class="btn sm ghost" data-report="${esc(i.id)}" title="Report this post as closed">${ic("flag")} ${S.reported.has(i.id) ? "Reported" : "Report closed"}</button>` : ""}</div>
    <div class="why"><h4>Why it ranks · ${s.toFixed(1)}</h4><ul>${R.map(([d, t]) => `<li><b class="num" style="color:${d.startsWith("-") ? "var(--bad)" : "var(--good)"}">${esc(d)}</b> ${esc(t)}</li>`).join("")}</ul></div>
    ${added}${i.summary && i.src !== "board" ? `<p style="color:var(--ink-2)">${esc(i.summary)}</p>` : ""}
    ${i.body ? `<div class="body">${esc(i.body)}</div>` : ""}</aside>`;
}

// ---------- render: app ----------
function render() {
  const root = $("#root");
  if (!S.shared) return;
  for (const i of S.items) i._sc = undefined;
  const c = counts(), n = newCounts(), v = VIEWS.find((x) => x.id === S.view) || VIEWS[0];
  const xs = visible(), shown = xs.slice(0, S.limit);
  const views = VIEWS.filter((x) => !x.personal || S.personal);
  const navs = views.map((x) => `<button class="nav ${x.id === S.view ? "on" : ""}" data-view="${x.id}">${ic(x.icon)}${x.label}<span class="ct num ${n[x.id] && x.id !== "saved" ? "new" : ""}">${n[x.id] && x.id !== "saved" ? "+" + n[x.id] : c[x.id] || ""}</span></button>`).join("");
  const health = Object.entries(S.shared.meta?.health || {}).map(([k, h]) => `<span><span class="dot ${h.ok ? "ok" : h.ok === false ? "bad" : ""}"></span>${k}</span>`).join("");
  let list;
  if (!xs.length) list = `<div class="empty"><b>${S.view === "saved" ? "Nothing saved yet" : "No matches"}</b>${S.view === "saved" ? "Press s on any item to save it." : "Loosen a filter, widen the time window, or edit your profile."}</div>`;
  else if (S.view === "today") {
    const groups = [["Jobs", shown.filter(isJob)], ["Opportunities", shown.filter((i) => i.src === "opp")]];
    let k = 0; list = groups.filter((g) => g[1].length).map(([t, g]) => `<div class="group">${t} · ${g.length}</div>${g.map((i) => card(i, k++)).join("")}`).join("");
  } else list = shown.map(card).join("") + (xs.length > S.limit ? `<div style="text-align:center;padding:16px"><button class="btn" data-cmd="more">Show ${Math.min(120, xs.length - S.limit)} more of ${xs.length - S.limit}</button></div>` : "");
  const anim = S._anim; S._anim = false;
  root.innerHTML = `<div class="app ${anim ? "" : "noanim"}">
    <nav class="side" aria-label="Sections"><div class="brand"><div class="radar sm"></div>job-radar</div>${navs}
      <div class="side-sec">You</div>
      <button class="nav" data-cmd="profile">${ic("user")}${esc(S.profile?.name || "Profile")}</button>
      ${S.personal ? "" : `<button class="nav" data-cmd="tgkey">${ic("key")}Add personal key</button>`}
      <button class="nav" data-cmd="theme">${ic("moon")}Theme</button>
      <button class="nav" data-cmd="lock">${ic("lock")}Lock</button>
      <div class="side-foot"><div>Updated ${ago(S.shared.meta?.generated)} ago · <span class="kbd">⌘K</span></div><div class="health">${health}</div></div></nav>
    <div class="main"><section class="feed">
      <div class="head"><div><h2>${v.label}</h2><div class="sub">${v.sub} · <span class="num">${xs.length}</span></div></div><span class="grow"></span>
        <label class="search">${ic("search")}<input class="input" id="q" placeholder="Search roles, companies, places" value="${esc(S.q)}" aria-label="Search"><span class="kbd">/</span></label></div>
      <div class="bar">${filterBar()}</div>
      <div class="list" role="list">${list}</div></section>${detail()}</div>
    <nav class="tabbar">${views.filter((x) => x.id !== "saved" || true).slice(0, 5).map((x) => `<button class="${x.id === S.view ? "on" : ""}" data-view="${x.id}">${ic(x.icon)}${x.label}${n[x.id] && x.id !== "saved" ? `<span class="badge">${n[x.id] > 99 ? "99+" : n[x.id]}</span>` : ""}</button>`).join("")}</nav></div>`;
  const q = $("#q"); if (document.activeElement?.id !== "q" && S._refocus) { q.focus(); q.setSelectionRange(q.value.length, q.value.length); S._refocus = false; }
}

// ---------- unlock / profile / modals ----------
function lockScreen(msg = "") {
  $("#root").innerHTML = `<main class="lock"><form class="lock-card" id="unlock" autocomplete="off">
    <div class="brand"><div class="radar"></div>job-radar</div>
    <h1>Fresh roles, before everyone else.</h1><p>Internships, new-grad jobs and funded opportunities, refreshed every 6 hours.</p>
    <div class="field"><label for="pp">Passphrase</label><input class="input" id="pp" type="password" autocomplete="current-password" autofocus required></div>
    <label class="check"><input type="checkbox" id="rem" checked> Remember on this device</label>
    <button class="btn primary block" style="margin-top:16px" id="go">Unlock</button><div class="err" id="err">${esc(msg)}</div>
    <div class="fine">Data is encrypted. Your passphrase never leaves this browser.</div></form></main>`;
  $("#unlock").onsubmit = async (e) => {
    e.preventDefault(); const btn = $("#go"); btn.textContent = "Unlocking…"; btn.disabled = true;
    const pass = $("#pp").value;
    try { await unlock(pass, $("#rem").checked); } catch (err) {
      let msg = "Wrong passphrase, or data not built yet.";
      try { const b = await fetchBlob("tg.enc"); await decrypt(b, await deriveKey(pass, b.salt, b.iter)); msg = "That is your personal Telegram key. Enter the shared passphrase here first, then use \"Add personal key\" in the sidebar."; } catch {}
      lockScreen(msg);
    }
  };
}
async function unlock(pass, remember) {
  const blob = await fetchBlob("data.enc");
  const key = await deriveKey(pass, blob.salt, blob.iter);
  const data = await decrypt(blob, key);
  if (remember) ls.set("k1", b64.to(await crypto.subtle.exportKey("raw", key)));
  await boot(data);
}
async function addPersonal(pass, remember) {
  const blob = await fetchBlob("tg.enc");
  const key = await deriveKey(pass, blob.salt, blob.iter);
  S.personal = await decrypt(blob, key);
  if (remember) ls.set("k2", b64.to(await crypto.subtle.exportKey("raw", key)));
  mergeItems(); render(); toast("Telegram unlocked");
}
function mergeItems() { S.items = [...(S.shared?.items || []), ...(S.personal?.items || [])]; }
async function boot(data) {
  S.shared = data; S._anim = true;
  const k2 = ls.get("k2", null);
  if (k2) { try { S.personal = await decrypt(await fetchBlob("tg.enc"), await importRaw(k2)); } catch { S.personal = null; } }
  mergeItems();
  if (!S.profile) { render(); profileModal(true); } else render();
  setTimeout(() => ls.set("lastVisit", NOW), 4000);
}
function modal(html, onMount) {
  const el = document.createElement("div"); el.className = "scrim"; el.innerHTML = html;
  el.addEventListener("click", (e) => { if (e.target === el) el.remove(); });
  document.body.appendChild(el); onMount?.(el); return el;
}
function profileModal(first = false) {
  const p = Object.assign({}, DEFAULT_PROFILE, S.profile || {});
  const opt = (key, val, lab, multi = true) => `<button type="button" class="chip ${multi ? (p[key].includes(val) ? "on" : "") : p[key] === val ? "on" : ""}" data-k="${key}" data-v="${val}" data-multi="${multi}">${lab}</button>`;
  modal(`<form class="modal" id="pf"><h3>${first ? "Set up your radar" : "Your profile"}</h3><div class="sub">Ranking is personal and stays on this device. Each person sets their own.</div>
    <div class="field"><label>Name</label><input class="input" name="name" value="${esc(p.name)}" placeholder="e.g. Harsh"></div>
    <div class="field"><label>Graduation year</label><div class="opts">${[2025, 2026, 2027, 2028].map((y) => opt("grad", y, y, false)).join("")}</div></div>
    <div class="field"><label>Locations</label><div class="opts">${[["blr", "Bengaluru"], ["india", "Anywhere in India"], ["remote", "Remote"], ["anywhere", "Abroad too"]].map(([v, l]) => opt("locs", v, l)).join("")}</div></div>
    <div class="field"><label>Tracks</label><div class="opts">${[["swe", "SWE"], ["backend", "Backend"], ["data", "Data"], ["ai", "AI / ML"], ["infra", "Infra / DevOps"], ["frontend", "Frontend"], ["mobile", "Mobile"]].map(([v, l]) => opt("tracks", v, l)).join("")}</div></div>
    <div class="field"><label>Looking for</label><div class="opts">${[["intern", "Internships"], ["fulltime", "Full-time"]].map(([v, l]) => opt("kinds", v, l)).join("")}</div></div>
    <label class="check"><input type="checkbox" name="women" ${p.women ? "checked" : ""}> Show women-focused programs</label>
    <div class="field" style="margin-top:14px"><label>Community "closed" reports</label><div class="row" style="flex-wrap:wrap">
      <label class="check"><input type="checkbox" name="trust" ${S.f.trust ? "checked" : ""}> Trust reports from others</label>
      <select class="sel" name="trustMin" style="height:30px;border-radius:8px;border:1px solid var(--line-2);background:var(--bg-2);padding:0 8px">${[1, 2, 3].map((n) => `<option value="${n}" ${S.f.trustMin === n ? "selected" : ""}>Hide at ${n}+ report${n > 1 ? "s" : ""}</option>`).join("")}</select></div></div>
    <div class="row" style="margin-top:20px;justify-content:flex-end"><button class="btn primary" type="submit">Save</button></div></form>`, (el) => {
    el.querySelectorAll("[data-k]").forEach((b) => b.onclick = () => {
      const k = b.dataset.k, v = isNaN(+b.dataset.v) ? b.dataset.v : +b.dataset.v;
      if (b.dataset.multi === "true") { p[k] = p[k].includes(v) ? p[k].filter((x) => x !== v) : [...p[k], v]; b.classList.toggle("on"); }
      else { p[k] = v; el.querySelectorAll(`[data-k="${k}"]`).forEach((x) => x.classList.toggle("on", x === b)); }
    });
    $("#pf", el).onsubmit = (e) => { e.preventDefault(); const fd = new FormData(e.target); p.name = fd.get("name").trim(); p.women = !!fd.get("women");
      if (!p.locs.length) p.locs = ["anywhere"]; if (!p.kinds.length) p.kinds = ["intern", "fulltime"];
      S.f.trust = !!fd.get("trust"); S.f.trustMin = +fd.get("trustMin") || 1; saveF();
      S.profile = p; ls.set("profile", p); el.remove(); render(); toast("Profile saved"); };
  });
}
function tgModal() {
  modal(`<form class="modal" id="tk"><h3>Personal key</h3><div class="sub">Unlocks the Telegram section on this device. Only the group member has this key.</div>
    <div class="field"><label>Personal passphrase</label><input class="input" type="password" id="k" autofocus required></div>
    <label class="check"><input type="checkbox" id="r" checked> Remember on this device</label><div class="err" id="e"></div>
    <div class="row" style="margin-top:16px;justify-content:flex-end"><button class="btn primary">Unlock Telegram</button></div></form>`, (el) => {
    $("#tk", el).onsubmit = async (e) => { e.preventDefault(); try { await addPersonal($("#k", el).value, $("#r", el).checked); el.remove(); } catch { $("#e", el).textContent = "Wrong key, or no Telegram data in this build."; } };
  });
}
function helpModal() {
  modal(`<div class="modal"><h3>Keyboard</h3><div class="sub">Everything works without a mouse.</div><div class="keys">
    <span class="kbd">⌘K</span><span>Command palette</span><span class="kbd">/</span><span>Search</span><span class="kbd">j / k</span><span>Next / previous</span>
    <span class="kbd">o</span><span>Open apply link</span><span class="kbd">s</span><span>Save</span><span class="kbd">a</span><span>Mark applied</span><span class="kbd">x</span><span>Hide</span>
    <span class="kbd">1–6</span><span>Switch section</span><span class="kbd">Esc</span><span>Close panel</span><span class="kbd">?</span><span>This help</span></div></div>`);
}
function palette() {
  const cmds = [...VIEWS.filter((v) => !v.personal || S.personal).map((v) => ({ t: "Go to " + v.label, run: () => go(v.id) })),
    { t: "Edit profile", run: () => profileModal() }, { t: "Toggle theme", run: toggleTheme }, { t: "Export saved & applied (JSON)", run: exportMarks },
    { t: "Import saved & applied", run: importMarks }, { t: S.personal ? "Forget personal key" : "Add personal key", run: () => S.personal ? (ls.del("k2"), S.personal = null, mergeItems(), render()) : tgModal() },
    { t: "Keyboard shortcuts", run: helpModal }, { t: "Lock", run: lockApp }];
  const el = modal(`<div class="modal pal"><input id="pi" placeholder="Type a command or search jobs…" autofocus><div id="po"></div></div>`);
  let sel = 0, rows = [];
  const draw = () => { const q = $("#pi", el).value.toLowerCase();
    const jobs = q.length > 1 ? S.items.filter((i) => (i.title + " " + i.org).toLowerCase().includes(q)).slice(0, 6).map((i) => ({ t: i.org + " · " + i.title, sub: i.src, run: () => { go(i.src === "telegram" ? "telegram" : i.src === "opp" ? "opps" : i.src === "program" ? "programs" : "jobs"); S.sel = i.id; render(); } })) : [];
    rows = [...cmds.filter((c) => c.t.toLowerCase().includes(q)), ...jobs]; sel = Math.min(sel, rows.length - 1);
    $("#po", el).innerHTML = rows.map((r, k) => `<div class="opt ${k === sel ? "on" : ""}" data-k="${k}">${esc(r.t)}<small>${esc(r.sub || "")}</small></div>`).join(""); };
  draw();
  $("#pi", el).oninput = () => { sel = 0; draw(); };
  $("#pi", el).onkeydown = (e) => { if (e.key === "ArrowDown") { sel = Math.min(sel + 1, rows.length - 1); draw(); e.preventDefault(); }
    else if (e.key === "ArrowUp") { sel = Math.max(sel - 1, 0); draw(); e.preventDefault(); }
    else if (e.key === "Enter" && rows[sel]) { el.remove(); rows[sel].run(); } else if (e.key === "Escape") el.remove(); };
  $("#po", el).onclick = (e) => { const o = e.target.closest("[data-k]"); if (o) { el.remove(); rows[+o.dataset.k].run(); } };
}
function exportMarks() { const blob = new Blob([JSON.stringify({ marks: S.marks, profile: S.profile }, null, 1)], { type: "application/json" }); const a = document.createElement("a"); a.href = URL.createObjectURL(blob); a.download = "job-radar-" + new Date().toISOString().slice(0, 10) + ".json"; a.click(); }
function importMarks() { const inp = document.createElement("input"); inp.type = "file"; inp.accept = "application/json"; inp.onchange = async () => { try { const d = JSON.parse(await inp.files[0].text()); Object.assign(S.marks, d.marks || {}); ls.set("marks", S.marks); render(); toast("Imported"); } catch { toast("Could not read file"); } }; inp.click(); }
function toggleTheme() { const cur = document.documentElement.dataset.theme || (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light"); const nx = cur === "dark" ? "light" : "dark"; document.documentElement.dataset.theme = nx; ls.set("theme", nx); }
function lockApp() { ls.del("k1"); ls.del("k2"); S.shared = S.personal = null; S.items = []; lockScreen(); }
function toast(t) { document.querySelector(".toast")?.remove(); const el = document.createElement("div"); el.className = "toast"; el.textContent = t; document.body.appendChild(el); setTimeout(() => el.remove(), 1800); }
function go(view) { S._anim = true; S.view = view; S.sel = null; S.limit = 120; ls.set("view", view); render(); window.scrollTo(0, 0); }

// ---------- events ----------
document.addEventListener("click", (e) => {
  const t = e.target.closest("[data-view],[data-f],[data-chip],[data-toggle],[data-cmd],[data-act],[data-report],.card");
  if (!t || !S.shared) return;
  if (t.dataset.report) { e.stopPropagation(); return reportClosed(t.dataset.report); }
  if (t.dataset.view) return go(t.dataset.view);
  if (t.dataset.f) { S.f[t.dataset.f] = t.dataset.v; saveF(); return render(); }
  if (t.dataset.chip) { const k = t.dataset.chip, v = t.dataset.v; S.f[k] = S.f[k].includes(v) ? S.f[k].filter((x) => x !== v) : [...S.f[k], v]; saveF(); return render(); }
  if (t.dataset.toggle) { S.f[t.dataset.toggle] = !S.f[t.dataset.toggle]; saveF(); return render(); }
  if (t.dataset.act) { e.stopPropagation(); const id = t.dataset.id || t.closest(".card")?.dataset.id; if (id) setMark(id, t.dataset.act); return; }
  if (t.dataset.cmd) return ({ profile: () => profileModal(), tgkey: tgModal, theme: toggleTheme, lock: lockApp, close: () => { S.sel = null; render(); }, more: () => { S.limit += 120; render(); } })[t.dataset.cmd]?.();
  if (t.classList.contains("card")) { S.sel = t.dataset.id; render(); }
});
document.addEventListener("input", (e) => { if (e.target.id === "q") { S.q = e.target.value; S._refocus = true; render(); } });
document.addEventListener("change", (e) => {
  if (e.target.matches("[data-sort]")) S.f.sort = e.target.value;
  else if (e.target.matches("[data-country]")) S.f.country = e.target.value;
  else if (e.target.matches("[data-odue]")) S.f.odue = e.target.value;
  else return;
  saveF(); render();
});
document.addEventListener("keydown", (e) => {
  if (!S.shared) return;
  if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") { e.preventDefault(); return palette(); }
  if (document.querySelector(".scrim")) { if (e.key === "Escape") document.querySelector(".scrim").remove(); return; }
  if (e.target.matches("input, textarea, select")) { if (e.key === "Escape") e.target.blur(); return; }
  const xs = visible().slice(0, S.limit), idx = xs.findIndex((i) => i.id === S.sel);
  const k = e.key;
  if (k === "/") { e.preventDefault(); $("#q")?.focus(); }
  else if (k === "j" || k === "ArrowDown") { e.preventDefault(); const n = xs[Math.min(idx + 1, xs.length - 1)]; if (n) { S.sel = n.id; render(); document.querySelector(`[data-id="${CSS.escape(n.id)}"]`)?.scrollIntoView({ block: "nearest" }); } }
  else if (k === "k" || k === "ArrowUp") { e.preventDefault(); const n = xs[Math.max(idx - 1, 0)]; if (n) { S.sel = n.id; render(); document.querySelector(`[data-id="${CSS.escape(n.id)}"]`)?.scrollIntoView({ block: "nearest" }); } }
  else if (k === "o" && S.sel) { const i = S.items.find((x) => x.id === S.sel); const u = i?.apply?.[0]?.url || i?.url; if (u) window.open(safeUrl(u), "_blank", "noopener"); }
  else if ((k === "s" || k === "a" || k === "x") && S.sel) setMark(S.sel, { s: "save", a: "applied", x: "hide" }[k]);
  else if (k === "Escape") { S.sel = null; render(); }
  else if (k === "?") helpModal();
  else if (/^[1-6]$/.test(k)) { const v = VIEWS.filter((x) => !x.personal || S.personal)[+k - 1]; if (v) go(v.id); }
});

// ---------- start ----------
(async () => {
  const th = ls.get("theme", null); if (th) document.documentElement.dataset.theme = th;
  const k1 = ls.get("k1", null);
  if (k1) {
    $("#root").innerHTML = `<main class="lock"><div style="width:min(720px,100%)">${'<div class="skel"></div>'.repeat(6)}</div></main>`;
    try { const blob = await fetchBlob("data.enc"); return boot(await decrypt(blob, await importRaw(k1))); } catch { ls.del("k1"); }
  }
  lockScreen();
})();
