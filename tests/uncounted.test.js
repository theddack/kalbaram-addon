// 계산에 넣지 않은 효과 목록(rules.uncounted)이 썩지 않게 지킨다.
// 여기 적힌 것은 '게임에 없는 기능'이 아니라 '수치를 몰라서 안 세는 기능'이다.
// 패치로 수치가 생기거나 id 가 바뀌면 이 테스트가 먼저 알려 준다.
const test = require("node:test");
const assert = require("node:assert");
const path = require("path");
const WEB = path.join(__dirname, "..", "web");
const d = require(path.join(WEB, "data.json"));
global.Stats = require(path.join(WEB, "stats.js"));
const S = require(path.join(WEB, "scoring.js"));
const St = global.Stats;
const list = (d.rules || {}).uncounted || [];

test("계산에 넣지 않은 효과: 목록이 비어 있지 않고 칸이 다 차 있다", () => {
  assert.ok(list.length > 0, "rules.uncounted 가 비었다");
  for (const u of list) {
    for (const k of ["kind", "who", "id", "src", "what", "why"]) {
      assert.ok(u[k] && String(u[k]).trim(), `${u.id || "?"}: ${k} 가 비었다`);
    }
    assert.ok(["allyGuard", "allyMS", "selfGrowth", "quest"].includes(u.kind), `${u.id}: 모르는 종류 ${u.kind}`);
    assert.ok(["champion", "item", "augment"].includes(u.who), `${u.id}: 모르는 대상 ${u.who}`);
  }
});

test("계산에 넣지 않은 효과: 적어 둔 대상이 아직 데이터에 있다 (패치로 사라지면 알려 준다)", () => {
  const find = { champion: (id) => d.champions.find((x) => x.id === id),
    item: (id) => d.items.find((x) => x.id === id),
    augment: (id) => d.augments.find((x) => x.id === id) };
  for (const u of list) assert.ok(find[u.who](u.id), `${u.who} ${u.id} (${u.src}) 를 데이터에서 못 찾았다`);
});

// 아군 보호·아군 이동 속도로 적어 둔 챔피언은 그 기술로 아군 지원 지표가 늘지 않아야 한다.
// 늘어난다면 어딘가에서 세고 있다는 뜻이라 목록에서 빼야 한다 (두 번 세지 않게).
test("계산에 넣지 않은 효과: 아군 지원 지표에 정말로 안 들어간다", () => {
  for (const u of list) {
    if (u.who !== "champion" || !["allyGuard", "allyMS"].includes(u.kind)) continue;
    const c = d.champions.find((x) => x.id === u.id);
    const m = St.evaluate(c, 18, [], [], { aram: true }).m;
    assert.equal(Math.round(m.allyGuard || 0), 0, `${c.name} ${u.src}: 보호가 계산에 들어갔다 — 목록에서 빼세요`);
  }
});

// 수치가 생기면(패치·규칙 추가) 알려 준다: 무한의 대검 업그레이드는 지금 효과 수치가 없다
test("계산에 넣지 않은 효과: 수치가 생기면 알려 준다 (무한의 대검 업그레이드)", () => {
  const u = list.find((x) => x.id === "ARAM_Upgrade_IE");
  if (!u) return;
  const a = d.augments.find((x) => x.id === u.id);
  const it = d.items.find((x) => x.name === "무한의 대검");
  const c = d.champions.find((x) => x.id === "Jinx");
  const items = [it];
  const b = St.evaluate(c, 18, items, S.augStatsOf([], d.rules, c, items), { aram: true }).m;
  const x = St.evaluate(c, 18, items, S.augStatsOf([a], d.rules, c, items), { aram: true }).m;
  for (const k of ["combo", "dps", "ehp", "support"]) {
    assert.ok(Math.abs((b[k] || 0) - (x[k] || 0)) < 1e-6,
      `${a.name} 이 ${k} 를 움직인다 — 수치가 생겼으면 목록에서 빼고 basis 를 적으세요`);
  }
});
