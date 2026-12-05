// Phase 5B: 전체 증강의 상호작용이 공통 계산 구조에서 제대로 다뤄지는지 훑는 도구 (v0.1.96 P5).
// 특정 챔피언 사례가 아니라 증강 전체(206종 규칙)를 일곱 갈래로 훑는다:
//   1 연쇄 발동 · 2 재사용 대기시간 감소·초기화 · 3 공격 속도와 적중 효과 연계 · 4 능력치 변환·중복 적용
//   5 회복·보호막·최대 체력 기반 · 6 증강-아이템 상호작용 · 7 순환 계산·발동 횟수 제한
// 추천 계산을 바꾸지 않는다. '설명에는 있는데 계산에도 근거 기록에도 없는 것'을 찾아 세기만 한다.
//   node tools/aug_interact.js          요약
//   node tools/aug_interact.js --all    빠진 것 전부
const path = require("path");
const WEB = path.join(__dirname, "..", "web");
global.Stats = require(path.join(WEB, "stats.js"));
const S = require(path.join(WEB, "scoring.js"));
const d = require(path.join(WEB, "data.json"));
const ALL = process.argv.includes("--all");

const rules = d.rules.augments || {};
const items = new Set([...d.items.map((i) => i.name), ...Object.values(d.parts || {}).map((p) => p.name)]);
const ruleOf = (a) => rules[a.id] || {};
const txt = (a) => String(a.desc || "").replace(/<[^>]+>/g, " ");
// 근거가 적혀 있나 (계산에 안 넣었더라도 '왜 안 넣었는지'가 남아 있으면 빠뜨린 것이 아니다)
const noted = (r) => !!(r.note || r._why || r.model || (r.basis && (r.basis.calc || (r.basis.assume || []).length))
  || (r.basisView || []).length || r.zero);

const eff = (a) => a.effects || [];
const trig = (a, t) => eff(a).some((e) => ((e.trigger || {}).type || "") === t);
const ratio = (a, re) => eff(a).some((e) => re.test(Object.keys(e.ratios || {}).join(",")));
const st = (r, k) => (r.statsResolved || {})[k] != null || (r.stats || {})[k] != null;
// 엔진이 실제로 읽는 자리 (stats.js 의 효과 처리). 처음엔 이걸 몰라서 멀쩡한 것까지 '빠졌다'고 셌다 (v0.1.96 P5)
//   stats.js:1152  trigger.type === "time"  → augDps += 피해 / max(trigger.sec, e.cooldown)  ← 'N초마다'가 곧 쿨다운이다
//   stats.js:1106  e.cooldown 으로 콤보 한 번 안 발동 횟수 제한 · 1111 초당 발동 횟수 제한
//   stats.js:1073  e.ticks · e.count · e.countCrit · 1104 e.stacking · 1098 e.needsAuto
//   stats.js:1154~1159  trigger attacks · onhit · onattack → 공격 속도(t.AS)로 빈도 계산
const cd = (a) => eff(a).some((e) => e.cooldown || ((e.trigger || {}).type === "time" && (e.trigger || {}).sec));
const capped = (a) => eff(a).some((e) => e.ticks || e.stacking || e.every || e.count || e.countCrit);

const AREAS = [
  { n: "1 연쇄 발동 (다른 효과를 터뜨림)", re: /발동|다시 시전|추가로 시전|연계|이어서/,
    ok: (a, r) => eff(a).length > 0 || !!r.effects || !!r.effectTrigger || noted(r) },
  { n: "2 재사용 대기시간 감소·초기화", re: /재사용 대기시간|쿨다운|초기화|스킬 가속/,
    ok: (a, r) => !!r.effectCooldown || st(r, "HASTE") || cd(a) || noted(r) },
  { n: "3 공격 속도·적중 효과 연계", re: /공격 속도|적중 시|기본 공격/,
    ok: (a, r) => st(r, "AS") || ["onhit", "onattack", "attacks"].some((t) => trig(a, t)) || eff(a).some((e) => e.needsAuto)
      || (r.uptime || []).includes("AS") || noted(r) },
  { n: "4 능력치 변환·중복 적용", re: /전환|변환|대신|로 바뀝니다|비례하여 (주문력|공격력)/,
    ok: (a, r) => !!(r.convert || r.lift || r.grow) || noted(r) },
  { n: "5 회복·보호막·최대 체력 기반", re: /회복|보호막|최대 체력/,
    ok: (a, r) => eff(a).some((e) => ["heal", "shield"].includes(e.kind)) || ratio(a, /HP/) || st(r, "HPmult") || noted(r) },
  { n: "6 증강-아이템 상호작용", re: /아이템|장비|업그레이드/,
    ok: (a, r) => !!(r.items || r.itemsAll || r.itemsActive) || noted(r) },
  { n: "7 순환 계산·발동 횟수 제한", re: /초마다|처치할 때마다|중첩|최대 \d|한 번/,
    ok: (a, r) => !!(r.effectCount || r.effectCooldown || r.perTakedown || r.uptime || r.effectUptime)
      || capped(a) || cd(a) || noted(r) },
];

