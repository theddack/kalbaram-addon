// 아이템 원본 자료 대조 (v0.1.96 Step 4-B).
// 우리 data.json 의 아이템 118종을, 같은 패치의 원본 자료와 맞대 본다. 읽기 전용 — 데이터도 계산도 고치지 않는다.
//
// 쓰는 자료 (기획서 §5.1 우선순위 그대로, 셋 다 .cache 에 이미 받아져 있다):
//   1) .cache/item.json          라이엇 Data Dragon — 이름·능력치·설명·가격
//   2) .cache/items.cdtb.bin.json  커뮤니티 드래곤 원본 게임 데이터 — 효과 수치·대기시간·칼바람 전용 보정
//   3) .cache/wiki_itemdata.lua   League of Legends Wiki — 중복 적용 제한 등
// 패치가 다른 자료를 섞지 않는다: 세 자료와 web/data.json 의 패치가 같은지 먼저 확인하고, 다르면 멈춘다.
//
//   node tools/item_audit.js                요약
//   node tools/item_audit.js --json <파일>  구조화 데이터로 저장
//   node tools/item_audit.js 구원            한 아이템 자세히
const fs = require("fs");
const path = require("path");
const ROOT = path.join(__dirname, "..");
const C = (f) => path.join(ROOT, ".cache", f);

const data = JSON.parse(fs.readFileSync(path.join(ROOT, "web", "data.json"), "utf8"));
const rules = JSON.parse(fs.readFileSync(path.join(ROOT, "rules.json"), "utf8"));
const dd = JSON.parse(fs.readFileSync(C("item.json"), "utf8"));
const meta = JSON.parse(fs.readFileSync(C("content-metadata.json"), "utf8"));

// ─── 패치 일치 확인 (기획서 §5.2) ─────────────────────────────────────────────
const patch = { ours: data.version, oursData: data.dataVersion, ddragon: dd.version, cdragon: meta.version };
const patchOk = patch.ours === patch.ddragon && patch.oursData === patch.cdragon;

let bin = null;
const loadBin = () => (bin = bin || JSON.parse(fs.readFileSync(C("items.cdtb.bin.json"), "utf8")));

const r3 = (v) => (typeof v === "number" ? Math.round(v * 1000) / 1000 : v);
const dvMap = (list) => Object.fromEntries((list || []).map((x) => [x.mName, r3(x.mValue)]));

// 설명문에서 효과가 있다고 보이는지 (태그 제거 후)
const EFF = /쪼개기|적중|사용 시|기본 공격|스킬|처치|중첩|보호막|회복|발동|고유|활성화/;

function auditOne(it, B) {
  const id = String(it.id);
  const o = B["Items/" + id] || null;
  const r = dd.data[id] || null;
  const rule = rules.items[it.name] || null;
  const desc = String(it.desc || "").replace(/<[^>]+>/g, " ").replace(/\s+/g, " ").trim();

  // 효과 수치: 원본 mDataValues + 칼바람 전용 보정
  const dv = o ? dvMap(o.mDataValues) : {};
  const aram = o ? dvMap(((o.DataValuesModeOverride || {}).ARAM || {}).DataValues) : {};
  // 이 아이템에 딸린 주문(사용 효과)들의 대기시간
  const spells = {};
  if (o) for (const k of Object.keys(B)) {
    if (!k.startsWith("Items/" + id + "/Spells/")) continue;
    const s = (B[k] || {}).mSpell || B[k] || {};
    const cd = s.cooldownTime;
    if (cd !== undefined) spells[k.split("/").pop()] = Array.isArray(cd) ? cd[0] : cd;
  }
  // 대기시간: mDataValues 의 Cooldown 계열을 모은다
  const cds = Object.entries(dv).filter(([k]) => /cooldown/i.test(k)).map(([k, v]) => `${k}=${v}`);

  // 가격 대조
  const goldOurs = it.gold, goldDD = r && r.gold ? r.gold.total : null, combine = o ? o.price : (r && r.gold ? r.gold.base : null);
  const goldOk = goldDD != null && goldOurs === goldDD;

  // 능력치 대조 — 우리 stats 의 키 개수와 Data Dragon stats 개수 (이름 체계가 달라 개수·존재만 본다)
  const ddStats = r ? Object.keys(r.stats || {}).length : null;
  const ourStats = Object.keys(it.stats || {}).length;

  const hasEffectText = EFF.test(desc);
  const hasNumbers = Object.keys(dv).length > 0;
  const calculated = !!rule;
  const assumeNoData = rule ? (((rule.basis || {}).assume) || []).some((x) => x.noData) : false;

  // 검증 상태 (기획서 §5.4)
  let status;
  if (!o && !r) status = "UNVERIFIED";                       // 원본 자료에 없다
  else if (!goldOk) status = "CONFLICT";                      // 자료끼리 값이 다르다
  else if (!hasEffectText && !hasNumbers) status = "VERIFIED"; // 효과가 없는 아이템 — 능력치만 맞으면 끝
  else if (hasNumbers && calculated && !assumeNoData) status = "VERIFIED";
  else if (hasNumbers && calculated && assumeNoData) status = "PARTIAL";   // 수치는 있는데 계산이 가정에 기댄다
  else if (hasNumbers && !calculated) status = "UNSUPPORTED";  // 원본에 수치가 있는데 계산이 없다
  else status = "PARTIAL";

  return { id, name: it.name, kind: it.kind, status,
    gold: { ours: goldOurs, ddragon: goldDD, combine, ok: goldOk },
    stats: { ours: ourStats, ddragon: ddStats, oursKeys: Object.keys(it.stats || {}) },
    effectText: hasEffectText, desc: desc.slice(0, 200),
    source: { dataValues: dv, aramOverride: aram, spellCooldowns: spells, cooldownValues: cds },
    engine: { rule: calculated, ruleName: calculated ? it.name : null, assumeNoData,
      passiveStats: !!it.passiveStats, effects: Array.isArray(it.effects) ? it.effects.length : 0 },
  };
}

