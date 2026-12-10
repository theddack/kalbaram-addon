// 검증 도구 자체 테스트 (v0.1.96 Step 4-A §4.4).
// 왜: 비교 도구가 '아무 차이 없음' 이라고 말할 때 그 말을 믿어도 되는지 확인한다.
// 장면이 빠졌는데 통과로 집계되면 회귀가 그대로 묻힌다 (Step 3 §2.1 에서 실제로 26장면이 묻혔다).
const test = require("node:test");
const assert = require("node:assert");
const V = require("../tools/verify.js");

const scene = (names) => ({ top: names.map((n, i) => ({ name: n, score: 3 - i * 0.1, tag: 0.5, parts: { combo: 1 } })), raw: names, build: names });
let _pid = 0;
const snap = (keys, env) => ({ dataVersion: "x", version: "16.23.1", env: env || { root: "R", loaded: [], targetIsDefault: true, pid: ++_pid },
  scenes: Object.fromEntries(keys.map((k) => [k, scene(["가", "나", "다"])])) });
const K3 = ["solo:A", "solo:B", "solo:C"];

test("동일 엔진 비교: 통과한다", () => {
  const v = V.validate(snap(K3), { ...snap(K3), env: { root: "R", loaded: [], targetIsDefault: true, pid: 2 } });
  assert.ok(v.ok, v.fail.join(" / "));
});

test("의도적인 계산 변경: 통과하고(구조는 정상) 비교가 차이를 잡는다", () => {
  const now = snap(K3);
  now.scenes["solo:A"] = scene(["나", "가", "다"]);
  now.env = { root: "R", loaded: [], targetIsDefault: true, pid: 2 };
  const v = V.validate(snap(K3), now);
  assert.ok(v.ok, "구조는 정상이어야 한다: " + v.fail.join(" / "));
  const R = require("../tools/rec_baseline.js");
  assert.strictEqual(R.compare(snap(K3), now).top1.length, 1, "1순위 변경을 잡아야 한다");
});

test("장면 1개 누락: 실패한다", () => {
  const v = V.validate(snap(K3), snap(["solo:A", "solo:B"]));
  assert.ok(!v.ok);
  assert.match(v.fail.join(" "), /없어진 장면 1개/);
});

test("장면 26개 누락: 실패한다", () => {
  const many = Array.from({ length: 40 }, (_, i) => `game:g:${i}`);
  const v = V.validate(snap(many), snap(many.slice(26)));
  assert.ok(!v.ok);
  assert.match(v.fail.join(" "), /없어진 장면 26개/);
});

test("개수는 같은데 다른 장면: 실패한다 (개수만 보고 통과시키지 않는다)", () => {
  const v = V.validate(snap(K3), snap(["solo:A", "solo:B", "solo:Z"]));
  assert.ok(!v.ok);
  assert.match(v.fail.join(" "), /장면 수는 3개로 같은데 ID 가 다릅니다/);
});

test("중복 장면: 실패한다 (JSON 이 뒤엣것으로 덮는다)", () => {
  const text = '{"scenes":{"solo:A":{"top":[]},"solo:B":{"top":[]},"solo:A":{"top":[]}}}';
  assert.deepStrictEqual(V.duplicateSceneKeys(text), ["solo:A"]);
  const v = V.validate(snap(K3), snap(K3), { nowText: text });
  assert.ok(!v.ok);
  assert.match(v.fail.join(" "), /중복/);
});

test("필수 필드 누락: 실패한다", () => {
  const bad = snap(K3);
  delete bad.scenes["solo:A"].top;
  assert.ok(!V.validate(snap(K3), bad).ok);
  const noRaw = snap(K3); delete noRaw.scenes["solo:B"].raw;
  assert.match(V.validate(snap(K3), noRaw).fail.join(" "), /raw 가 배열이 아닙니다/);
});

test("잘못된 결과 타입: 실패한다 (NaN · Infinity · undefined · 문자열)", () => {
  for (const bad of [NaN, Infinity, undefined, "3"]) {
    const s = snap(K3); s.scenes["solo:A"].top[0].score = bad;
    assert.ok(!V.validate(snap(K3), s).ok, "점수 " + String(bad) + " 를 잡아야 한다");
  }
  const p = snap(K3); p.scenes["solo:A"].top[0].parts.combo = NaN;
  assert.ok(!V.validate(snap(K3), p).ok, "지표 NaN 을 잡아야 한다");
});

test("빈 결과: 양쪽이 비었다는 이유로 '같다' 고 하지 않는다", () => {
  const empty = { dataVersion: "x", env: { root: "R", loaded: [], targetIsDefault: true },
    scenes: { "solo:A": { top: [], raw: [], build: [] } } };
  const v = V.validate(empty, empty);
  assert.ok(!v.ok);
  assert.match(v.fail.join(" "), /비어 있는 장면/);
});

test("빌드 필드 이름이 틀리면 잡는다 (build/items/pick 혼동 — Step 3 §2.2)", () => {
  const s = snap(K3);
  s.scenes["solo:A"].build = [];                 // 잘못된 필드로 읽어 빈 배열이 된 상황
  assert.match(V.validate(snap(K3), s).fail.join(" "), /build 가 비었습니다/);
  const t = snap(K3);
  t.scenes["solo:A"].build = "가,나";             // 배열이 아님
  assert.match(V.validate(snap(K3), t).fail.join(" "), /build 가 배열이 아닙니다/);
});

test("같은 프로세스에서 나온 두 결과: 실패한다 (엔진이 먼저 읽힌 쪽으로 고정된다)", () => {
  const e = { root: "R", loaded: [], targetIsDefault: true, pid: 777, hash: { stats: "a" } };
  const v = V.validate({ ...snap(K3), env: e }, { ...snap(K3), env: e });
  assert.ok(!v.ok);
  assert.match(v.fail.join(" "), /같은 프로세스/);
});

test("다른 작업 사본의 엔진을 읽으면 실패한다", () => {
  const v = V.validate(snap(K3), { ...snap(K3), env: { root: "R", loaded: ["Q/web/stats.js"], targetIsDefault: true, pid: 2 } });
  assert.ok(!v.ok);
  assert.match(v.fail.join(" "), /다른 작업 사본의 엔진/);
});

test("기준 상대가 기본값으로 안 돌아오면 실패한다 (setTarget 값이 다음 장면으로 샘)", () => {
  const v = V.validate(snap(K3), { ...snap(K3), env: { root: "R", loaded: [], targetIsDefault: false, targetAtEnd: { HP: 5000 }, pid: 2 } });
  assert.ok(!v.ok);
  assert.match(v.fail.join(" "), /기준 상대가 기본값이 아닙니다/);
});

test("새 장면은 실패가 아니라 따로 분류한다 (증강·아이템이 새로 생긴 자리)", () => {
  const v = V.validate(snap(K3), { ...snap([...K3, "solo:NEW"]), env: { root: "R", loaded: [], targetIsDefault: true, pid: 2 } });
  assert.ok(v.ok, v.fail.join(" / "));
  assert.match(v.warn.join(" "), /새 장면 1개/);
});
