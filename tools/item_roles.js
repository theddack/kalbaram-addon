// 아이템 역할 분류 점검 (v0.1.96 Step 3 P2-2): 능력치·태그·계산 규칙에서 주 역할과 부가 역할을 뽑아
// 계산 엔진이 실제로 그 역할로 점수를 주는지 맞춰 본다. 읽기 전용 — 데이터도 계산도 고치지 않는다.
//   node tools/item_roles.js            요약
//   node tools/item_roles.js --all      118종 전부
//   node tools/item_roles.js 구원       한 아이템 자세히
const path = require("path");
global.Stats = global.Stats || require(path.join(process.cwd(), "web", "stats.js"));
const S = require(path.join(process.cwd(), "web", "scoring.js"));
const R = require(path.join(process.cwd(), "tools", "rec_baseline.js"));
const d = R.load();
const RI = d.rules.items || {};

// 역할별로 어떤 능력치·태그·규칙 열쇠가 그 역할을 뜻하는지
const ROLE = {
  "물리 공격": { stats: ["AD", "CRIT", "LETHAL", "ARPEN"], tags: ["AD", "CRIT", "LETHAL"] },
  "마법 공격": { stats: ["AP", "MPEN", "MPENP"], tags: ["AP", "MPEN"] },
  "지속 공격": { stats: ["AS"], tags: ["AS", "ONHIT"], rule: ["onhit", "rampAS", "onhitRepeat", "attacks"] },
  "탱킹": { stats: ["HP", "ARMOR", "MR", "BONUS_HP"], tags: ["HP", "ARMOR", "MR"] },
  "유지력": { stats: ["LS", "OMNI", "HSP", "HP5P"], tags: ["VAMP"], rule: ["selfHeal", "heal", "shield"] },
  "아군 지원": { stats: ["allyActiveHeal", "allyHeal", "allyShield", "allyAS", "allyHaste", "allyAP"], tags: ["HEALSHIELD"], rule: ["allyActiveHeal", "allyHeal", "allyShield", "allyAS", "allyHaste", "allyAP"] },
  "유틸리티": { stats: ["MS", "MSP", "HASTE", "CC"], tags: ["MS", "HASTE", "CC", "MANA"] },
};
const W = { stat: 1, tag: 0.6, rule: 1.5 };

function rolesOf(it) {
  const r = RI[it.name] || {};
  const rs = r.statsResolved || r.stats || {};
  const ruleKeys = Object.keys(rs).concat((rs._effects || []).map((e) => e.kind || ""));
  const sc = {};
  for (const [name, def] of Object.entries(ROLE)) {
    let v = 0;
    for (const k of def.stats || []) if (it.stats && it.stats[k]) v += W.stat;
    for (const k of def.tags || []) if (it.tags && it.tags[k] >= 0.3) v += W.tag * it.tags[k];
    for (const k of def.rule || []) if (ruleKeys.some((x) => x === k)) v += W.rule;
    for (const k of def.stats || []) if (rs[k] !== undefined) v += W.rule;
    if (v > 0) sc[name] = Math.round(v * 100) / 100;
  }
  const sorted = Object.entries(sc).sort((a, b) => b[1] - a[1]);
  if (!sorted.length) return { main: "(없음)", sub: [], sc };
  const top = sorted[0][1];
  const main = sorted.filter(([, v]) => v >= top * 0.85).map(([k]) => k);
  const sub = sorted.filter(([, v]) => v < top * 0.85 && v >= top * 0.4).map(([k]) => k);
  return { main: main.join(" + "), sub, sc,복합: main.length > 1 };
}

const arg = process.argv[2];
const list = d.items.filter((i) => i.kind !== "component");
if (arg && arg !== "--all") {
  const it = list.find((i) => i.name === arg);
  if (!it) { console.log("그런 아이템이 없습니다: " + arg); process.exit(1); }
  const r = rolesOf(it);
  console.log(`${it.name} (${it.kind} · ${it.gold}G)`);
  console.log("  능력치: " + JSON.stringify(it.stats));
  console.log("  태그  : " + JSON.stringify(it.tags));
  console.log("  계산 규칙: " + (RI[it.name] ? JSON.stringify((RI[it.name].statsResolved || RI[it.name].stats || {}), null, 0).slice(0, 300) : "없음"));
  console.log("  역할 점수: " + JSON.stringify(r.sc));
  console.log("  → 주 역할: " + r.main + (r.sub.length ? " · 부가: " + r.sub.join(", ") : ""));
  process.exit(0);
}
const tally = {}, 복합 = [], 지원 = [];
for (const it of list) {
  const r = rolesOf(it);
  tally[r.main] = (tally[r.main] || 0) + 1;
  if (r.복합) 복합.push(it.name + " [" + r.main + "]");
  if (r.main.includes("아군 지원") || r.sub.includes("아군 지원")) 지원.push([it.name, r.main, r.sub.join(",")]);
  if (arg === "--all") console.log(`${it.name.padEnd(20)} 주 ${r.main.padEnd(24)} 부가 ${r.sub.join(", ")}`);
}
if (arg === "--all") process.exit(0);
console.log("아이템 " + list.length + "종 주 역할 분포");
Object.entries(tally).sort((a, b) => b[1] - a[1]).forEach(([k, v]) => console.log(`  ${String(v).padStart(3)}  ${k}`));
console.log("\n주 역할이 둘 이상인 복합형: " + 복합.length + "종");
console.log("  " + 복합.slice(0, 12).join(" · "));
console.log("\n아군 지원이 주 역할이거나 부가 역할인 것: " + 지원.length + "종");
지원.forEach(([n, m, s]) => console.log(`  ${n.padEnd(20)} 주 ${m.padEnd(24)} 부가 ${s}`));
