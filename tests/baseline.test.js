// 추천 기준선 (tools/rec_baseline.js): 같은 입력이면 같은 결과, 저장된 기준선과 대표 장면이 같은지.
// 계산을 일부러 고쳐서 바뀐 거면 node tools/rec_baseline.js 로 바뀐 점을 보고 --update 로 기준선을 새로 저장한다.
const test = require("node:test");
const assert = require("node:assert");
const fs = require("fs");
const path = require("path");
const R = require("../tools/rec_baseline.js");
const S = require("../web/scoring.js");

const d = R.load();
S.attachSimilar(d.champions, null, d.items);
// 패치마다 기준선 파일이 따로 있다 (v0.1.95 Phase 5A). 지금 데이터에 맞는 것을 고른다
const picked = R.pickBase(d);
const base = picked ? picked.base : JSON.parse(fs.readFileSync(R.FILE, "utf8"));
const champ = (id) => d.champions.find((c) => c.id === id);
const PICK = ["Varus", "Jinx", "Caitlyn", "Jhin", "Vayne", "Kayle", "Lux", "Malphite"];
// 매일 데이터 갱신(refresh.yml)은 새 데이터로 테스트한다: 게임 데이터가 바뀌면 비교는 건너뛴다 (기준선은 사람이 보고 새로 저장)
// (게임 패치(Data Dragon version)가 바뀐 것도 본다: 2026-10-21 커뮤니티 드래곤 표기는 16.20 인데 증강은 16.21 로 바뀌어 있었다)
// 같은 패치라도 위키 값이 바뀌면(2026-10-21 위키 복구) 추천이 달라진다 → 데이터를 만든 시각(builtAt)이 다르면 건너뜀.
// 매일 갱신(refresh.yml)은 늘 새 데이터라 건너뛰고, 코드 PR 은 저장소의 data.json 과 기준선이 같아 비교한다
// 건너뛸 때는 '무엇과 무엇이 달라서'인지 그대로 보여 준다 (2026-11-26: 16.22 기준선으로 16.23 을 보는 동안
// 회귀 테스트가 꺼져 있는 줄 아무도 몰랐다). 매일 데이터 갱신(refresh.yml)은 늘 새 데이터라 여전히 건너뛴다
const stale = !picked && R.whyNoBase(d);
test("기준선: 지금 패치에 맞는 기준선 파일이 있다 (없으면 비교 테스트가 건너뛰어진다)", { todo: stale || false }, () => {
  assert.ok(picked, "기준선 파일 없음");
});

test("기준선: 같은 입력을 두 번 계산해도 순위·점수가 같다", () => {
  for (const id of PICK) assert.deepStrictEqual(R.ranking(d, champ(id), [], []), R.ranking(d, champ(id), [], []), id);
});

test("기준선: 대표 챔피언(증강 없음) 순위가 저장된 기준선과 같다", { skip: stale }, () => {
  for (const id of PICK) {
    const now = R.ranking(d, champ(id), [], []);
    const b = base.scenes[`solo:${id}`];
    assert.deepStrictEqual(now.top.map((x) => x.name), b.top.map((x) => x.name), id);
    assert.deepStrictEqual(now.raw, b.raw, id);
  }
});

test("기준선: 증강 장면도 저장된 기준선과 같다", { skip: stale }, () => {
  const keys = Object.keys(base.scenes).filter((k) => /^aug:(Varus|Jinx|Kayle):/.test(k));
  assert.ok(keys.length >= 3);
  for (const k of keys) {
    const [, id, aug] = k.split(":");
    const now = R.ranking(d, champ(id), [d.augments.find((a) => a.id === aug)], []);
    assert.deepStrictEqual(now.top.map((x) => x.name), base.scenes[k].top.map((x) => x.name), k);
  }
});

test("기준선 비교: 바뀐 1순위를 찾아낸다", () => {
  const a = { dataVersion: "x", scenes: { "solo:A": { top: [{ name: "가", score: 1 }, { name: "나", score: 0.9 }], raw: ["가", "나"], build: ["가"] } } };
  const b = { dataVersion: "x", scenes: { "solo:A": { top: [{ name: "나", score: 1.1 }, { name: "가", score: 1 }], raw: ["나", "가"], build: ["나"] } } };
  const sum = R.compare(a, b);
  assert.strictEqual(sum.top1.length, 1);
  assert.strictEqual(sum.build.length, 1);
  assert.strictEqual(R.compare(a, a).top1.length, 0);
});

test("기준선 비교: 1순위가 바뀐 원인을 항목별로 (근거 순서 / 점수 차이를 가장 크게 바꾼 지표)", () => {
  const top = (list) => ({ top: list, raw: list.map((x) => x.name) });
  const A = { name: "A", score: 3, tag: 0.5, parts: { dps: 0.3, ehp: 0.1 } };
  const B = { name: "B", score: 2.8, tag: 0.5, parts: { dps: 0.2, ehp: 0.1 } };
  const base = { dataVersion: "x", scenes: { s: top([A, B]) } };
  // B 의 초당 피해 이득이 커져 1순위가 됨: 두 아이템 차이 (0.45 − 0.3) − (0.2 − 0.3) = +0.25
  const now = { dataVersion: "x", scenes: { s: top([{ ...B, score: 3.2, parts: { dps: 0.45, ehp: 0.1 } }, A]) } };
  assert.match(R.compare(base, now).top1[0], /A → B \[초당 피해 \+0\.250\]/);
  // 근거 순서로 올라옴
  const tie = { dataVersion: "x", scenes: { s: top([{ ...B, tie: "증강 연계" }, A]) } };
  assert.match(R.compare(base, tie).top1[0], /\[근거 순서: 증강 연계\]/);
});

// v0.1.95 기준선 고정 (v0.1.96 재정립, 2026-12-08).
// 왜: 계산을 고친 뒤 `node tools/rec_baseline.js --update` 를 돌리면 rec_baseline_16.23.1.json 이 새 결과로 덮여,
// 무엇이 얼마나 달라졌는지가 사라집니다 (DEV3 때 실제로 그렇게 됐고, 비교하려면 따로 떠 둔 파일이 있어야 했습니다).
// 이 파일은 안정 버전 v0.1.95 의 결과를 그대로 얼려 둔 것이라 **--update 가 건드리지 않습니다**. 고쳐야 할 이유가 생기면
// 그 까닭을 커밋에 적고 바꾸세요. 기획서 §13.4 '기존 기준선을 새로운 결과로 덮어써서 회귀를 숨기지 않습니다'.
test("기준선: v0.1.95 고정 기준선이 그대로 있다 (--update 가 덮지 못하는 비교 기준)", () => {
  const f = path.join(__dirname, "data", "rec_baseline_16.23.1_v0.1.95고정.json");
  assert.ok(fs.existsSync(f), "v0.1.95 고정 기준선 파일이 없습니다");
  const b = JSON.parse(fs.readFileSync(f, "utf8"));
  assert.strictEqual(b.version, "16.23.1");
  assert.strictEqual(b.builtAt, "2026-11-26 11:48");
  assert.strictEqual(b.engine.assumptions, "d5e4d18478", "가정값(기준 상대·ASSUMPTIONS)이 v0.1.95 와 다릅니다");
  assert.strictEqual(Object.keys(b.scenes).length, 263);
});
