// 검증 도구 자체 점검 (v0.1.96 Step 4-A · 수정 후보 13).
//
// 왜 있나: 비교 도구가 장면이 26개 빠진 채로도 경고만 찍고 비교를 그대로 진행했습니다 (Step 3 §2.1).
// 그러면 빠진 장면의 회귀가 집계에서 사라져, '바뀐 것 없음' 으로 보입니다.
// 또 빌드 결과를 build/items 필드로 읽어 양쪽 다 빈 배열이 되는 바람에 '전원 동일' 이라는 틀린 값이 나왔습니다 (§2.2).
// 이 파일은 그런 일이 조용히 지나가지 못하게 막습니다. 계산 엔진은 건드리지 않습니다.
const fs = require("fs");
const path = require("path");
const crypto = require("crypto");

// ─── 1. 장면 ID 검사 (기획서 §4.1) ────────────────────────────────────────────
// 없어진 장면·중복 장면은 검증 실패. 새 장면은 따로 분류(증강·아이템이 새로 생기면 정상적으로 늘 수 있다).
function checkScenes(base, now) {
  const fail = [], warn = [];
  const bk = Object.keys((base && base.scenes) || {});
  const nk = Object.keys((now && now.scenes) || {});
  const bs = new Set(bk), ns = new Set(nk);
  const removed = bk.filter((k) => !ns.has(k));
  const added = nk.filter((k) => !bs.has(k));
  if (removed.length) fail.push(`없어진 장면 ${removed.length}개 — 기준선에 있는 장면이 지금 결과에 없습니다: ${removed.slice(0, 5).join(", ")}${removed.length > 5 ? " …" : ""}`);
  if (added.length) warn.push(`새 장면 ${added.length}개 (증강·아이템이 새로 생긴 자리일 수 있습니다): ${added.slice(0, 5).join(", ")}${added.length > 5 ? " …" : ""}`);
  // 개수가 같아도 ID 가 다르면 실패 (개수만 보고 넘어가지 않는다)
  if (bk.length === nk.length && removed.length) fail.push(`장면 수는 ${bk.length}개로 같은데 ID 가 다릅니다 — 개수만 보고 통과시키면 안 됩니다`);
  return { fail, warn, removed, added, baseCount: bk.length, nowCount: nk.length };
}

// ─── 2. 중복 장면 검사 ────────────────────────────────────────────────────────
// JSON.parse 는 같은 키가 두 번 있으면 뒤엣것으로 조용히 덮습니다. 원문을 훑어야 보입니다.
function duplicateSceneKeys(text) {
  const keys = [];
  let i = 0, depth = 0, scenesDepth = -1, expectKey = false, cur = null;
  while (i < text.length) {
    const ch = text[i];
    if (ch === '"') {
      let j = i + 1, s = "";
      while (j < text.length) {
        if (text[j] === "\\") { s += text[j + 1]; j += 2; continue; }
        if (text[j] === '"') break;
        s += text[j]; j++;
      }
      // 이 문자열이 키인지(뒤에 콜론이 오는지) 본다
      let k = j + 1;
      while (k < text.length && /\s/.test(text[k])) k++;
      const isKey = text[k] === ":";
      if (isKey) {
        if (scenesDepth < 0 && s === "scenes") scenesDepth = depth + 1;
        else if (scenesDepth >= 0 && depth === scenesDepth) keys.push(s);
      }
      i = j + 1;
      continue;
    }
    if (ch === "{" || ch === "[") depth++;
    else if (ch === "}" || ch === "]") { depth--; if (scenesDepth >= 0 && depth < scenesDepth) scenesDepth = -1; }
    i++;
  }
  const seen = new Set(), dup = new Set();
  for (const k of keys) { if (seen.has(k)) dup.add(k); seen.add(k); }
  return [...dup];
}

function checkDuplicates(text, label) {
  const fail = [];
  if (typeof text !== "string") return { fail };
  const dup = duplicateSceneKeys(text);
  if (dup.length) fail.push(`${label}: 같은 장면이 ${dup.length}개 중복 — ${dup.slice(0, 5).join(", ")} (JSON 은 뒤엣것으로 덮으므로 앞의 결과가 사라집니다)`);
  return { fail, dup };
}

