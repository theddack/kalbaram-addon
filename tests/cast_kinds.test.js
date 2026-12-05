// v0.1.96 Phase 5B 공통 계산 경로: '스킬 사용 시' 를 스킬 갈래별로 센다 (castCC·castHeal·castKnock·castDmg·castUlt).
// 예전에는 어떤 조건이든 '네 스킬 전부'로 세어, 이동 불가 스킬이 하나뿐인 챔피언에게도 네 배로 쳤다.
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("fs");
const path = require("path");
const WEB = path.join(__dirname, "..", "web");
const St = (global.Stats = require(path.join(WEB, "stats.js")));
const S = require(path.join(WEB, "scoring.js"));
const d = JSON.parse(fs.readFileSync(path.join(WEB, "data.json"), "utf-8"));
S.attachSimilar(d.champions, null, d.items);
const champ = (n) => d.champions.find((c) => c.name === n);
const aug = (n) => d.augments.find((a) => a.name === n);
const kinds = (c) => St.evaluate(c, 18, [], [], { aram: true }).m.castKinds;

test("갈래별 시전 빈도는 전체보다 크지 않고, 칸 수도 전체 이하", () => {
  for (const name of ["럭스", "레오나", "애쉬", "가렌", "소나"]) {
    const k = kinds(champ(name));
    for (const g of ["castCC", "castHeal", "castKnock", "castDmg", "castUlt"]) {
      assert.ok(k[g].rate <= k.cast.rate + 1e-9, `${name} ${g} 빈도가 전체보다 큼`);
      assert.ok(k[g].n <= k.cast.n, `${name} ${g} 칸 수가 전체보다 큼`);
    }
    assert.equal(k.castUlt.n <= 1, true, `${name} 궁극기 칸은 하나 이하`);
  }
});

test("이동 불가 스킬이 적은 챔피언은 CC 갈래가 더 좁다", () => {
  assert.ok(kinds(champ("레오나")).castCC.n > kinds(champ("애쉬")).castCC.n, "레오나가 애쉬보다 이동 불가 스킬이 많다");
});

test("굶주린 속박: 네 스킬 전부가 아니라 이동 불가 스킬을 쓸 때만 센다", () => {
  const a = aug("굶주린 속박");
  for (const e of a.effects) assert.equal(e.trigger.type, "castCC", "피해도 회복도 같은 조건이다");
  const c = champ("레오나");
  const base = St.evaluate(c, 18, [], [], { aram: true }).m;
  const with_ = St.evaluate(c, 18, [], S.augStatsOf([a], d.rules, c), { aram: true }).m;
  assert.ok(with_.combo > base.combo, "그래도 값은 나온다");
  // 그 증강이 더한 몫이 '전체 스킬로 셀 때'보다 작아야 한다 (CC 칸 3 < 전체 칸 4)
  const k = kinds(c);
  assert.ok(k.castCC.rate < k.cast.rate, "레오나도 CC 갈래가 전체보다 좁다");
});

test("음속 폭발: 아군 회복·보호막 스킬이 없는 챔피언에게는 0 (예전엔 2초마다 터졌다)", () => {
  const a = aug("음속 폭발");
  assert.equal(a.effects[0].trigger.type, "castHeal");
  assert.equal(a.effects[0].cooldown, 2, "원본의 재사용 대기시간 2초");
  const c = champ("알리스타");
  assert.equal(kinds(c).castHeal.n, 0, "알리스타는 아군 회복·보호막 스킬이 없다");
  const base = St.evaluate(c, 18, [], [], { aram: true }).m;
  const with_ = St.evaluate(c, 18, [], S.augStatsOf([a], d.rules, c), { aram: true }).m;
  assert.equal(with_.combo.toFixed(3), base.combo.toFixed(3), "조건이 없으면 0 이다");
});

test("자비의 일격: 원본 수치(최대 체력 2.5% + 회복·보호막 1%당 0.2%)가 계산에 들어갔다", () => {
  const a = aug("자비의 일격");
  assert.equal(a.effects.length, 1);
  assert.equal(a.effects[0].trigger.type, "castHeal");
  assert.equal(a.effects[0].needsAuto, true, "회복·보호막 뒤 다음 기본 공격");
  const c = champ("소나");
  const base = St.evaluate(c, 18, [], [], { aram: true }).m;
  const with_ = St.evaluate(c, 18, [], S.augStatsOf([a], d.rules, c), { aram: true }).m;
  assert.ok(with_.combo > base.combo, "예전엔 수치 계산이 아예 없었다");
});