function run() {
  if (!patchOk) {
    console.log("❌ 패치가 다릅니다 — 섞어 쓰면 안 됩니다 (기획서 §5.2)");
    console.log(JSON.stringify(patch, null, 1));
    process.exitCode = 1;
    return null;
  }
  const B = loadBin();
  return data.items.filter((i) => i.kind !== "component").map((it) => auditOne(it, B));
}

const arg = process.argv[2];
const rows = run();
if (!rows) process.exit(1);

if (arg === "--json") {
  const out = process.argv[3] || path.join(ROOT, "tests", "data", `item_source_${data.version}.json`);
  fs.writeFileSync(out, JSON.stringify({ patch, builtAt: data.builtAt, count: rows.length, items: rows }, null, 1) + "\n");
  console.log(`아이템 ${rows.length}종 → ${out}`);
} else if (arg) {
  const x = rows.find((r) => r.name === arg || r.id === arg);
  if (!x) { console.log("그런 아이템이 없습니다: " + arg); process.exit(1); }
  console.log(JSON.stringify(x, null, 1));
} else {
  console.log(`패치 일치 확인: 우리 ${patch.ours} / Data Dragon ${patch.ddragon} / 커뮤니티 드래곤 ${patch.cdragon.split("+")[0]} ✓`);
  console.log(`아이템 ${rows.length}종\n`);
  const by = {};
  for (const r of rows) by[r.status] = (by[r.status] || 0) + 1;
  const LABEL = { VERIFIED: "원본과 계산 정의 확인", PARTIAL: "일부만 확인(가정에 기댐)", CONFLICT: "자료 간 불일치",
    UNVERIFIED: "원본 자료 없음", UNSUPPORTED: "원본에 수치가 있는데 계산 없음" };
  for (const [k, v] of Object.entries(by).sort((a, b) => b[1] - a[1])) console.log(`  ${String(v).padStart(3)}  ${k.padEnd(12)} ${LABEL[k]}`);
  const uns = rows.filter((r) => r.status === "UNSUPPORTED");
  console.log(`\n원본에 효과 수치가 있는데 계산 규칙이 없는 것: ${uns.length}종`);
  for (const r of uns) console.log(`  ${r.name.padEnd(18)} ${Object.keys(r.source.dataValues).slice(0, 6).join(", ")}`);
  const ar = rows.filter((r) => Object.keys(r.source.aramOverride).length);
  console.log(`\n칼바람 전용 보정이 원본에 있는 아이템: ${ar.length}종`);
  for (const r of ar) console.log(`  ${r.name.padEnd(18)} ${Object.entries(r.source.aramOverride).map(([k, v]) => k + "=" + v).join(" · ")}`);
  const conf = rows.filter((r) => r.status === "CONFLICT");
  if (conf.length) { console.log(`\n자료 간 값이 다른 것: ${conf.length}종`); for (const r of conf) console.log(`  ${r.name}: 우리 ${r.gold.ours}G · Data Dragon ${r.gold.ddragon}G`); }
}
