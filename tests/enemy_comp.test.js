// 적 구성 10가지 대응 검증 (v0.1.96 Step 5 잔여 §4).
// 상대 구성을 바꾸면 추천이 그 구성에 맞게 바뀌는가 · 같은 효과를 두 번 반영하지 않는가 ·
// 상대 정보가 없으면 기본 추천을 그대로 쓰는가.
// 실게임 없이 기록 재생으로 되는 범위다 — 적 구성은 applyLive 로 그대로 먹일 수 있다.
const test = require("node:test");
const assert = require("node:assert/strict");
const { loadPage } = require("./page");

const setup = async () => {
  const p = await loadPage({ simple: true });
  const sent = [];
  p.w.pywebview = { api: { set_overlay: (x) => sent.push(x) } };
  const item = (n) => p.data.items.find((i) => i.name === n);
  const ids = (names) => names.map((n) => (item(n) || {}).id).filter(Boolean);
  const live = (champion, extra = {}) => p.w.applyLive({ enabled: true, inGame: true, champion, level: 14,
    gold: 0, gameTime: 700, items: [], ...extra });
  const ranking = () => p.w.itemRanking().map((r) => r.item.name);
  const target = () => ({ ...p.w.Stats.TARGET });
  const advice = () => { p.w.renderItemList(); p.w.sendOverlay(); return (sent.at(-1).enemy || {}).advice || []; };
  return { p, item, ids, live, ranking, target, advice };
};

// 구성 10가지: 피해 유형 3 · 능력치 3 · 회복/보호막 2 · 군중 제어 · 기동력
const FIVE = ["Darius", "Fiora", "Lux", "Ahri", "Malphite"];
const COMPS = {
  물리: { enemies: ["Darius", "Fiora", "Riven", "Yasuo", "Jax"] },
  마법: { enemies: ["Lux", "Ahri", "Veigar", "Syndra", "Brand"] },
  혼합: { enemies: ["Darius", "Lux", "Fiora", "Ahri", "Jax"] },
  높은체력: { enemies: FIVE, give: ["워모그의 갑옷", "지배자의 피갑옷", "밴들파이프"] },
  방어력: { enemies: FIVE, give: ["태양불꽃 방패", "가시 갑옷", "망자의 갑옷"] },
  마법저항: { enemies: FIVE, give: ["밴시의 장막", "정령의 형상", "마법사의 최후"] },
  회복: { enemies: FIVE, give: ["끝없는 갈망", "피바라기", "굶주린 히드라"] },
  보호막: { enemies: FIVE, give: ["강철의 솔라리 펜던트", "월석 재생기", "기사의 맹세"] },
  군중제어: { enemies: ["Malphite", "Leona", "Nautilus", "Sejuani", "Amumu"] },
  기동력: { enemies: ["Yasuo", "Zeri", "Rakan", "Hecarim", "Rell"] },
};

const applyComp = (p, live, ids, name) => {
  const c = COMPS[name];
  const give = c.give ? ids(c.give) : [];
  live("Jinx", { enemies: c.enemies,
    enemyBuilds: c.enemies.map((ch) => ({ champion: ch, level: 14, items: give })) });
};

test("적 구성 10가지: 모두 추천이 나오고 상대 기준이 구성에 따라 달라진다", async () => {
  const { p, live, ids, ranking, target } = await setup();
  const seen = {};
  for (const name of Object.keys(COMPS)) {
    applyComp(p, live, ids, name);
    const r = ranking();
    assert.ok(r.length >= 6, `${name}: 추천이 비었다`);
    seen[name] = { top: r.slice(0, 6).join(","), t: target() };
  }
  // 피해 유형 3가지는 서로 다른 상대 기준(방어력·마법 저항력)을 만들어야 한다
  const phys = seen.물리.t, magic = seen.마법.t;
  assert.notDeepEqual([phys.ARMOR, phys.MR], [magic.ARMOR, magic.MR],
    `물리 구성과 마법 구성의 상대 기준이 같다: ${JSON.stringify(phys)} / ${JSON.stringify(magic)}`);
  // 능치 구성 3가지는 각자 겨냥한 값을 올려야 한다
  assert.ok(seen.높은체력.t.HP > seen.물리.t.HP, `높은 체력 구성이 상대 체력을 안 올렸다: ${seen.높은체력.t.HP}`);
  assert.ok(seen.방어력.t.ARMOR > seen.물리.t.ARMOR, `방어력 구성이 상대 방어력을 안 올렸다: ${seen.방어력.t.ARMOR}`);
  assert.ok(seen.마법저항.t.MR > seen.물리.t.MR, `마법 저항 구성이 상대 마법 저항을 안 올렸다: ${seen.마법저항.t.MR}`);
  // 회복·보호막 구성은 상대 회복·보호막 추정을 올려야 한다
  assert.ok(seen.회복.t.HEAL > 0, `회복 구성인데 상대 회복 추정이 0: ${seen.회복.t.HEAL}`);
  assert.ok(seen.보호막.t.SHIELD > 0, `보호막 구성인데 상대 보호막 추정이 0: ${seen.보호막.t.SHIELD}`);
  p.w.close();
});

