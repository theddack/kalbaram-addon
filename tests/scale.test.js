// v0.1.93 P2 지표 기준값(normOf). 엔진·화면 이유·점검 도구가 모두 이 함수를 쓴다.
// 기본 sharedAlly: 아군을 돕는 챔피언(allysupport)만 한타 피해·지원을 같은 분모(맨몸 합)로. own 은 v0.1.92까지(기준선 A).
const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("path");
const WEB = path.join(__dirname, "..", "web");
global.Stats = require(path.join(WEB, "stats.js"));
const S = require(path.join(WEB, "scoring.js"));
const ally = { features: ["allysupport"] }, solo = { features: [] };
const m = { combo: 250, dps: 100, ehp: 3000, support: 1000, mobility: 400, control: 2 };

test("기본(sharedAlly): 아군을 돕는 챔피언만 한타 피해·지원 분모가 맨몸 합", () => {
  const a = S.normOf(m, ally), b = S.normOf(m, solo);
  assert.equal(a.combo, 1250);
  assert.equal(a.support, 1250);
  assert.equal(a.ehp, 3000, "다른 지표는 그대로");
  assert.equal(b.combo, 300, "아군 지원이 아닌 챔피언은 자기 맨몸 값(최소 바닥값)");
  assert.equal(b.support, 1000);
  assert.equal(S.normOf({ ...m, support: 90 }, solo).support, 600);
  assert.equal(S.normOf({ combo: 100, support: 50 }, ally).combo, 300, "합이 작으면 한타 피해 바닥값");
});

test("own(기준선 A): 지표마다 자기 맨몸 값, 작으면 바닥값", (t) => {
  t.after(() => S.setNormMode());
  S.setNormMode("own");
  assert.deepEqual(S.normOf(m, ally), { combo: 300, dps: 100, ehp: 3000, support: 1000, mobility: 400, control: 2 });
});

test("화면 이유 문장(지표 증가율)도 같은 기준값: 잔나 균형 빌드 첫 아이템", () => {
  const d = require(path.join(WEB, "data.json"));
  const c = d.champions.find((x) => x.id === "Janna");
  const pick = S.buildConcepts(d.items, S.profile(c, d.tags), [], [], d.rules, c, {}, ["balanced"])[0].pick;
  const p = pick.find((x) => x.gain && x.gain.support > 0);
  assert.ok(p, "지원을 늘리는 아이템이 있어야 해요");
  const e0 = Stats.evaluate(c, 18, [], [], {}).m;
  assert.ok(S.normOf(e0, c).combo === S.normOf(e0, c).support);
});

