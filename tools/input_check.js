// 검증 도구 자체 점검 (v0.1.96 Step 2 §12.3): 입력을 바꿨을 때 계산이 실제로 달라지는지 본다.
// 달라져야 하는데 안 달라지면 '입력이 계산에 안 닿는다'는 뜻이다. 계산은 건드리지 않는다.
//   node tools/input_check.js [챔피언]
const path = require("path");
global.Stats = global.Stats || require(path.join(__dirname, "..", "web", "stats.js"));
const S = require(path.join(__dirname, "..", "web", "scoring.js"));
const R = require("./rec_baseline.js");
const d = R.load();
const name = process.argv[2] || "Jinx";
const c = d.champions.find((x) => x.id === name);
const w = S.profile(c, d.tags);
const legend = (rows) => rows.filter((r) => r.item.kind === "legendary");
const run = (opts, chosen, fixed, level) => {
  S.clearMemo();
  const rows = legend(S.rankItems(d.items, w, chosen || [], fixed || [], d.rules, c, opts, (chosen || []).length ? "augment" : "balanced"));
  return { top: rows.slice(0, 3).map((r) => r.item.name), score: rows[0].score, rows };
};
const base = { aram: true, enemyMagic: 0.1 };
const T0 = { ARMOR: 111, MR: 67, HP: 3190 };
const out = [];
const cmp = (label, fn, expect) => {
  global.Stats.setTarget(null);
  const a = run(base);
  const b = fn();
  global.Stats.setTarget(null); S.clearMemo();
  const moved = JSON.stringify(a.top) !== JSON.stringify(b.top) || Math.abs(a.score - b.score) > 1e-9;
  out.push({ label, moved, expect, a: a.top.join(" > "), b: b.top.join(" > "), da: a.score.toFixed(4), db: b.score.toFixed(4) });
};
cmp("상대 체력 3190 → 5000", () => { global.Stats.setTarget({ ...T0, HP: 5000 }); return run(base); }, true);
cmp("상대 방어력 111 → 250", () => { global.Stats.setTarget({ ...T0, ARMOR: 250 }); return run(base); }, true);
cmp("상대 마법 저항 67 → 250", () => { global.Stats.setTarget({ ...T0, MR: 250 }); return run(base); }, true);
cmp("받는 마법 비율 0.1 → 0.9", () => run({ aram: true, enemyMagic: 0.9 }), true);
cmp("아이템 하나 쥐어 줌", () => run(base, [], [d.items.find((i) => i.name === "무한의 대검")].filter(Boolean)), true);
const someAug = d.augments.find((a) => a.name === "치명적 리듬") || d.augments[0];
cmp(`증강 추가 (${someAug.name})`, () => run(base, [someAug]), true);
cmp("칼바람 끄기 (aram false)", () => run({ aram: false, enemyMagic: 0.1 }), true);
// 점수는 비율(이득÷맨몸)이라 모드 보정이 분자·분모에 같이 걸려 거의 지워진다 — 지표 자체는 아래로 따로 본다
console.log("\n같은 입력에서 지표 자체는 이렇게 움직입니다 (점수는 비율이라 덜 움직입니다):");
const mOn = global.Stats.evaluate(c, 18, [], [], { aram: true }).m, mOff = global.Stats.evaluate(c, 18, [], [], { aram: false }).m;
console.log(`  칼바람 켬/끔 — 한타 ${mOn.combo.toFixed(0)} / ${mOff.combo.toFixed(0)} · 버팀 ${mOn.ehp.toFixed(0)} / ${mOff.ehp.toFixed(0)}`);
const pad = (s, n) => { s = String(s); let v = 0; for (const ch of s) v += ch.charCodeAt(0) > 0x1100 ? 2 : 1; return s + " ".repeat(Math.max(1, n - v)); };
console.log(`검증 도구 입력 반응 점검 — ${name}\n`);
console.log(pad("바꾼 입력", 26) + pad("달라짐?", 10) + "1위 점수 (앞 → 뒤)");
for (const r of out) {
  const ok = r.moved === r.expect ? "" : "   ← 확인 필요";
  console.log(pad(r.label, 26) + pad(r.moved ? "달라짐" : "그대로", 10) + `${r.da} → ${r.db}${ok}`);
  if (r.a !== r.b) console.log(pad("", 26) + `  ${r.a}\n` + pad("", 26) + `  → ${r.b}`);
}
