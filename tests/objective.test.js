// 추천 목적 함수 고정 회귀 (v0.1.96 Step 5 잔여)
//  · 수정 후보 22: 증강을 안 고르면 균형 빌드와 증강 몰빵 빌드가 같아야 한다 (살릴 증강이 없으므로)
//  · 수정 후보 27: 화면 연계 표시 기준과 내부 등급 계산 기준이 갈라져 있다
//  · 수정 후보 1: 가중치가 실린 지표는 어떤 아이템으로든 올릴 수 있다 (늘 0 인 지표에 가중치를 버리지 않는다)
//  · tieOrder: 같은 시너지를 두 번 앞세우지 않는다
const test = require("node:test");
const assert = require("node:assert");
const path = require("path");
const WEB = path.join(__dirname, "..", "web");
const d = require(path.join(WEB, "data.json"));
global.Stats = require(path.join(WEB, "stats.js"));
const S = require(path.join(WEB, "scoring.js"));
const St = global.Stats;
S.attachSimilar(d.champions, null, d.items);
const champ = (id) => d.champions.find((c) => c.id === id);
const POOL = d.items.filter((i) => i.kind === "legendary" || i.kind === "boots");
const SAMPLE = ["Garen", "Jinx", "Lux", "Soraka", "Darius", "Vayne", "Nasus", "Taric", "Kayle", "Renata"];

// 증강을 안 고르면 '증강을 살리는' 빌드라는 개념 자체가 없다. 두 빌드가 다르면 몰빵 쪽이
// 증강과 무관한 무언가를 기준으로 삼고 있다는 뜻이다 (2026-12-10 고정 회귀로 추가).
test("증강 미선택: 균형 빌드와 증강 몰빵 빌드가 같다", () => {
  const bad = [];
  for (const id of SAMPLE) {
    const c = champ(id);
    const w = S.profile(c, d.tags);
    // '변칙(twist)'은 일부러 다른 빌드를 보여 주는 칸이라 비교하지 않는다 — 균형과 증강 몰빵만 본다
    const cs = S.buildConcepts(POOL, w, [], [], d.rules, c, {});
    const by = Object.fromEntries(cs.map((x) => [x.key, x.pick.map((p) => p.item.name).join(",")]));
    if (by.balanced !== by.augment) bad.push(`${c.name}: 몰빵 ${by.augment} ≠ 균형 ${by.balanced}`);
  }
  assert.deepEqual(bad, [], "증강이 없으면 모든 빌드 개념이 같아야 한다");
});

test("연계 표시: 화면 기준과 내부 등급 기준이 따로 있다", () => {
  assert.ok(typeof S.SYNERGY_MARK === "number", "내부 등급 기준");
  assert.ok(typeof S.SYNERGY_SHOW_TOP === "number" && typeof S.SYNERGY_SHOW_MIN === "number", "화면 표시 기준");
  assert.ok(typeof S.synergyShow === "function", "화면 표시는 한 군데서 정한다");
  const c = champ("Corki") || champ("Jinx");
  const a = d.augments.find((x) => x.id === "ARAM_Typhoon");
  const w = S.profile(c, d.tags);
  const syn = S.itemSynergy(d.items, w, [a], [], d.rules, c, {});
  const rows = S.rankItems(d.items, w, [a], [], d.rules, c, {}, "augment");
  const marks = S.synergyShow(syn, rows, {});
  assert.ok(marks.size <= S.SYNERGY_SHOW_TOP, `연계 표시는 ${S.SYNERGY_SHOW_TOP}개까지: ${marks.size}`);
  // 문턱만으로는 거의 아무것도 못 거른다는 것이 이 분리의 근거다 — 그 사실을 고정해 둔다
  const over = Object.values(syn).filter((x) => x.delta > S.SYNERGY_SHOW_MIN).length;
  assert.ok(over > marks.size, `문턱을 넘는 아이템(${over})이 표시 수(${marks.size})보다 많다 — 자르기가 표시를 정한다`);
});

// 가중치가 실린 지표는 어떤 아이템으로든 올릴 수 있어야 한다.
// 올릴 수 없는 지표에 가중치가 실리면 그 몫은 어느 후보에서도 0 이라 버려진다 (수정 후보 1·26).
test("정규화: 가중치가 실린 지표는 아이템으로 올릴 수 있다", () => {
  const KEYS = ["combo", "dps", "ehp", "support", "mobility", "control"];
  const legend = d.items.filter((i) => i.kind === "legendary");
  const bad = [];
  for (const id of SAMPLE) {
    const c = champ(id);
    const mw = S.conceptMetricWeights(S.profile(c, d.tags), [], d.rules, c, "augment", {});
    const bare = St.evaluate(c, 18, [], [], { aram: true }).m;
    for (const k of KEYS) {
      if ((mw[k] || 0) < 0.01 || (bare[k] || 0) > 1e-6) continue;
      const canRaise = legend.some((i) => (St.evaluate(c, 18, [i], [], { aram: true }).m[k] || 0) > 1e-6);
      if (!canRaise) bad.push(`${c.name} ${k} (가중치 ${mw[k].toFixed(3)})`);
    }
  }
  assert.deepEqual(bad, [], "올릴 수 없는 지표에 가중치를 버리고 있다");
});

// tieOrder 는 점수가 비슷한 줄만 앞세운다. 같은 까닭(시너지)으로 두 번 앞세우면
// 한 아이템이 '연계' 로도 '증강에 필요' 로도 올라가 중복으로 유리해진다.
test("tieOrder: 같은 줄을 두 가지 까닭으로 겹쳐 앞세우지 않는다", () => {
  const c = champ("Jinx");
  const a = d.augments.find((x) => x.id === "ARAM_Typhoon");
  const w = S.profile(c, d.tags);
  const rows = S.rankItems(d.items, w, [a], [], d.rules, c, {}, "augment");
  const ctx = S.augContext([a], d.rules, c);
  const syn = S.itemSynergy(d.items, w, [a], [], d.rules, c, {});
  const marks = S.synergyShow(syn, rows, ctx.wanted);
  for (const r of rows) { r.synergy = marks.has(r.item.id); r.wanted = !!ctx.wanted[r.item.name]; }
  // 지정한 아이템은 연계 표시에서 빠져 있어야 한다 (둘 다면 두 번 세는 셈)
  const both = rows.filter((r) => r.wanted && r.synergy).map((r) => r.item.name);
  assert.deepEqual(both, [], `지정과 연계가 겹친 아이템: ${both.join(", ")}`);
  const official = S.officialWeights(c, 1) || {};
  const prio = (r) => (r.wanted ? 0 : r.synergy ? 1 : official[r.item.id] ? 2 : 3);
  const before = rows.map((r) => r.item.name);
  const after = S.tieOrder(rows, prio).map((r) => r.item.name);
  // 앞세우기는 점수 띠 안에서만 — 1등이 통째로 바뀌는 일은 없어야 한다 (띠 밖은 점수 순 그대로)
  assert.equal(after.length, before.length, "줄 수는 그대로");
  assert.deepEqual([...after].sort(), [...before].sort(), "같은 아이템 집합");
});