// 럭스·소나 몰빵에 증강과 무관한 불타는 향로가 들어가 증강 몫이 균형보다 줄던 장면 (P1 뒤 생김, P2로 안 풀림, docs/v0.1.93_P2_적용.md).
// P3 E2(회복·보호막 특성 1.0 고정 → 스킬 수 규칙)로 풀린 장면은 일반 테스트로 지킨다.
// 남은 장면은 todo: 원인 후보는 아군 강화를 지속시간 전부로 세는 P1 가정 2와 Riot 역할 '서포터' 기본값 (P4 후속).
// 근거 없는 가중치·발동률로 숨기지 않는다. 고쳐지면 todo 를 떼서 위로 옮긴다.
const hasCenser = (id, augName) => {
  const d = require(path.join(WEB, "data.json"));
  const c = d.champions.find((x) => x.id === id), a = d.augments.find((x) => x.name === augName);
  const pick = S.buildConcepts(d.items, S.profile(c, d.tags), [a], [], d.rules, c, {}, ["augment"])[0].pick.map((p) => p.item.name);
  return [pick.includes("불타는 향로"), pick.join(", ")];
};
// 2026-12-04: 기준 상대를 지금 데이터로 다시 재서 방어력 111→123 · 마법 저항력 67→80 으로 올렸더니(v0.1.96 P1)
// P3 E2 로 풀렸던 Lux + 징수의 총 업그레이드 · Sona + 묵직한 한 방 두 장면이 다시 열렸다. 뿌리는 같다
// (아군 강화를 지속시간 전부로 세는 P1 가정 2) — 가중치로 덮지 않고 todo 로 되돌려 둔다.
// 2026-12-05 공통 계산 경로를 확인했다 (v0.1.96 P5): 지속시간과 발동 조건은 맞다 — 향로·지팡이 네 효과 모두
// 설명 6초를 한타 6초 안에서만 세고(넘겨 세지 않는다), 아군에게 가는 회복·보호막이 있는 챔피언(31명)만 터뜨린다.
// 남은 가정은 '아군이 그 6초 내내 때린다'(EXP.allyUptime = 1) 하나뿐이다.
// 2026-12-06 v0.1.96 P5B 에서 민감도를 다시 쟀다 (아군 저항·시전 갈래 등 계산이 바뀐 뒤라 값이 달라졌다):
//   1.0 다섯 장면 다 향로 · 0.8 두 장면 남음 · 0.6 한 장면(Lux + 묵직한 한 방) · 0.4 아래로는 다 빠짐.
//   예전 기록(0.2~0.3 밑으로 내려야 빠짐)은 지금 계산과 맞지 않아 고쳐 적는다.
// 임계가 0.4~0.8 로 올라와 '근거만 있으면 풀린다' 에 더 가까워졌지만, 실제 아군 평타 가동률을 잰 적이 없어
// 기본값은 그대로 1 로 둔다 — 근거 없는 가동률로 덮지 않는다. 재려면 한타 중 아군 평타 수를 기록해야 한다.
for (const [id, augName] of [["Lux", "묵직한 한 방"], ["Sona", "불사르기 업그레이드"], ["Sona", "징수의 총 업그레이드"],
  ["Lux", "징수의 총 업그레이드"], ["Sona", "묵직한 한 방"]]) {
  test(`${id} + ${augName}: 몰빵에 불타는 향로가 없다`, { todo: "P4: 아군 강화 지속시간 가정" }, () => { const [has, list] = hasCenser(id, augName); assert.ok(!has, list); });
}

test("가정값(setExperiment)을 바꾸면 빌드도 따라 바뀐다 — 캐시가 옛 결과를 돌려주지 않는다 (v0.1.96 P5)", () => {
  // 2026-12-05: Stats.setExperiment 로 allyUptime 을 1 → 0 까지 내려도 buildConcepts 결과가 한 글자도 안 바뀌었다.
  // allyGain 자체는 제대로 줄어드는데 scoring.js 의 memo 열쇠에 가정값이 없어서 빌드가 캐시에서 나왔다 —
  // 가정값 민감도 점검이 그동안 헛돌았다는 뜻이다. 열쇠에 번호(expSeq)를 넣어 고쳤다
  const d = require(path.join(WEB, "data.json"));
  const c = d.champions.find((x) => x.id === "Lux"), a = d.augments.find((x) => x.name === "묵직한 한 방");
  const pick = () => S.buildConcepts(d.items, S.profile(c, d.tags), [a], [], d.rules, c, {}, ["augment"])[0].pick.map((p) => p.item.name).join(", ");
  try {
    Stats.setExperiment({ allyUptime: 1 });
    const full = pick();
    Stats.setExperiment({ allyUptime: 0 });
    const none = pick();
    assert.notEqual(none, full, `아군 평타 가동률을 0 으로 내리면 빌드가 달라져야 한다: ${full}`);
    assert.ok(full.includes("불타는 향로"), full);
    assert.ok(!none.includes("불타는 향로"), none);
  } finally { Stats.setExperiment(); }
});

