// 실제 플레이 기록의 능력치 대조(statcheck)를 지금 엔진으로 다시 계산해 게임 값과 맞춰 본다.
//
//   node tools/p6_statcheck_recheck.js            14판(보고서가 분석한 판)만
//   node tools/p6_statcheck_recheck.js --all      폴더에 있는 판 전부
//   node tools/p6_statcheck_recheck.js --miss     재현 못 한 칸을 갈래로 나눠 보여 준다
//
// 한 칸을 두 번 계산한다.
//   수정 전(pre)  — 근접 보정 값(modeStats.meleeARMOR/meleeMR)을 0 으로 두고 계산. 그때 앱이 돌던 엔진과 같다
//   수정 후(post) — 지금 엔진 그대로
// '재현'이란 pre 가 로그에 남은 그때 계산값과 같은 것. 재현 안 되는 칸은 로그에 없는 상태
// (전투 지속시간·모루 보정 따위)가 섞인 것이라 '고쳐졌다/아니다' 판정에서 뺀다 — 빼는 수를 함께 찍는다.
const fs = require("fs");
const path = require("path");
const ROOT = path.join(__dirname, "..");
const R = require(path.join(ROOT, "tools", "rec_baseline.js"));
const S = require(path.join(ROOT, "web", "scoring.js"));
const St = require(path.join(ROOT, "web", "stats.js"));

const LOGS = process.env.KB_LOGS || "E:/Downloads/06.Up/칼바람증강Addon/data/logs/games";
// Phase 6 보고서가 분석한 14판. 뒤에 더 모인 판을 섞으면 이전 수와 비교가 안 되므로 기본은 이 목록만 본다
const ANALYZED = [
  "20261127_004431_Qiyana", "20261129_084709_Ashe", "20261129_090541_Lucian",
  "20261129_095523_Caitlyn", "20261129_133917_Caitlyn", "20261129_141022_Pantheon",
  "20261129_221413_Veigar", "20261129_223347_Volibear", "20261129_225421_KogMaw",
  "20261129_230135_Zaahen", "20261129_232048_Sivir", "20261130_222937_Quinn",
  "20261130_223948_Graves", "20261203_222537_MissFortune",
];
const KEYS = ["HP", "AD", "AP", "AS", "CRIT", "ARMOR", "MR", "HASTE", "MS", "LETHALITY", "LS"];
const KO = { HP: "체력", AD: "공격력", AP: "주문력", AS: "공격 속도", CRIT: "치명타", ARMOR: "방어력",
  MR: "마법 저항력", HASTE: "스킬 가속", MS: "이동 속도", LETHALITY: "물리 관통력", LS: "생명력 흡수" };
const TOL_ABS = { AS: 0.01, CRIT: 0.01, LS: 0.01, MS: 1.0, HASTE: 1.0 };
const off = (k, calc, real) => Math.abs(calc - real) > Math.max(TOL_ABS[k] || 0, Math.abs(real) * 0.05);

function collect(all) {
  const d = R.load();
  S.attachSimilar(d.champions, null, d.items);
  // '수정 전' 엔진을 흉내 낸다 = 이번에 고친 것만 되돌린다 (그 밖은 똑같다)
  //   ① 근접 보정(modeStats.meleeARMOR/meleeMR) 을 0 으로
  //   ② 이번에 끈 일반 칼바람 보정(aramOff)을 다시 켠다 — 이 판들을 돌 때는 켜져 있었다.
  //      예전부터 꺼져 있던 챔피언(신드라 등)은 건드리지 않는다
  const UNDO_ARAMOFF = ["Qiyana"];  // v0.1.96 P0-1 에서 끈 챔피언
  const pre = new Map();
  for (const c of d.champions) {
    const p = { ...c, modeStats: { ...c.modeStats, meleeARMOR: 0, meleeMR: 0 } };
    if (UNDO_ARAMOFF.includes(c.id) && c.aramOff) p.aram = { ...(c.aram || {}), ...c.aramOff };
    pre.set(c.id, p);
  }
  const rows = [];
  const games = fs.readdirSync(LOGS).filter((g) => (all || ANALYZED.includes(g))
    && fs.existsSync(path.join(LOGS, g, "events.json")));
  for (const g of games) {
    const ev = JSON.parse(fs.readFileSync(path.join(LOGS, g, "events.json"), "utf8"));
    const champId = (ev.find((x) => x.kind === "start") || {}).champion;
    const c = d.champions.find((x) => x.id === champId);
    if (!c) { console.log(`  (건너뜀) ${g}: 챔피언 '${champId}' 을 데이터에서 못 찾음`); continue; }
    for (const x of ev) {
      if (x.kind !== "statcheck") continue;
      const items = (x.items || []).map((id) => d.items.find((i) => i.id === id)).filter(Boolean);
      const augs = (x.augs || []).map((id) => d.augments.find((a) => a.id === id)).filter(Boolean);
      const run = (champ) => {
        const cc = S.withChosenFeatures ? S.withChosenFeatures(champ, augs, d.rules) : champ;
        return { melee: !!cc.melee,
          t: St.computeStats(cc, x.level || 1, items, S.augStatsOf(augs, d.rules, cc), { aram: true, now: true }).total };
      };
      const A = run(pre.get(champId)), B = run(c);
      for (const k of KEYS) {
        const p = (x.rows || {})[k];
        if (!p || p[0] == null || p[1] == null) continue;
        rows.push({ game: g, champ: champId, melee: B.melee, k, t: x.t, level: x.level,
          pre: A.t[k], post: B.t[k], old: p[0], real: p[1], nItems: items.length, nAugs: augs.length,
          repro: Math.abs(A.t[k] - p[0]) < 0.02 });
      }
    }
  }
  return { rows, games };
}

