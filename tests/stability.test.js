// OCR·추천 반영 안정성 (v0.1.96 Step 5 잔여 §5) — 기록 재생으로 검증할 수 있는 범위.
//  · 인식이 불확실하면 증강을 멋대로 확정하지 않는다 (가짜 확정)
//  · 게임이 바뀌면 앞 게임의 고른 증강·아이템이 남지 않는다 (게임 간 상태 초기화)
//  · 늦게 끝난 옛 계산이 새 계산 결과를 덮어쓰지 않는다 (이전 계산 결과 덮어쓰기)
const test = require("node:test");
const assert = require("node:assert/strict");
const { loadPage } = require("./page");

test("가짜 확정: 고른 증강을 모르면 추정으로도 채우지 않는다", async () => {
  const p = await loadPage({ simple: true });
  p.w.applyLive({ enabled: true, inGame: true, champion: "Vayne", level: 5, items: [] });
  // 선택지는 봤지만 무엇을 눌렀는지 모를 때 (picked 없음)
  p.w.applyAug({ pickSeq: 1, offers: ["치명적 리듬", "취약", "부메랑 투척"], picked: null, pickedFrom: null, hudPicked: [] });
  const txt = p.text("#chosen") || "";
  for (const n of ["치명적 리듬", "취약", "부메랑 투척"]) {
    assert.ok(!txt.includes(n), `무엇을 눌렀는지 모르는데 '${n}' 를 고른 것으로 적었다: ${txt}`);
  }
  assert.deepEqual(p.errors, []);
  p.w.close();
});

test("가짜 확정: 클릭으로 짐작한 것은 '확인됨' 으로 적지 않는다", async () => {
  const p = await loadPage({ simple: true });
  p.w.applyLive({ enabled: true, inGame: true, champion: "Vayne", level: 5, items: [] });
  p.w.applyAug({ pickSeq: 1, picked: "치명적 리듬", pickedFrom: ["치명적 리듬", "취약", "부메랑 투척"], hudPicked: [] });
  const txt = p.text("#chosen") || "";
  assert.match(txt, /클릭으로 앎/, `짐작한 것을 확정으로 적었다: ${txt}`);
  assert.ok(!/✔ 확인됨/.test(txt), "증강 칸에서 못 봤는데 확인됨으로 적었다");
  p.w.close();
});

test("게임 간 상태 초기화: 앞 게임의 고른 증강이 다음 게임에 남지 않는다", async () => {
  const p = await loadPage({ simple: true });
  p.w.applyLive({ enabled: true, inGame: true, champion: "Vayne", level: 9, items: ["3006"] });
  p.w.applyAug({ pickSeq: 1, picked: "치명적 리듬", pickedFrom: ["치명적 리듬", "취약", "부메랑 투척"], hudPicked: [] });
  assert.match(p.text("#chosen") || "", /치명적 리듬/, "먼저 골라 둔다");
  // 게임이 끝났다 → 다음 게임은 다른 챔피언
  p.w.applyLive({ enabled: true, inGame: false, champion: null, items: [] });
  p.w.applyLive({ enabled: true, inGame: true, champion: "Jinx", level: 1, items: [] });
  const txt = p.text("#chosen") || "";
  assert.ok(!txt.includes("치명적 리듬"), `앞 게임의 증강이 남았다: ${txt}`);
  assert.deepEqual(p.errors, []);
  p.w.close();
});

test("이전 계산 결과 덮어쓰기: 계산 번호(calcSeq)가 뒤로 가지 않는다", async () => {
  const p = await loadPage({ simple: true });
  const sent = [];
  p.w.pywebview = { api: { set_overlay: (x) => sent.push(x) } };
  const steps = [["3006"], ["3006", "6672"], ["3006", "6672", "3031"], ["3006", "6672", "3031", "3072"]];
  for (const items of steps) p.w.applyLive({ enabled: true, inGame: true, champion: "Vayne", level: 9, items });
  const seqs = sent.map((s) => s.calcSeq).filter((x) => typeof x === "number");
  assert.ok(seqs.length >= 2, "계산 번호가 실려야 한다");
  for (let i = 1; i < seqs.length; i++) {
    assert.ok(seqs[i] >= seqs[i - 1], `계산 번호가 뒤로 갔다: ${seqs[i - 1]} → ${seqs[i]}`);
  }
  // 마지막으로 보낸 내용이 마지막 아이템 상태와 맞아야 한다 (옛 결과가 덮어쓰지 않았다)
  assert.ok(sent.at(-1).calcSeq === Math.max(...seqs), "마지막에 보낸 것이 가장 새 계산이어야 한다");
  p.w.close();
});

test("계산 출처(calcSrc)를 같이 보낸다: 느린 계산이 어느 경로였는지 가릴 수 있다", async () => {
  const p = await loadPage({ simple: true });
  const sent = [];
  p.w.pywebview = { api: { set_overlay: (x) => sent.push(x) } };
  p.w.applyLive({ enabled: true, inGame: true, champion: "Vayne", level: 5, items: ["3006"] });
  p.w.applyLive({ enabled: true, inGame: true, champion: "Vayne", level: 5, items: ["3006", "6672"] });
  const withSrc = sent.filter((s) => s.calcSrc);
  assert.ok(withSrc.length > 0, "계산을 한 상자에는 출처가 실려야 한다");
  assert.match(String(withSrc.at(-1).calcSrc), /live|pick|warm/, `모르는 출처: ${withSrc.at(-1).calcSrc}`);
  p.w.close();
});
