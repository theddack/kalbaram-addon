// 두 판(버전)의 추천 엔진을 같은 입력으로 맞대 보는 도구.
//
//   node tools/engine_ab.js dump <나올 파일>            이 작업 사본의 엔진으로 장면을 뜬다
//   node tools/engine_ab.js dump <나올 파일> --data <다른 작업 사본>   데이터만 다른 데서 가져와 뜬다
//   node tools/engine_ab.js diff <A.json> <B.json>      두 장면 묶음을 맞대 본다
//   node tools/engine_ab.js counter                     상대 구성이 바뀔 때 추천이 달라지는지 센다
//
// 왜 'dump' 와 'diff' 가 갈라져 있나 (중요):
//   web/stats.js 는 global.Stats 에 한 번만 담깁니다. 한 프로세스에서 두 판을 불러오면 **먼저 읽힌 쪽**으로 고정돼
//   서로 다른 두 판을 비교하는 줄 알았는데 **같은 엔진을 두 번 돌리는** 비교가 됩니다 (v0.1.95 기획서 §7).
//   그래서 'dump' 는 엔진 하나당 프로세스 하나로 돌리고, 'diff' 는 저장된 파일끼리만 봅니다.
//
// 쓰는 법 (다른 판과 맞대 볼 때):
//   git worktree add /어딘가/wt95 v0.1.95
//   cd /어딘가/wt95 && node tools/engine_ab.js dump /어딘가/A.json
//   cd 여기        && node tools/engine_ab.js dump /어딘가/B.json
//   node tools/engine_ab.js diff /어딘가/A.json /어딘가/B.json
// 데이터의 몫과 엔진의 몫을 가르려면 한 번 더:
//   cd /어딘가/wt95 && node tools/engine_ab.js dump /어딘가/C.json --data 여기   (옛 엔진 + 새 데이터)
//   A→C 가 데이터만의 몫, C→B 가 엔진만의 몫입니다.
const fs = require("fs");
const path = require("path");
const ROOT = path.join(__dirname, "..");
const R = require(path.join(ROOT, "tools", "rec_baseline.js"));
const V = require(path.join(ROOT, "tools", "verify.js"));

function loadData(from) {
  const raw = JSON.parse(fs.readFileSync(path.join(from, "web", "data.json"), "utf8"));
  return require(path.join(ROOT, "tools", "exp_env")).patchData(raw);
}

function dump(out, dataFrom) {
  const d = loadData(dataFrom || ROOT);
  const t0 = Date.now();
  const snap = R.snapshot(d);
  snap.measuredMs = Date.now() - t0;          // 성능 비교용: 같은 기계·같은 입력에서 잰 시간
  snap.dataFrom = path.resolve(dataFrom || ROOT);
  fs.writeFileSync(out, JSON.stringify(snap, null, 1) + "\n");
  console.log(`장면 ${Object.keys(snap.scenes).length}개 · 엔진 ${JSON.stringify(snap.engine)} · 데이터 ${snap.version} ${snap.builtAt}`);
  console.log(`  ${snap.measuredMs}ms → ${out}`);
}

function diff(a, b) {
  const aText = fs.readFileSync(a, "utf8"), bText = fs.readFileSync(b, "utf8");
  const A = JSON.parse(aText), B = JSON.parse(bText);
  // 먼저 검증 도구 자체 점검 (Step 4-A). 실패하면 비교 결과를 회귀 테스트 통과로 집계하지 않는다.
  const v = V.validate(A, B, { baseText: aText, nowText: bText });
  console.log(V.reportValidation(v));
  if (!v.ok) {
    console.log("\n비교를 멈춥니다. 위 실패를 고친 뒤 다시 돌리세요. (그래도 보려면 --force)");
    if (!process.argv.includes("--force")) { process.exitCode = 1; return; }
    console.log("(--force: 아래 결과는 믿을 수 없습니다)\n");
  }
  console.log(R.report(R.compare(A, B), A, B));
  if (A.measuredMs && B.measuredMs) {
    const pct = ((B.measuredMs / A.measuredMs - 1) * 100).toFixed(1);
    console.log(`같은 장면을 도는 데 걸린 시간: ${A.measuredMs}ms → ${B.measuredMs}ms (${pct > 0 ? "+" : ""}${pct}%) · 한 번 잰 값이라 여러 번 돌려 보세요`);
  }
}

// 상대 구성이 바뀌면 추천이 달라지는가. 지금은 '받는 마법 비율' 만 흔든다 —
// 체력·방어력·회복·실제 조합까지 흔드는 것은 아직 못 하는 일로 남겨 둡니다 (기획서 §9.2)
const MAG = [0.1, 0.3, 0.5, 0.7, 0.9];
const MAIN = ["Mage", "Marksman", "Tank", "Fighter", "Assassin", "Support"];
function counter() {
  const d = loadData(ROOT);
  const S = require(path.join(ROOT, "web", "scoring.js"));
  S.attachSimilar(d.champions, null, d.items);
  let moved3 = 0, moved1 = 0;
  const agg = {};
  for (const c of d.champions) {
    const sets = MAG.map((m) => R.ranking(d, c, [], [], { aram: true, enemyMagic: m }).top.map((x) => x.name));
    const t3 = new Set(sets.map((s) => s.slice(0, 3).slice().sort().join("|"))).size > 1;
    if (t3) moved3++;
    if (new Set(sets.map((s) => s[0])).size > 1) moved1++;
    for (const p of (c.tags || [])) { agg[p] = agg[p] || [0, 0]; agg[p][1]++; if (t3) agg[p][0]++; }
  }
  const n = d.champions.length;
  console.log(`챔피언 ${n}명 · 받는 마법 비율 ${MAG.join("/")}`);
  console.log(`  Top3 가 달라진 챔피언 ${moved3}명 (${(moved3 / n * 100).toFixed(1)}%) · 1순위가 달라진 챔피언 ${moved1}명`);
  console.log("  역할군별 (태그가 겹치면 양쪽에 다 셈): " + MAIN.filter((p) => agg[p]).map((p) => `${p} ${agg[p][0]}/${agg[p][1]}`).join(" · "));
}

const [cmd, ...rest] = process.argv.slice(2);
const flag = (name) => { const i = rest.indexOf(name); return i >= 0 ? rest[i + 1] : null; };
const plain = rest.filter((x, i) => !x.startsWith("--") && !(i > 0 && rest[i - 1].startsWith("--")));
if (cmd === "dump" && plain[0]) dump(plain[0], flag("--data"));
else if (cmd === "diff" && plain[1]) diff(plain[0], plain[1]);
else if (cmd === "counter") counter();
else {
  console.log(fs.readFileSync(__filename, "utf8").split("\n").filter((l) => l.startsWith("//")).map((l) => l.slice(3)).join("\n"));
  process.exitCode = 1;
}