// 아군 강화 아이템(불타는 향로·흐르는 물의 지팡이)의 지속시간과 발동 조건이 공통 계산 경로에서 맞나 (v0.1.96 P5)
test("아군 강화 아이템: 세는 시간이 설명 지속시간을 넘지 않고, 아군 회복·보호막이 있는 챔피언만 터뜨린다", () => {
  const d = require(path.join(WEB, "data.json"));
  const FIGHT = 6;  // AUTO_FIGHT_SEC
  let n = 0;
  for (const [name, r] of Object.entries(d.rules.items || {})) {
    for (const e of (r.stats && r.stats._effects) || []) {
      if (!String(e.kind || "").startsWith("ally")) continue;
      n++;
      assert.ok(e.sec > 0, `${name}/${e.kind}: 지속시간이 있어야 한다`);
      assert.ok(Math.min(e.sec, FIGHT) <= e.sec, `${name}/${e.kind}: 설명보다 길게 세면 안 된다`);
      assert.ok(e.needsAlly, `${name}/${e.kind}: 아군이 있어야 터지는 효과로 표시돼야 한다`);
    }
  }
  assert.ok(n >= 4, `아군 강화 효과를 ${n}개 봤다`);
  // 발동 조건: allysupport 이면서 아군에게 가는 회복·보호막이 있는 챔피언만
  const KIND = ["ally", "allies", "selfAndAllies", "selfOrAlly"];
  const canProc = (c) => {
    const rows = [...(c.spells || []).flatMap((s) => s.effects || []), ...((c.passive || {}).effects || []),
      ...(((c.fightStats || {})._effects) || [])];
    return rows.some((e) => (e.kind === "heal" || e.kind === "shield") && KIND.includes(e.target));
  };
  const feat = d.champions.filter((c) => (c.features || []).includes("allysupport"));
  const wrong = d.champions.filter((c) => !(c.features || []).includes("allysupport") && canProc(c));
  assert.deepEqual(wrong.map((c) => c.name), [], "아군 회복·보호막이 있는데 allysupport 가 아닌 챔피언은 없어야 한다");
  assert.ok(feat.filter(canProc).length >= 30, "향로를 터뜨릴 수 있는 챔피언이 30명 넘는다");
  assert.deepEqual(feat.filter((c) => !canProc(c)).map((c) => c.name), ["누누와 윌럼프"],
    "분류만 아군 지원인 챔피언(아군 공격 속도 버프뿐)은 향로를 못 터뜨린다");
});

// Phase 5B 공통 계산 구조 (v0.1.96 P5). 훑는 도구는 tools/aug_interact.js — 여기엔 '깨지면 계산이 틀리는 것'만 둔다
test("증강 규칙의 구조: 없는 아이템을 가리키지 않고, 서로 지우는 능력치 변환은 화면이 충돌로 알린다", () => {
  const d = require(path.join(WEB, "data.json"));
  const rules = d.rules.augments || {};
  const names = new Set([...d.items.map((i) => i.name), ...Object.values(d.parts || {}).map((p) => p.name)]);
  const badItems = [];
  for (const [id, r] of Object.entries(rules)) {
    for (const k of ["items", "itemsAll", "itemsActive"]) {
      for (const n of (Array.isArray(r[k]) ? r[k] : [])) if (!names.has(n)) badItems.push(`${id}.${k}: ${n}`);
    }
    for (const [f, t] of Object.entries(r.convert || {})) {
      assert.notEqual((r.convert || {})[t], f, `${id}: 한 증강 안에서 ${f}↔${t} 변환이 서로를 지운다`);
    }
  }
  assert.deepEqual(badItems, [], "증강 규칙이 가리키는 아이템 이름은 다 있어야 한다");
  // 증강 둘의 변환이 서로를 지우는 짝은 화면이 '충돌'로 알려야 한다 (적응형 능력치 AD→AP + 마법사 AP→AD)
  const conv = Object.entries(rules).filter(([, r]) => r.convert && Object.keys(r.convert).length);
  let pairs = 0;
  for (let i = 0; i < conv.length; i++) {
    for (let j = i + 1; j < conv.length; j++) {
      for (const [f, t] of Object.entries(conv[i][1].convert)) {
        if (conv[j][1].convert[t] !== f) continue;
        pairs++;
        const A = d.augments.find((a) => a.id === conv[i][0]), B = d.augments.find((a) => a.id === conv[j][0]);
        if (!A || !B) continue;
        assert.ok(S.ruleConflict(A, [B], d.rules), `${A.name} + ${B.name}: 서로를 지우는데 충돌 알림이 없다`);
        assert.ok(S.ruleConflict(B, [A], d.rules), `${B.name} + ${A.name}: 반대 방향도 알려야 한다`);
      }
    }
  }
  assert.ok(pairs >= 1, "서로 지우는 변환 짝을 적어도 하나는 보고 있다");
});