// ─── 3. 결과 구조 검사 (기획서 §4.2) ─────────────────────────────────────────
// 필수 필드·타입·빈 배열·NaN·Infinity·undefined. '양쪽 다 비어 있어서 같다' 를 막는 것이 목적.
const NUMOK = (v) => typeof v === "number" && Number.isFinite(v);
function checkShape(snap, label) {
  const fail = [], warn = [];
  if (!snap || typeof snap !== "object") return { fail: [`${label}: 결과가 객체가 아닙니다`], warn };
  if (!snap.scenes || typeof snap.scenes !== "object") return { fail: [`${label}: scenes 가 없습니다`], warn };
  let empty = 0, checked = 0;
  for (const [k, s] of Object.entries(snap.scenes)) {
    if (!s || typeof s !== "object") { fail.push(`${label} ${k}: 장면이 객체가 아닙니다`); continue; }
    if (s.tiers) {                                     // 증강 등급 장면
      if (typeof s.tiers !== "object") fail.push(`${label} ${k}: tiers 가 객체가 아닙니다`);
      continue;
    }
    checked++;
    if (!Array.isArray(s.top)) { fail.push(`${label} ${k}: top 이 배열이 아닙니다 (${typeof s.top})`); continue; }
    if (!Array.isArray(s.raw)) fail.push(`${label} ${k}: raw 가 배열이 아닙니다`);
    if (!s.top.length) { empty++; continue; }
    for (const r of s.top) {
      if (!r || typeof r.name !== "string" || !r.name) { fail.push(`${label} ${k}: 추천 항목에 이름이 없습니다`); break; }
      if (!NUMOK(r.score)) { fail.push(`${label} ${k} ${r && r.name}: 점수가 숫자가 아닙니다 (${r && r.score})`); break; }
      if (r.parts) for (const [p, v] of Object.entries(r.parts)) if (!NUMOK(v)) { fail.push(`${label} ${k} ${r.name}: ${p} 가 숫자가 아닙니다 (${v})`); break; }
    }
    if ("build" in s) {
      if (!Array.isArray(s.build)) fail.push(`${label} ${k}: build 가 배열이 아닙니다 (${typeof s.build}) — 빌드 칸 비교가 조용히 건너뛰어집니다`);
      else if (!s.build.length) fail.push(`${label} ${k}: build 가 비었습니다 — 빌드 칸 비교가 무의미해집니다`);
      else if (s.build.some((x) => typeof x !== "string" || !x)) fail.push(`${label} ${k}: build 에 이름이 아닌 값이 있습니다`);
    }
  }
  if (empty) fail.push(`${label}: 추천 결과가 비어 있는 장면 ${empty}개 — 양쪽이 비었다는 이유로 '같다' 고 볼 수 없습니다`);
  if (!checked) fail.push(`${label}: 순위를 가진 장면이 하나도 없습니다`);
  return { fail, warn, checked, empty };
}

// ─── 4. 계산 환경 지문 (기획서 §4.3) ─────────────────────────────────────────
const sha = (p) => (fs.existsSync(p) ? crypto.createHash("sha256").update(fs.readFileSync(p)).digest("hex").slice(0, 16) : null);
function envOf(root) {
  const f = (x) => path.join(root, x);
  let git = null;
  try { git = require("child_process").execSync("git rev-parse --short HEAD", { cwd: root, stdio: ["ignore", "pipe", "ignore"] }).toString().trim(); } catch {}
  const st = global.Stats || {};
  return {
    root: path.resolve(root),
    git,
    hash: { stats: sha(f("web/stats.js")), scoring: sha(f("web/scoring.js")), data: sha(f("web/data.json")), rules: sha(f("rules.json")) },
    pid: process.pid,
    node: process.version,
    // 모듈 캐시에 실제로 올라온 엔진 경로 — 다른 작업 사본의 엔진을 읽고 있으면 여기서 보인다
    loaded: Object.keys(require.cache).filter((k) => /web[\\/](stats|scoring)\.js$/.test(k)).map((k) => path.resolve(k)),
    // 기준 상대가 장면을 도는 동안 기본값 그대로였는지 (setTarget 이 남긴 값이 다음 장면에 새지 않았는지)
    targetAtEnd: st.TARGET ? { ...st.TARGET } : null,
    targetIsDefault: st.TARGET && st.DEFAULT_TARGET ? JSON.stringify(st.TARGET) === JSON.stringify(st.DEFAULT_TARGET) : null,
  };
}