const all = process.argv.includes("--all");
const { rows, games } = collect(all);
const repro = rows.filter((r) => r.repro);
console.log(`판 ${games.length}개 · 대조 칸 ${rows.length}개${all ? " (폴더 전체)" : " (보고서가 분석한 14판)"}`);
console.log(`  수정 전 엔진이 그때 앱 값을 그대로 재현한 칸 ${repro.length} (${(repro.length / rows.length * 100).toFixed(1)}%)`);
console.log(`  재현 못 한 칸 ${rows.length - repro.length} — 로그에 없는 상태(전투 지속시간·모루 보정 등)가 섞여 판정에서 뺀다`);

const oldOff = repro.filter((r) => off(r.k, r.pre, r.real));
const newOff = repro.filter((r) => off(r.k, r.post, r.real));
console.log(`\n[재현된 칸만] 어긋남: 수정 전 ${oldOff.length} → 수정 후 ${newOff.length} (${oldOff.length - newOff.length}칸 해소)`);

// 게임 값 − 그때 계산값 이 딱 +15 였던 칸 (근접 보정 누락의 표식)
const was15all = rows.filter((r) => (r.k === "ARMOR" || r.k === "MR") && Math.abs(r.real - r.old - 15) < 0.01);
const was15 = was15all.filter((r) => r.repro);
const fixed = was15.filter((r) => !off(r.k, r.post, r.real));
console.log(`\n딱 +15 였던 칸 ${was15all.length} = 재현 ${was15.length} + 미재현 ${was15all.length - was15.length}`);
console.log(`  재현된 ${was15.length}칸 중 수정 뒤 맞는 칸 ${fixed.length} (${(fixed.length / Math.max(1, was15.length) * 100).toFixed(1)}%)`);
const m15 = was15all.filter((r) => !r.repro);
if (m15.length) {
  const byc = {};
  for (const r of m15) { const key = `${r.champ} ${KO[r.k]}`; byc[key] = (byc[key] || 0) + 1; }
  console.log(`  미재현 ${m15.length}칸 (판정 범위 밖, 챔피언별):`);
  Object.entries(byc).sort((a, b) => b[1] - a[1]).forEach(([k, n]) => console.log(`    ${k}: ${n}`));
  const up = m15.filter((r) => r.post > r.pre + 1e-9);
  console.log(`    이 중 수정으로 값이 오른 칸 ${up.length} — 방향은 같지만 '맞았다'고는 세지 않는다`);
}

const moved = rows.filter((r) => Math.abs(r.post - r.pre) > 1e-9);
const rangedMoved = moved.filter((r) => !r.melee);
console.log(`\n수정으로 값이 달라진 칸 ${moved.length} · 그중 원거리 ${rangedMoved.length}`);
const byd = {};
for (const r of moved) { const key = (r.post - r.pre).toFixed(2); byd[key] = (byd[key] || 0) + 1; }
Object.entries(byd).sort((a, b) => b[1] - a[1]).forEach(([k, n]) => console.log(`  ${k > 0 ? "+" : ""}${k} : ${n}칸`));

if (process.argv.includes("--miss")) {
  console.log("\n[재현 못 한 칸] 챔피언·능력치별:");
  const c = {};
  for (const r of rows.filter((r) => !r.repro)) { const key = `${r.champ} ${KO[r.k]}`; c[key] = (c[key] || 0) + 1; }
  Object.entries(c).sort((a, b) => b[1] - a[1]).slice(0, 25)
    .forEach(([k, n]) => console.log(`   ${k}: ${n}`));
}

// 보고서의 '323건'과 맞춰 보기: 어긋남으로 센 것만 (5% 허용 범위 안이라 안 센 칸은 뺀다)
const was15off = was15all.filter((r) => off(r.k, r.old, r.real));  // 보고서와 같게 로그에 남은 계산값으로 센다
console.log(`\n딱 +15 인 칸 ${was15all.length} 중 '어긋남'으로 센 것 ${was15off.length} · 허용 범위(5%) 안이라 안 센 것 ${was15all.length - was15off.length}`);
console.log(`  '어긋남 +15' ${was15off.length}칸 = 재현 ${was15off.filter((r) => r.repro).length} + 미재현 ${was15off.filter((r) => !r.repro).length}`);

// 능력치별로 수정 전·후 어긋남 (재현된 칸만)
console.log("\n[재현된 칸만] 능력치별 어긋남 (수정 전 → 수정 후):");
const per = {};
for (const r of repro) {
  per[r.k] = per[r.k] || { n: 0, a: 0, b: 0 };
  per[r.k].n++;
  if (off(r.k, r.pre, r.real)) per[r.k].a++;
  if (off(r.k, r.post, r.real)) per[r.k].b++;
}
for (const [k, v] of Object.entries(per).sort((x, y) => (y[1].a - y[1].b) - (x[1].a - x[1].b)))
  if (v.a !== v.b || v.a) console.log(`  ${(KO[k] || k).padEnd(8)} 대조 ${String(v.n).padStart(4)} · 어긋남 ${String(v.a).padStart(4)} → ${String(v.b).padStart(4)}`);
// 챔피언별로 해소된 칸
const solved = repro.filter((r) => off(r.k, r.pre, r.real) && !off(r.k, r.post, r.real));
const bych = {};
for (const r of solved) { const key = `${r.champ} ${KO[r.k]}`; bych[key] = (bych[key] || 0) + 1; }
console.log("해소된 칸 챔피언·능력치별:");
Object.entries(bych).sort((a, b) => b[1] - a[1]).forEach(([k, n]) => console.log(`  ${k}: ${n}`));
