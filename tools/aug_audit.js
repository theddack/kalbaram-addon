// 증강 239종이 계산에 실제로 닿는 경로를 전수 확인 (Step 5 P5 §10.1)
// 아이템 때 item.effects 를 빠뜨렸던 실수를 되풀이하지 않도록 모든 경로를 본다.
const ROOT = process.cwd();
global.Stats = require(ROOT + "/web/stats.js");
const S = require(ROOT + "/web/scoring.js");
const fs = require("fs");
const d = JSON.parse(fs.readFileSync(ROOT + "/web/data.json", "utf8"));
const R = d.rules.augments || {};
const champs = d.champions.filter((c) => c.spells);
// 효과를 실제로 받을 만한 대표 챔피언들 (근접/원거리·물리/마법·탱커·지원을 고루)
const REPS = ["Jinx", "Garen", "Lux", "Malphite", "Soraka", "Yasuo", "Kayle", "Zed"].map((id) => champs.find((c) => c.id === id)).filter(Boolean);
// 주문력·공격력·체력에 비례하는 증강은 맨몸(능력치 0)으로 재면 전부 0 이라 '안 움직인다'로 잘못 잡힌다.
// 공격력·주문력·체력·치명타를 고루 주는 바구니를 들려서 잰다
const BASKET = ["라바돈의 죽음모자", "무한의 대검", "워모그의 갑옷"].map((n) => d.items.find((x) => x.name === n)).filter(Boolean);

const num = (v) => typeof v === "number" && isFinite(v);
function hasNumbers(obj) {
  let found = false;
  const walk = (v) => { if (found) return; if (num(v)) { found = true; return; } if (Array.isArray(v)) v.forEach(walk); else if (v && typeof v === "object") Object.values(v).forEach(walk); };
  walk(obj); return found;
}

const out = [];
for (const a of d.augments) {
  const r = R[a.id] || null;
  const paths = [];
  if ((a.effects || []).length) paths.push("effects");
  if (a.tags && Object.keys(a.tags).length) paths.push("자체 tags");   // 증강이 스스로 들고 있는 빌드 방향 태그                        // 설명에서 자동으로 뽑은 효과
  if (r && r.stats && Object.keys(r.stats).length) paths.push("rules.stats"); // 사람이 적은 능력치
  if (r && r.items) paths.push("rules.items");                                // 같이 가면 좋은 아이템
  if (r && r.tags) paths.push("rules.tags");
  if (r && r.requires) paths.push("rules.requires");
  if (r && r.convert) paths.push("rules.convert");
  if (r && r.lift) paths.push("rules.lift");
  if (r && (r.setsFeatures || r.itemsActive || r.zero || r.generic)) paths.push("rules.other");

  // 실제로 수치가 움직이는가 — 대표 챔피언에게 이 증강 하나를 줬을 때 전투 지표가 바뀌는지
  let moves = false, maxDelta = 0;
  for (const c of REPS) {
    try {
      const b = global.Stats.evaluate(c, 18, BASKET, [], { aram: true }).m;
      const as = S.augStatsOf ? S.augStatsOf([a], d.rules, c) : [];
      const x = global.Stats.evaluate(c, 18, BASKET, as, { aram: true }).m;
      for (const k of ["combo", "dps", "ehp", "support", "mobility", "control"]) {
        const dv = Math.abs((x[k] || 0) - (b[k] || 0));
        const scale = Math.abs(b[k] || 0) + 1;
        if (dv / scale > 1e-6) { moves = true; maxDelta = Math.max(maxDelta, dv / scale); }
      }
    } catch (e) { /* 계산 실패는 아래 상태로 잡힌다 */ }
    if (moves) break;
  }

  const numeric = hasNumbers(a.effects) || (r && hasNumbers(r.stats));
  let status;
  if (moves) status = "계산됨";
  else if (paths.some((p) => p.startsWith("rules.") && p !== "rules.stats")) status = "빌드에만";
  else if (numeric) status = "수치는 있는데 안 움직임";
  else if (a.tags && Object.keys(a.tags).length) status = "빌드에만";
  else if (!r && !(a.effects || []).length) status = "아무 경로도 없음";
  else status = "수치 없음";
  out.push({ id: a.id, name: a.name, rarity: a.rarity, paths, status, maxDelta });
}

const by = {};
for (const o of out) by[o.status] = (by[o.status] || 0) + 1;
console.log("증강 " + out.length + "종 — 계산 경로 전수 확인");
for (const [k, v] of Object.entries(by).sort((a, b) => b[1] - a[1])) console.log("  " + k.padEnd(22) + v);
const pathCnt = {};
for (const o of out) for (const p of o.paths) pathCnt[p] = (pathCnt[p] || 0) + 1;
console.log("\n경로별 (겹침 포함): " + Object.entries(pathCnt).map(([k, v]) => k + " " + v).join(" · "));
console.log("\n아무 경로도 없는 증강:");
for (const o of out.filter((x) => x.status === "아무 경로도 없음")) console.log("  " + o.name);
fs.writeFileSync(process.argv[2] || "augaudit.json", JSON.stringify(out, null, 1));
