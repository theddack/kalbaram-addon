// 실사용 기록의 한 시점을 되살려, 추천된 아이템의 점수가 어느 계산 단계에서 커졌는지 쪼개 본다.
// (v0.1.96 기획서 Phase 1 §7.2 — 계산·추천 공식은 건드리지 않는 읽기 전용 도구)
//
//   node tools/why_item.js <events.json> <초>                 그 시점 추천과 점수 분해
//   node tools/why_item.js <events.json> <초> --augs A,B      증강을 바꿔서 (인식 증강 vs 실제 증강 A/B)
//   node tools/why_item.js <events.json> <초> --only 구원,월식 특정 아이템만
//   node tools/why_item.js <events.json> <초> --mode balanced 컨셉 강제 (기본은 화면과 같게)
//
// 점수 = 4 × Σ(지표가중치 × 맨몸대비 이득) + 0.4 × 태그점수   (web/scoring.js rankItems)
const fs = require("fs");
const path = require("path");
const WEB = path.join(__dirname, "..", "web");
global.Stats = global.Stats || require(path.join(WEB, "stats.js"));
const S = require(path.join(WEB, "scoring.js"));
const R = require("./rec_baseline.js");

const NUM_K = 4, TAG_K = 0.4;
const PARTS = ["combo", "dps", "ehp", "support", "mobility", "control"];
const LABEL = { combo: "한타 피해", dps: "초당 피해", ehp: "버티는 힘", support: "지원", mobility: "기동", control: "제어" };

const args = process.argv.slice(2);
const flag = (n, dflt) => { const i = args.indexOf(n); return i < 0 ? dflt : args[i + 1]; };
const file = args[0], at = parseFloat(args[1]);
if (!file || !isFinite(at)) { console.log("사용법: node tools/why_item.js <events.json> <초> [--augs ..] [--only ..] [--mode ..]"); process.exit(1); }

const ev = JSON.parse(fs.readFileSync(file, "utf8"));
const upto = (kind) => ev.filter((e) => e.kind === kind && e.t <= at).pop();
const start = ev.find((e) => e.kind === "start") || {};
const itemsEv = upto("items") || {};
const statEv = upto("statcheck") || {};
const enemyEv = upto("enemy") || {};
// 적 마법 비율: 그 시점 화면이 실제로 쓴 값 (기록된 안내 문구에서)
const mg = (enemyEv.advice || []).map((s) => (s.match(/마법\s+(\d+)%/) || [])[1]).find(Boolean);
const enemyMagic = mg ? Number(mg) / 100 : null;

const d = R.load();
const champ = d.champions.find((c) => c.id === start.champion);
if (!champ) { console.log("챔피언을 못 찾음:", start.champion); process.exit(1); }
const augIds = flag("--augs") ? flag("--augs").split(",").filter(Boolean) : (statEv.augs || []);
const chosen = augIds.map((id) => d.augments.find((a) => a.id === id) || d.augments.find((a) => a.name === id)).filter(Boolean);
const fixed = (itemsEv.items || []).map((id) => d.items.find((x) => x.id === String(id))).filter((i) => i && i.kind === "legendary");
const mode = flag("--mode") || (chosen.length ? "augment" : "balanced");
const opts = { aram: true, ...(enemyMagic != null ? { enemyMagic } : {}) };

console.log(`판 ${path.basename(path.dirname(file))} · ${at}초`);
console.log(`  챔피언 ${champ.id} · 레벨 ${itemsEv.level ?? statEv.level ?? "?"} · 가진 완성 아이템 [${fixed.map((i) => i.name).join(", ") || "없음"}]`);
console.log(`  고른 증강 [${chosen.map((a) => a.name).join(", ") || "없음"}]${flag("--augs") ? "  ← 바꿔 넣음" : ""}`);
console.log(`  상대 ${(start.enemies || []).join("·")} · 적 마법 ${enemyMagic != null ? Math.round(enemyMagic * 100) + "%" : "모름"}`);
console.log(`  기준 상대(TARGET) ${JSON.stringify(enemyEv.target || global.Stats.DEFAULT_TARGET)} · 빌드 컨셉 "${mode}"\n`);

// 그 판이 실제로 쓰던 기준 상대를 그대로 넣는다 (이게 빠지면 기본 기준 상대로 계산돼 점수가 달라진다)
if (enemyEv.target) global.Stats.setTarget(enemyEv.target);
S.clearMemo();

const w = S.profile(champ, d.tags);
let rows = S.rankItems(d.items, w, chosen, fixed, d.rules, champ, opts, mode);
// 화면(app.js renderNextBuy)과 같은 거르개: 전설 · (신발 없으면) 신발 · 증강이 직접 요구하는 특수 아이템.
// 이걸 빼면 칼바람 전용 특수 아이템(궁극의 히드라 6000G 등)이 1순위로 올라와, 화면에 안 뜨는 것을 분석하게 된다.
if (!args.includes("--raw")) {
  const ctxF = S.augContext(chosen, d.rules, champ);
  const hasBoots = fixed.some((i) => i.kind === "boots");
  rows = rows.filter((r) => r.item.kind === "legendary" || (r.item.kind === "boots" && !hasBoots)
    || (r.item.kind === "special" && ctxF.wanted[r.item.name]));
}