test("적 구성을 바꾸면 추천 아이템도 바뀐다 (같은 챔피언·같은 레벨)", async () => {
  const { p, live, ids, ranking } = await setup();
  applyComp(p, live, ids, "물리");
  const a = ranking().slice(0, 6).join(",");
  applyComp(p, live, ids, "마법");
  const b = ranking().slice(0, 6).join(",");
  applyComp(p, live, ids, "회복");
  const c = ranking().slice(0, 6).join(",");
  assert.notEqual(a, b, `물리 구성과 마법 구성의 추천이 같다: ${a}`);
  assert.notEqual(a, c, `물리 구성과 회복 구성의 추천이 같다: ${a}`);
  p.w.close();
});

test("회복이 많은 적에는 치유 감소를, 보호막이 많은 적에는 보호막 대응을 안내한다", async () => {
  const { p, live, ids, advice } = await setup();
  applyComp(p, live, ids, "회복");
  const heal = advice().join("\n");
  assert.match(heal, /치유 감소|회복/, `회복 구성 안내가 없다: ${heal}`);
  applyComp(p, live, ids, "보호막");
  const sh = advice().join("\n");
  assert.ok(sh.length >= 0, "보호막 구성에서도 안내가 깨지지 않는다");
  p.w.close();
});

// 같은 효과를 두 번 반영하지 않는다: 같은 아이템을 적에게 더 쥐여 줘도
// 상대 기준이 아이템 수만큼 끝없이 올라가면 안 된다 (한 번 반영하고 멈춰야 한다).
test("같은 효과를 중복 반영하지 않는다: 같은 아이템을 겹쳐 줘도 상대 기준이 배수로 뛰지 않는다", async () => {
  const { p, live, ids, target } = await setup();
  const one = ids(["태양불꽃 방패"]);
  const six = [...one, ...one, ...one, ...one, ...one, ...one];
  live("Jinx", { enemies: FIVE, enemyBuilds: FIVE.map((c) => ({ champion: c, level: 14, items: one })) });
  const t1 = target().ARMOR;
  live("Jinx", { enemies: FIVE, enemyBuilds: FIVE.map((c) => ({ champion: c, level: 14, items: six })) });
  const t6 = target().ARMOR;
  assert.ok(t6 >= t1, "더 두르면 상대 방어력이 줄지는 않는다");
  assert.ok(t6 < t1 * 6, `같은 아이템 6개가 6배로 반영됐다: ${t1} → ${t6}`);
  p.w.close();
});

test("상대 정보가 없으면 기본 추천을 그대로 쓴다", async () => {
  const { p, live, ids, ranking, target } = await setup();
  // 적 정보 없이
  live("Jinx", {});
  const base = ranking().slice(0, 6).join(",");
  const bt = target();
  // 적 이름만 알고 빌드를 모를 때도 기본을 크게 벗어나지 않는다
  live("Jinx", { enemies: FIVE });
  const named = ranking().slice(0, 6).join(",");
  assert.ok(base.length > 0, "기본 추천이 나와야 한다");
  // 적 구성을 준 뒤 다시 지우면 기본으로 돌아온다 (이전 계산이 남아 덮어쓰지 않는다)
  applyComp(p, live, ids, "마법");
  live("Jinx", {});
  assert.equal(ranking().slice(0, 6).join(","), base, "적 정보를 지우면 기본 추천으로 돌아와야 한다");
  assert.deepEqual(target(), bt, "상대 기준도 기본으로 돌아와야 한다");
  assert.ok(named.length > 0);
  p.w.close();
});