function checkEnv(base, now) {
  const fail = [], warn = [], note = [];
  const a = base && base.env, b = now && now.env;
  if (!b) { warn.push("지금 결과에 환경 정보가 없습니다 (옛 방식으로 뜬 파일)"); return { fail, warn, note }; }
  if (b.loaded && b.loaded.length) {
    const outside = b.loaded.filter((p) => !p.startsWith(b.root));
    if (outside.length) fail.push(`다른 작업 사본의 엔진을 읽었습니다: ${outside.join(" · ")}`);
    note.push("읽은 엔진: " + b.loaded.map((p) => path.relative(b.root, p)).join(" · "));
  }
  if (b.targetIsDefault === false) fail.push(`장면을 다 돈 뒤 기준 상대가 기본값이 아닙니다 — setTarget 값이 다음 장면으로 샜습니다: ${JSON.stringify(b.targetAtEnd)}`);
  if (a && a.pid && b.pid && a.pid === b.pid) fail.push(`두 결과가 같은 프로세스(pid ${a.pid})에서 나왔습니다 — 엔진이 먼저 읽힌 쪽으로 고정돼 같은 엔진을 두 번 본 것일 수 있습니다`);
  if (a && a.hash && b.hash) {
    const same = Object.keys(b.hash).filter((k) => a.hash[k] && a.hash[k] === b.hash[k]);
    const diff = Object.keys(b.hash).filter((k) => a.hash[k] && a.hash[k] !== b.hash[k]);
    note.push(`파일 해시 — 같음 [${same.join(", ") || "없음"}] · 다름 [${diff.join(", ") || "없음"}]`);
    if (!diff.length) note.push("두 결과의 엔진·데이터 파일이 전부 같습니다 (같은 엔진끼리의 대조군이면 정상)");
  }
  if (a && a.git && b.git) note.push(`git ${a.git} → ${b.git}`);
  return { fail, warn, note };
}

// ─── 5. 종합 판정 ────────────────────────────────────────────────────────────
// 실패가 하나라도 있으면 '정상적인 회귀 테스트 결과' 로 집계하지 않는다 (기획서 §4.1 마지막 줄).
function validate(base, now, opts = {}) {
  const fail = [], warn = [], note = [];
  const push = (r) => { fail.push(...(r.fail || [])); warn.push(...(r.warn || [])); note.push(...(r.note || [])); };
  push(checkScenes(base, now));
  push(checkShape(base, "기준선"));
  push(checkShape(now, "지금"));
  if (opts.baseText) push(checkDuplicates(opts.baseText, "기준선"));
  if (opts.nowText) push(checkDuplicates(opts.nowText, "지금"));
  push(checkEnv(base, now));
  return { ok: fail.length === 0, fail, warn, note };
}

function reportValidation(v) {
  const L = [];
  L.push(v.ok ? "검증 도구 점검: 통과" : `검증 도구 점검: ❌ 실패 ${v.fail.length}건 — 아래 비교 결과를 회귀 테스트 통과로 집계하지 마세요`);
  for (const x of v.fail) L.push("  ❌ " + x);
  for (const x of v.warn) L.push("  ⚠️ " + x);
  for (const x of v.note) L.push("  · " + x);
  return L.join("\n");
}

module.exports = { checkScenes, checkShape, checkEnv, checkDuplicates, duplicateSceneKeys, envOf, validate, reportValidation };
