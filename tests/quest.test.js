// 퀘스트 증강: 진행 전 · 진행 중 · 완료 후를 구분하고, 확인되는 보상은 계산에 넣는다.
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
const AP = (c, items, chosen) => St.computeStats(c, 18, items, S.augStatsOf(chosen, d.rules, c, items)).total.AP;

test("우글렛의 마녀 모자: 진행 전 · 진행 중 · 완료 후가 다르다", () => {
  const c = champ("Lux"), a = aug("ARAM_Quest_WoogletsWitchcap");
  const rab = item("라바돈의 죽음모자"), zho = item("존야의 모래시계");
  const before = AP(c, [], [a]), mid = AP(c, [rab], [a]), done = AP(c, [rab, zho], [a]);
  assert.ok(before < mid && mid < done, `세 단계가 늘어나야 한다: ${before} < ${mid} < ${done}`);
  // 진행 중(재료 하나)에는 보상이 붙지 않는다 — 증강 없이 같은 아이템일 때와 같다
  assert.equal(Math.round(mid), Math.round(AP(c, [rab], [])), "재료가 다 모이기 전에는 보상이 없다");
});

// 위키 Wooglet's Witchcap: "+300 ability power" 와 "by itself grants 450 ability power
// due to the increase from Magical Opus" (= 300 × 1.5). 재료가 보상으로 바뀌므로 총 주문력이 450 이 된다.
test("우글렛의 마녀 모자: 완료 후 주문력이 위키의 450 과 맞는다", () => {
  const c = champ("Lux"), a = aug("ARAM_Quest_WoogletsWitchcap");
  const done = AP(c, [item("라바돈의 죽음모자"), item("존야의 모래시계")], [a]);
  assert.equal(Math.round(done), 450, `위키 기준 450 이어야 한다: ${Math.round(done)}`);
  // 재료만 들었을 때(306)보다 커야 한다 — 전에는 완료해도 점수가 똑같았다
  const mats = AP(c, [item("라바돈의 죽음모자"), item("존야의 모래시계")], []);
  assert.ok(done > mats, `보상이 계산에 들어가야 한다: 재료만 ${Math.round(mats)} vs 완료 ${Math.round(done)}`);
});

// 시간 정지는 재료(존야)에도 보상에도 있다 → 바뀌어도 버티는 힘이 줄지 않는다
test("우글렛의 마녀 모자: 시간 정지가 사라지지 않는다", () => {
  const c = champ("Lux"), a = aug("ARAM_Quest_WoogletsWitchcap");
  const items = [item("라바돈의 죽음모자"), item("존야의 모래시계")];
  const delta = (d.rules.augments.ARAM_Quest_WoogletsWitchcap || {}).questRewardDelta || {};
  assert.ok(!("invulnSec" in delta), `시간 정지가 줄어들면 안 된다: ${JSON.stringify(delta)}`);
  const m = St.evaluate(c, 18, items, S.augStatsOf([a], d.rules, c, items), { aram: true }).m;
  assert.ok(m.ehp > St.evaluate(c, 18, items, [], { aram: true }).m.ehp, "버티는 힘이 줄지 않는다");
});

// 재료에 고유 효과가 있는 퀘스트는 보상을 넣지 않는다 (사라지는 효과를 뺄 수 없어서 과하게 센다)
test("궁극의 히드라: 재료에 고유 효과가 있어 보상을 넣지 않는다", () => {
  const rule = d.rules.augments.Quest_UltraHydra || {};
  assert.ok(!rule.questRewardDelta, "재료 효과를 뺄 수 없는 퀘스트는 보상을 넣지 않는다");
  const u = (d.rules.uncounted || []).find((x) => x.id === "Quest_UltraHydra");
  assert.ok(u && u.why, "계산에 넣지 않은 까닭이 적혀 있어야 한다");
  for (const n of ["굶주린 히드라", "불경한 히드라", "거대한 히드라"]) {
    const it = item(n);
    assert.ok(((it.passiveStats || {})._effects || []).length || (it.effects || []).length, `${n} 에 고유 효과가 있다`);
  }
});