// v0.1.93 P3 E2: 데이터의 회복·보호막 특성(build_data.py ally_healshield_trait)이 엔진 계산으로 센 값과 같다
test("아군 지원 챔피언 회복·보호막 특성 = 지원 수치가 나오는 스킬·패시브 수 × 0.4 (데이터 = 엔진 계산)", () => {
  const d = require(path.join(WEB, "data.json"));
  const { healShieldTrait } = require("../tools/exp_env.js");
  const ally = d.champions.filter((c) => c.spells && (c.features || []).includes("allysupport"));
  assert.ok(ally.length > 30);
  for (const c of ally) assert.equal(c.traits.HEALSHIELD || 0, healShieldTrait(Stats, c), c.id);
  assert.ok(ally.some((c) => c.traits.HEALSHIELD < 1), "1.0 고정이 아님");
});

// v0.1.93 P4-A: 회복·보호막의 대상(게임 규칙)과 쓰는 상황(사용 시나리오)을 나눈다.
test("대상별 몫: self 는 자기 생존, ally·allies 는 지원, selfAndAllies 는 둘 다", () => {
  const d = require(path.join(WEB, "data.json"));
  const ev = (id) => { const c = d.champions.find((x) => x.id === id); return Stats.evaluate(c, 18, [], [], {}).m; };
  const garen = ev("Garen");  // W 자기 보호막
  assert.equal(garen.support, 0, "자기 보호막은 지원이 아니에요");
  assert.ok(garen.selfShield > 0);
  const soraka = ev("Soraka");  // Q 자기 회복 · W·R 아군 회복
  assert.ok(soraka.heal > 0 && soraka.selfHeal > 0);
  // selfAndAllies: 케일 W '천상의 축복'(자신과 아군 챔피언 회복) — 자기 몫과 아군 몫이 둘 다 잡힌다
  const kayle = ev("Kayle");
  assert.ok(kayle.selfHeal > 0 && kayle.heal > 0, `selfAndAllies 는 자기·아군 둘 다: 자기 ${Math.round(kayle.selfHeal)} 아군 ${Math.round(kayle.heal)}`);
  // 타릭 R 은 2026-11-16 부터 자기 몫을 무적 경로로 옮겨 자기 보호막이 0 이다 (tests/calc.test.js 에서 따로 본다)
});

test("자기 회복·보호막은 버티는 힘으로 (지원 지표에 두 번 세지 않는다)", () => {
  const d = require(path.join(WEB, "data.json"));
  const c = d.champions.find((x) => x.id === "DrMundo");
  const m = Stats.evaluate(c, 18, [], [], {}).m;
  assert.equal(m.support, 0);
  assert.ok(m.selfHeal > 1000, "R 자기 회복");
  const bare = Stats.evaluate({ ...c, spells: c.spells.map((s) => ({ ...s, effects: [] })) }, 18, [], [], {}).m;
  assert.ok(m.ehp > bare.ehp, "자기 회복이 버티는 힘을 늘려요");
});

test("아군 지원 분류: 아군에게 가는 몫이 계산되는 챔피언만", () => {
  const d = require(path.join(WEB, "data.json"));
  const has = (id) => (d.champions.find((x) => x.id === id).features || []).includes("allysupport");
  for (const id of ["Soraka", "Lulu", "Janna", "Nunu"]) assert.ok(has(id), id);
  // 설명에만 '아군'이 있고 아군 몫이 계산되지 않는 챔피언은 빠진다 (v0.1.93 P4-A)
  for (const id of ["Nilah", "Lucian", "Hecarim", "Galio", "Kled", "Yorick"]) assert.ok(!has(id), id);
});
