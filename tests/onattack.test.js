// '기본 공격 시'(on-attack) 투사체 — 태풍 증강·루난의 허리케인.
// 셋을 갈라 본다: 주 대상 피해(평타 그 자체) · 추가 대상 피해(투사체) · 적중 시 효과 전파(안 셈).
// 그리고 적중 효과 반복(구인수)·서로 겹침(태풍+루난)이 투사체를 불리지 않는지 지킨다.
const test = require("node:test");
const assert = require("node:assert");
const path = require("path");
const WEB = path.join(__dirname, "..", "web");
const d = require(path.join(WEB, "data.json"));
global.Stats = require(path.join(WEB, "stats.js"));
const S = require(path.join(WEB, "scoring.js"));
const St = global.Stats;
const champ = (id) => d.champions.find((c) => c.id === id);
const item = (n) => d.items.find((i) => i.name === n);
const aug = (id) => d.augments.find((a) => a.id === id);
const ev = (c, items, chosen) => St.evaluate(c, 18, items, S.augStatsOf(chosen, d.rules, c, items), { aram: true }).m;

test("on-attack 투사체: 태풍과 루난이 같은 발동 방식이다", () => {
  const ty = aug("ARAM_Typhoon").effects.find((e) => e.trigger && e.trigger.type === "onattack");
  const ru = item("루난의 허리케인").effects.find((e) => e.trigger && e.trigger.type === "onattack");
  assert.ok(ty, "태풍에 on-attack 효과가 없다");
  assert.ok(ru, "루난에 on-attack 효과가 없다");
  assert.equal(ty.kind, ru.kind, "피해 종류가 다르다");
  assert.ok(ty.ratios && ty.ratios.AD, "태풍은 공격력 비례");
});

// 구인수의 격노검은 적중 시 효과를 한 번 더 건다(onhitRepeat). on-attack 투사체는 그 반복을 받지 않는다.
// 받으면 투사체가 두 배가 되어 두 번 세는 셈이다 (stats.js 1168행의 규칙).
test("on-attack 투사체: 적중 효과 반복(구인수)이 투사체를 두 배로 만들지 않는다", () => {
  const c = champ("Jinx"), ty = aug("ARAM_Typhoon");
  const guin = item("구인수의 격노검"), bf = item("무한의 대검");
  const withoutT = ev(c, [bf], []), withT = ev(c, [bf], [ty]);
  const gWithoutT = ev(c, [bf, guin], []), gWithT = ev(c, [bf, guin], [ty]);
  const plain = withT.dps - withoutT.dps;        // 구인수 없이 태풍이 더한 몫
  const withGuin = gWithT.dps - gWithoutT.dps;   // 구인수를 들고 태풍이 더한 몫
  assert.ok(plain > 0, `태풍이 초당 피해를 못 올렸다: ${plain}`);
  // 공격 속도가 올라 투사체 수는 늘지만, 한 번의 공격이 두 발이 되지는 않는다 → 2배 미만
  assert.ok(withGuin < plain * 2,
    `구인수가 태풍 투사체를 두 배 이상으로 만들었다: ${plain.toFixed(1)} → ${withGuin.toFixed(1)}`);
});

// 태풍과 루난을 같이 들어도 서로를 발동시키지 않는다 (투사체가 투사체를 쏘지 않는다).
// 재귀가 생기면 '둘 다'가 '따로 합'보다 크게 튄다.
test("on-attack 투사체: 태풍 + 루난이 서로를 발동시키지 않는다", () => {
  const c = champ("Jinx"), ty = aug("ARAM_Typhoon");
  const bf = item("무한의 대검"), ru = item("루난의 허리케인");
  const b0 = ev(c, [bf], []).dps;
  const onlyT = ev(c, [bf], [ty]).dps - b0;
  const onlyR = ev(c, [bf, ru], []).dps - b0;
  const both = ev(c, [bf, ru], [ty]).dps - b0;
  assert.ok(onlyT > 0 && onlyR > 0, "각각은 초당 피해를 올린다");
  // 루난이 공격 속도를 주므로 '둘 다'가 단순 합보다 조금 큰 것은 정상. 재귀면 훨씬 크게 튄다.
  assert.ok(both < (onlyT + onlyR) * 1.5,
    `서로를 발동시키는 것처럼 튀었다: 따로 합 ${(onlyT + onlyR).toFixed(1)} vs 같이 ${both.toFixed(1)}`);
});

// 꽁! 은 '강화된 기본 공격' 이 있는 챔피언만 발동한다 (챔피언 특징 empower).
test("꽁!: 평타 강화 스킬이 있는 챔피언만 조건을 만족한다", () => {
  const rule = (d.rules.augments || {}).Bonk || {};
  assert.equal(rule.requires, "empower", "꽁! 규칙에 발동 조건이 없다");
  const yes = champ("Garen"), no = champ("Lux");
  assert.ok((yes.features || []).includes("empower"), "가렌 Q 결정타는 평타 강화다");
  assert.ok(!(no.features || []).includes("empower"), "럭스는 평타 강화가 없다");
  const tier = (c) => S.augmentTiers(d.augments, d.items, S.profile(c, d.tags), [], [], d.rules, c, {}).Bonk;
  const a = tier(yes), b = tier(no);
  assert.ok(a.rank < b.rank, `평타 강화 챔피언이 더 높아야 한다: 가렌 ${a.rank}위 vs 럭스 ${b.rank}위`);
  assert.ok((b.reasons || []).includes("조건 없음"), "조건을 못 맞춘 쪽에 까닭이 붙는다");
});

// empower 특징이 설명 글과 맞는가 (패치로 스킬이 바뀌면 알려 준다)
test("평타 강화 특징: 설명에 '다음 기본 공격'이 있는 챔피언만 받는다", () => {
  const strip = (t) => String(t || "").replace(/<[^>]+>/g, " ").replace(/\s+/g, " ");
  const PAT = /다음 기본 공격|다음 공격|기본 공격이 강화|기본 공격을 강화|강화된 기본 공격|다음 평타/;
  let n = 0;
  for (const c of d.champions) {
    if (!c.spells) continue;
    const txt = [strip((c.passive || {}).tooltip || (c.passive || {}).desc), ...c.spells.map((s) => strip(s.tooltip || s.desc))].join(" ");
    const should = PAT.test(txt);
    assert.equal((c.features || []).includes("empower"), should, `${c.name}: 설명과 특징이 어긋난다`);
    if (should) n++;
  }
  assert.ok(n > 40 && n < 80, `평타 강화 챔피언 수가 이상하다: ${n}`);
});