// 화면과 같은 마지막 단계: 점수가 비슷하면 근거 순서로 다시 세운다 (tieOrder).
// 계산 1위와 화면 1위가 다르면 여기서 갈린 것 — 그 사실을 그대로 보여 준다.
const calcTop = rows.map((r) => r.item.name);
{
  const ctxT = S.augContext(chosen, d.rules, champ);
  const syn = chosen.length ? S.itemSynergy(d.items, w, chosen, fixed, d.rules, champ, opts) : {};
  const links = rows.filter((r) => syn[r.item.id] && syn[r.item.id].delta > 0.1)
    .sort((a, b) => syn[b.item.id].delta - syn[a.item.id].delta).slice(0, 6).map((r) => r.item.id);
  for (const r of rows) r.synergy = links.includes(r.item.id) || !!ctxT.wanted[r.item.name];
  const official = S.officialWeights(champ, 1) || {};
  const prio = (r) => (ctxT.wanted[r.item.name] ? 0 : r.synergy ? 1 : official[r.item.id] ? 2 : 3);
  rows = S.tieOrder(rows, prio);
}
if (rows[0].item.name !== calcTop[0]) {
  console.log(`※ 계산 1위는 ${calcTop[0]} 인데 화면 1위는 ${rows[0].item.name} 입니다 — ${rows[0].tie || "근거 순서(tieOrder)"}`);
}

// 지표 가중치(mw)는 엔진 안에만 있다. 공식 score = 4·Σ(mw_k · gain_k) + 0.4·tag 를
// 모든 아이템에 대해 세워 최소제곱으로 되풀어 낸다 → 엔진이 실제로 쓴 값. 잔차를 같이 찍어 확인한다.
function solveMw(rs) {
  const use = rs.filter((r) => r.gain && isFinite(r.score));
  if (use.length < PARTS.length + 2) return null;
  const n = PARTS.length;
  const A = Array.from({ length: n }, () => new Array(n + 1).fill(0));
  for (const r of use) {
    const y = (r.score - TAG_K * r.tagScore) / NUM_K;
    const g = PARTS.map((p) => r.gain[p] || 0);
    for (let i = 0; i < n; i++) { for (let j = 0; j < n; j++) A[i][j] += g[i] * g[j]; A[i][n] += g[i] * y; }
  }
  for (let i = 0; i < n; i++) {   // 가우스 소거 (부분 피벗)
    let p = i;
    for (let k = i + 1; k < n; k++) if (Math.abs(A[k][i]) > Math.abs(A[p][i])) p = k;
    if (Math.abs(A[p][i]) < 1e-12) { A[i][i] += 1e-9; p = i; }   // 그 지표 이득이 전부 0이면 가중치를 가를 수 없다
    [A[i], A[p]] = [A[p], A[i]];
    for (let k = 0; k < n; k++) { if (k === i) continue; const f = A[k][i] / A[i][i]; for (let j = i; j <= n; j++) A[k][j] -= f * A[i][j]; }
  }
  const mw = {}; PARTS.forEach((p, i) => { mw[p] = A[i][n] / A[i][i]; });
  let worst = 0;
  for (const r of use) {
    const est = NUM_K * PARTS.reduce((a, p) => a + mw[p] * (r.gain[p] || 0), 0) + TAG_K * r.tagScore;
    worst = Math.max(worst, Math.abs(est - r.score));
  }
  return { mw, worst, n: use.length };
}
const sol = solveMw(rows);

const only = flag("--only") ? flag("--only").split(",") : null;
const show = only ? rows.filter((r) => only.some((n) => r.item.name.includes(n))) : rows.slice(0, Number(flag("--top", 8)));

const pad = (s, n) => { s = String(s); let wd = 0; for (const ch of s) wd += ch.charCodeAt(0) > 0x1100 ? 2 : 1; return s + " ".repeat(Math.max(1, n - wd)); };
const num = (x, n = 3) => (x >= 0 ? " " : "") + x.toFixed(n);

console.log("순위 " + rows.slice(0, 6).map((r, i) => `${i + 1}.${r.item.name}`).join(" "));
console.log();
console.log(pad("아이템", 20) + pad("점수", 8) + pad("태그", 8) + PARTS.map((p) => pad(LABEL[p], 10)).join(""));
console.log("  (맨몸 대비 지표 이득)");
for (const r of show) {
  const g = r.gain || {};
  console.log(pad(r.item.name, 20) + pad(num(r.score), 8) + pad(num(r.tagScore), 8) + PARTS.map((p) => pad(num(g[p] || 0), 10)).join(""));
}
if (sol) {
  console.log(`\n엔진이 쓴 지표 가중치 (되풀어 냄, 아이템 ${sol.n}개 · 최대 오차 ${sol.worst.toExponential(1)}):`);
  console.log("  " + PARTS.map((p) => `${LABEL[p]} ${sol.mw[p].toFixed(3)}`).join(" · "));
  console.log(`\n점수 기여 = 4 × 가중치 × 이득   (합계 = 점수)`);
  console.log(pad("아이템", 20) + pad("점수", 8) + pad("태그×0.4", 10) + PARTS.map((p) => pad(LABEL[p], 10)).join(""));
  for (const r of show) {
    const g = r.gain || {};
    console.log(pad(r.item.name, 20) + pad(num(r.score), 8) + pad(num(r.tagScore * TAG_K), 10) +
      PARTS.map((p) => pad(num(NUM_K * sol.mw[p] * (g[p] || 0)), 10)).join(""));
  }
}