console.log(`증강 ${d.augments.length}종 · 규칙 ${Object.keys(rules).length}개\n`);
let gaps = 0;
const flagged = new Map();  // 이름 -> 걸린 갈래 번호
for (const area of AREAS) {
  const hit = d.augments.filter((a) => area.re.test(txt(a)));
  const miss = hit.filter((a) => !area.ok(a, ruleOf(a)));
  gaps += miss.length;
  for (const a of miss) flagged.set(a.name, [...(flagged.get(a.name) || []), area.n[0]]);
  console.log(`${area.n}: 설명에 해당 ${hit.length}종 · 계산이나 근거에 없음 ${miss.length}종`);
  for (const a of (ALL ? miss : miss.slice(0, 5))) console.log(`    - ${a.name}`);
  if (!ALL && miss.length > 5) console.log(`    … 외 ${miss.length - 5}종 (--all 로 전부)`);
}

// --- 구조가 깨지면 계산이 틀리는 것들 (여기 걸리면 버그다) ---
console.log("\n== 구조 점검 ==");
const bad = [], stale = [], okList = [];
for (const [id, r] of Object.entries(rules)) {
  for (const k of ["items", "itemsAll", "itemsActive"]) {
    for (const n of (Array.isArray(r[k]) ? r[k] : [])) if (!items.has(n)) bad.push(`${id}.${k}: 없는 아이템 '${n}'`);
  }
  // 능력치 변환: 같은 증강 안에서 A→B 와 B→A 가 같이 있으면 서로를 지운다
  for (const [f, t] of Object.entries(r.convert || {})) if ((r.convert || {})[t] === f) bad.push(`${id}.convert: ${f}↔${t} 가 서로를 지움`);
  // 발동 횟수 제한이 있는데 그 효과가 없으면 제한이 아무 데도 안 걸린다
  if (!d.augments.some((a) => a.id === id)) { stale.push(id); continue; }
  if (r.effectCount && !(r.stats && r.stats._effects) && !(d.augments.find((a) => a.id === id) || {}).effects?.length) {
    bad.push(`${id}.effectCount: 걸 효과가 없음`);
  }
}
// 증강 둘을 같이 골랐을 때 변환이 서로를 지우는 짝
const conv = Object.entries(rules).filter(([, r]) => r.convert && Object.keys(r.convert).length);
for (let i = 0; i < conv.length; i++) {
  for (let j = i + 1; j < conv.length; j++) {
    for (const [f, t] of Object.entries(conv[i][1].convert)) {
      if (conv[j][1].convert[t] === f) {
        // 서로를 지우는 짝은 있을 수 있다. 문제는 '엔진이 그걸 아느냐' — 화면 경고(ruleConflict)가 걸리는지 본다
        const A = d.augments.find((a) => a.id === conv[i][0]), B = d.augments.find((a) => a.id === conv[j][0]);
        const why = A && B && S.ruleConflict(A, [B], d.rules);
        (why ? okList : bad).push(`${conv[i][0]} + ${conv[j][0]}: 변환 ${f}↔${t} 가 서로를 지움`
          + (why ? ` → 화면이 충돌로 알림 ("${why}")` : " → 알림 없음"));
      }
    }
  }
}
console.log(bad.length ? bad.map((b) => "  ⚠️ " + b).join("\n") : "  이상 없음");
for (const o of okList) console.log("  ✓ " + o);
console.log(`  지금 증강 목록에 없는 묵은 규칙 ${stale.length}개: ${stale.join(", ") || "없음"} (계산에 안 쓰여 해롭지는 않다)`);
// --- 걸린 증강 추리기 (v0.1.96 P5) ---
// 화면이 이미 '수치 계산 없음'이라고 밝히는 증강은 사용자가 속지 않는다. 손봐야 할 것은
// '수치는 보여 주면서 그 갈래만 빠진' 조용한 구멍이다. 둘을 섞어 세면 할 일의 크기를 잘못 본다.
const told = [], silent = [];
for (const [nm, areas] of flagged) {
  const a = d.augments.find((x) => x.name === nm);
  (S.hasNumbers(a, d.rules) ? silent : told).push(nm + " [" + areas.join("") + "]");
}
console.log("\n== 걸린 증강 " + flagged.size + "종 추리기 ==");
console.log("  화면이 이미 '수치 계산 없음'이라고 밝히는 것: " + told.length + "종 — 사용자가 속지 않는다");
console.log("  수치는 보여 주면서 그 갈래만 빠진 것(조용한 구멍): " + silent.length + "종 ← Phase 5B 의 진짜 목록");
for (const nm of (ALL ? silent : silent.slice(0, 8))) console.log("    - " + nm);
if (!ALL && silent.length > 8) console.log("    … 외 " + (silent.length - 8) + "종 (--all 로 전부)");
if (ALL) { console.log("  (화면이 밝히고 있는 것)"); for (const nm of told) console.log("    - " + nm); }

console.log(`\n설명에 있는데 계산·근거 어디에도 없는 자리: ${gaps}건 · 구조 이상: ${bad.length}건`);
