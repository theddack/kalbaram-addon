// 추천 기준선: 지금 계산이 내는 추천을 저장해 두고, 계산을 고친 뒤 무엇이 바뀌었는지 자동으로 비교한다.
//   node tools/rec_baseline.js            저장된 기준선(tests/data/rec_baseline.json)과 비교해 바뀐 점 요약
//   node tools/rec_baseline.js --update   지금 결과를 기준선으로 저장 (바뀐 게 의도한 개선일 때만)
//   node tools/rec_baseline.js --json     비교 결과를 JSON 으로
// 장면 (화면 app.js 와 같은 입력: 칼바람 aram, 공식·비슷한 챔피언 추천, 점수가 비슷하면 tieOrder):
//   solo:<챔피언>        모든 챔피언 · 증강 없음 · 아이템 없음 → 다음 구매 순위 Top6 + 균형 빌드 6칸
//   aug:<챔피언>:<증강>  대표 챔피언 · 등급마다 수치 1위 증강 하나 → 순위 Top6 + 증강 몰빵 빌드 + 증강 등급 Top5
//   game:<판>:<초>       실제 기록한 판의 그 시각 (레벨·완성 아이템·고른 증강) → 순위 Top6
// 비교: Top1 바뀜 · Top3 구성 바뀜 · Top6 구성 바뀜 · 빌드 칸 바뀜 · tieOrder 때문에 계산 순서와 달라진 장면 수
const fs = require("fs");
const path = require("path");
const WEB = path.join(__dirname, "..", "web");
global.Stats = global.Stats || require(path.join(WEB, "stats.js"));
const S = require(path.join(WEB, "scoring.js"));
require("./exp_env")(S, global.Stats);  // 실험 설정 (tools/exp_env.js)
const V = require("./verify.js");                 // 검증 도구 자체 점검 (Step 4-A)
const DATADIR = path.join(__dirname, "..", "tests", "data");
const FILE = path.join(DATADIR, "rec_baseline.json");            // 맨 처음 기준선 (16.22.1) — 지우지도 덮어쓰지도 않는다
const GAMES = path.join(DATADIR, "games");

// 패치마다 기준선을 따로 둔다 (v0.1.95 Phase 5A, 2026-11-26).
// 왜: 게임 데이터가 바뀌면 예전 기준선과는 비교할 수 없어 테스트가 통째로 건너뛰어졌다 (16.22 기준선으로 16.23 을 보던 동안
// 회귀 테스트가 꺼져 있었다). 이제 지금 패치에 맞는 기준선 파일이 있으면 그걸로 비교하고, 없을 때만 건너뛴다.
const baseFileFor = (ver) => path.join(DATADIR, `rec_baseline_${String(ver || "").replace(/[^\w.-]/g, "_")}.json`);
// 지금 데이터에 맞는 기준선 파일 (없으면 null). 맨 처음 기준선도 후보에 넣는다
function pickBase(d) {
  for (const f of [baseFileFor(d.version), FILE]) {
    if (!fs.existsSync(f)) continue;
    const b = JSON.parse(fs.readFileSync(f, "utf8"));
    if (b.dataVersion === d.dataVersion && b.version === d.version && (!b.builtAt || b.builtAt === d.builtAt)) return { file: f, base: b };
  }
  return null;
}
// 왜 비교를 못 하는지 한 줄로 (테스트가 건너뛸 때 이 문장을 그대로 보여 준다)
function whyNoBase(d) {
  const f = baseFileFor(d.version);
  const seen = [FILE, f].filter((p) => fs.existsSync(p)).map((p) => {
    const b = JSON.parse(fs.readFileSync(p, "utf8"));
    return `${path.basename(p)}=${b.version}(${b.builtAt || "시각 없음"})`;
  });
  return `기준선 없음 — 지금 데이터 ${d.version}(${d.builtAt || "시각 없음"}) · 가진 기준선 [${seen.join(" · ")}]`
    + ` → 바뀐 점을 보고(node tools/rec_baseline.js) 이 패치의 기준선을 저장하세요(--update → ${path.basename(f)})`;
}

// augment_quality 대표 12명 + 정확도 기획서 우선 챔피언 (바루스·징크스·케이틀린·진·베인·케일)
const FIXED = (() => { try { return JSON.parse(fs.readFileSync(path.join(__dirname, "..", "tests", "data", "fixed_scenes.json"), "utf8")); } catch { return { pairs: [] }; } })();
const REPS = ["Jinx", "Ezreal", "Lux", "Annie", "Malphite", "Garen", "Zed", "Sona", "Darius", "Yasuo", "Vayne", "Nami",
  "Varus", "Caitlyn", "Jhin", "Kayle"];
const TOP = 6;
const OPTS = { aram: true };
const r4 = (x) => Math.round(x * 1e4) / 1e4;

// app.js itemRanking 과 같은 순서: rankItems → (증강이 있으면) 연계 표시 → tieOrder
const LINK_TOP = 6;
function rankRows(d, c, chosen, fixed, opts = OPTS) {
  const w = S.profile(c, d.tags);
  const rows = S.rankItems(d.items, w, chosen, fixed, d.rules, c, opts, chosen.length ? "augment" : "balanced");
  const ctx = S.augContext(chosen, d.rules);
  if (chosen.length) {
    const syn = S.itemSynergy(d.items, w, chosen, fixed, d.rules, c, opts);
    const links = rows.filter((r) => r.item.kind !== "special" || ctx.wanted[r.item.name])
      .filter((r) => syn[r.item.id] && syn[r.item.id].delta > 0.1)
      .sort((a, b) => syn[b.item.id].delta - syn[a.item.id].delta).slice(0, LINK_TOP).map((r) => r.item.id);
    for (const r of rows) r.synergy = links.includes(r.item.id) || !!ctx.wanted[r.item.name];
  }
  const official = S.officialWeights(c, 1) || {};
  const prio = (r) => (ctx.wanted[r.item.name] ? 0 : r.synergy ? 1 : official[r.item.id] ? 2 : 3);
  return { rows, prio };
}
// 아이템 점수 구성: 지표별 수치 이득(gain: 한타 피해·초당 피해·버티는 힘·지원·기동·제어, 맨몸 대비 비율) + 태그 점수.
// 순위가 바뀌면 어느 항목이 바뀌었는지 비교한다 (기획서 8.2 '변경 원인')
const PARTS = ["combo", "dps", "ehp", "support", "mobility", "control"];
const partsOf = (r) => (r.gain ? Object.fromEntries(PARTS.map((k) => [k, r4(r.gain[k] || 0)]).filter(([, v]) => v)) : {});
function ranking(d, c, chosen, fixed, opts = OPTS) {
  const { rows, prio } = rankRows(d, c, chosen, fixed, opts);
  const raw = rows.filter((r) => r.item.kind === "legendary" && !r.offType).map((r) => r.item.name);
  const ordered = S.tieOrder(rows, prio).filter((r) => r.item.kind === "legendary" && !r.offType);
  return {
    top: ordered.slice(0, TOP).map((r) => ({ name: r.item.name, score: r4(r.score), tag: r4(r.tagScore || 0), parts: partsOf(r),
      ...(r.synergy ? { link: true } : {}), ...(r.tie ? { tie: r.tie } : {}) })),
    raw: raw.slice(0, TOP),  // tieOrder 를 쓰기 전 계산 순서
  };
}

// 화면(app.js enemyInfo·statOpts)과 같은 적 마법 비율: 적마다 라이엇 주 피해 유형(완성 아이템 2개 이상이면 산 아이템),
// 킬 1개 +0.1 · 완성 아이템 1개 +0.25 가중, 반영 60%, 0.1 단위
function enemyMagicOf(d, enemies) {
  if (!enemies.length) return null;
  const share = { magic: 1, physical: 0, mixed: 0.5 };
  let wsum = 0, mag = 0;
  for (const e of enemies) {
    const leg = e.items.filter((i) => i.kind === "legendary");
    const ap = leg.filter((i) => ((i.tags || {}).AP || 0) >= 0.5).length, ad = leg.filter((i) => ((i.tags || {}).AD || 0) >= 0.5).length;
    const by = leg.length >= 2 && ap + ad ? ap / (ap + ad) : null;
    const w = 1 + 0.1 * (e.kills || 0) + 0.25 * leg.length;
    wsum += w;
    mag += w * (by ?? share[e.champ.damageType] ?? 0.5);
  }
  return Math.round((0.5 + (mag / wsum - 0.5) * 0.6) * 10) / 10;
}

// 화면(app.js enemyTarget·avgSlotBonus)과 같은 '예상 상대': 적들을 18레벨 + 지금 산 아이템으로 세우고
// 빈 칸은 전 챔피언 평균이 기본 기준 상대에 모자란 만큼으로 메운 뒤, 방어력·마저·체력을 평균한다.
// 왜 필요한가: 이 값을 안 넣으면 실게임 장면이 그 판의 상대가 아니라 기본 기준 상대(체력 3190)로 계산된다
// (v0.1.96 Step 4-A 에서 setTargetCalls 가 263장면 내내 0 이었다). 구원처럼 상대 최대 체력에 비례하는
// 효과는 이 값 하나로 점수가 크게 달라진다.
let _slotBonus = null;
function avgSlotBonus(d) {
  if (_slotBonus) return _slotBonus;
  const sum = { ARMOR: 0, MR: 0, HP: 0 };
  const list = d.champions.filter((c) => c.spells);
  for (const c of list) {
    const t = global.Stats.computeStats(c, 18, [], [], OPTS).total;
    for (const k of Object.keys(sum)) sum[k] += t[k] / list.length;
  }
  const D = global.Stats.DEFAULT_TARGET;
  _slotBonus = Object.fromEntries(Object.keys(sum).map((k) => [k, Math.max(0, (D[k] - sum[k]) / S.SLOTS)]));
  _slotBonus.bonusHP = _slotBonus.HP;  // 아이템이 올리는 체력은 전부 추가 체력
  return _slotBonus;
}
function enemyTargetOf(d, enemies) {
  if (!enemies || !enemies.length) return null;
  const sb = avgSlotBonus(d);
  const sum = { ARMOR: 0, MR: 0, HP: 0, bonusHP: 0 };
  for (const e of enemies) {
    const t = global.Stats.computeStats(e.champ, 18, e.items, [], OPTS).total;
    const empty = Math.max(0, S.SLOTS - e.items.length);
    for (const k of Object.keys(sum)) sum[k] += ((k === "bonusHP" ? t.bonusHP : t[k]) + empty * sb[k]) / enemies.length;
  }
  const r5 = (v) => Math.round(v / 5) * 5;
  // 적 회복·보호막은 적의 증강을 모르는 기록이라 넣지 않는다 (화면은 enemyHealRows 로 넣는다) — 미반영으로 남긴다
  return { ARMOR: r5(sum.ARMOR), MR: r5(sum.MR), HP: Math.round(sum.HP / 50) * 50, bonusHP: Math.round(sum.bonusHP / 50) * 50 };
}

function build(d, c, chosen, key) {
  const w = S.profile(c, d.tags);
  const b = S.buildConcepts(d.items, w, chosen, [], d.rules, c, OPTS, [key])[0];
  return b ? b.pick.map((p) => p.item.name) : [];
}

// 실제 기록한 판: 각 5분 기록의 레벨·완성 아이템·그 시각까지 고른 증강
function gameScenes(d) {
  if (!fs.existsSync(GAMES)) return [];
  const out = [];
  for (const name of fs.readdirSync(GAMES).sort()) {
    const dir = path.join(GAMES, name);
    if (!fs.existsSync(path.join(dir, "game.json"))) continue;
    const game = JSON.parse(fs.readFileSync(path.join(dir, "game.json"), "utf8"));
    const c = d.champions.find((x) => x.id === game.champion);
    if (!c) continue;
    const files = fs.readdirSync(dir).filter((f) => /^live_\d+s\.json$/.test(f))
      .sort((a, b) => parseInt(a.slice(5)) - parseInt(b.slice(5)));
    for (const f of files) {
      const raw = JSON.parse(fs.readFileSync(path.join(dir, f), "utf8"));
      const ap = raw.activePlayer || {};
      if (!ap.championStats || !ap.championStats.moveSpeed) continue;
      const t = Math.round((raw.gameData || {}).gameTime || 0);
      const me = (raw.allPlayers || []).find((p) => p.riotId === ap.riotId);
      if (!me) continue;
      const fixed = me.items.map((i) => d.items.find((x) => x.id === String(i.itemID))).filter(Boolean);
      const chosen = game.augments.filter(([, at]) => at <= t).map(([id]) => d.augments.find((a) => a.id === id)).filter(Boolean);
      const champOf = (p) => d.champions.find((x) => x.id === String(p.rawChampionName || "").replace(/^game_character_displayname_/, ""));
      const enemies = (raw.allPlayers || []).filter((p) => p.team !== me.team).map((p) => ({ champ: champOf(p), kills: (p.scores || {}).kills || 0,
        items: (p.items || []).map((i) => d.items.find((x) => x.id === String(i.itemID))).filter(Boolean) })).filter((e) => e.champ);
      const enemyMagic = enemyMagicOf(d, enemies);
      out.push({ key: `game:${name}:${t}`, champ: c.id, level: ap.level, items: fixed.map((i) => i.name), augs: chosen.map((a) => a.id), enemyObjs: enemies,
        gold: Math.round(ap.currentGold || 0), enemies: enemies.map((e) => e.champ.id), enemyItems: enemies.reduce((n, e) => n + e.items.filter((i) => i.kind === "legendary").length, 0),
        enemyMagic, c, chosen, fixed });
    }
  }
  return out;
}

function snapshot(d) {
  S.attachSimilar(d.champions, null, d.items);  // 화면과 같게
  // 장면을 도는 동안 기준 상대(setTarget)가 몇 번 바뀌는지 센다 (기획서 §4.3).
  // 엔진 파일은 건드리지 않고, 이 프로세스에서만 감싸서 센 뒤 원래대로 돌려 놓는다.
  const realSetTarget = global.Stats.setTarget;
  let setTargetCalls = 0;
  global.Stats.setTarget = function (...a) { setTargetCalls++; return realSetTarget.apply(this, a); };
  const scenes = {};
  for (const c of d.champions) {
    const r = ranking(d, c, [], []);
    scenes[`solo:${c.id}`] = { ...r, build: build(d, c, [], "balanced") };
  }
  // 고정 회귀 장면: 엔진이 지금 뭘 1위로 뽑든 상관없이 늘 같은 (챔피언, 증강) 조합을 잰다.
  // 예전엔 장면 ID 가 엔진의 1위 증강이라, 엔진을 고치면 비교 대상 자체가 바뀌어 '없어진 장면 6개 / 새 장면 6개'가 됐다
  // (v0.1.96 Step 4-C 몰왕검 수정 때 실제로 겪었다). 고정 목록은 tests/data/fixed_scenes.json 이다.
  for (const fx of FIXED.pairs || []) {
    const c = d.champions.find((x) => x.id === fx.champ);
    const a = d.augments.find((x) => x.id === fx.aug);
    if (!c || !a) continue;  // 패치로 사라졌으면 건너뛴다 (검증 도구가 '없어진 장면'으로 잡는다)
    const r = ranking(d, c, [a], []);
    scenes[`aug:${c.id}:${a.id}`] = { ...r, build: build(d, c, [a], "augment"), input: { ...(r.input || {}), fixed: true } };
  }
  // 동적 탐색: 엔진이 지금 등급마다 몇 위를 1위로 뽑는가. 장면 ID 는 등급이라 엔진이 바뀌어도 흔들리지 않고,
  // 어떤 증강을 골랐는지는 결과 안에 적는다. 고정 회귀와 섞지 않으려고 prefix 를 나눈다 (Step 5 §6.2)
  for (const id of REPS) {
    const c = d.champions.find((x) => x.id === id);
    if (!c) continue;
    const w = S.profile(c, d.tags);
    const tiers = S.augmentTiers(d.augments, d.items, w, [], [], d.rules, c, OPTS);
    const tierTop = {};
    for (const rarity of [0, 1, 2]) {
      const list = d.augments.filter((a) => a.rarity === rarity && tiers[a.id]);
      const num = list.filter((a) => tiers[a.id].basis === "수치").sort((a, b) => tiers[a.id].rank - tiers[b.id].rank);
      tierTop[rarity] = num.slice(0, 5).map((a) => `${a.id}:${tiers[a.id].tier}`);
      const a = num[0];
      if (!a) continue;
      const r = ranking(d, c, [a], []);
      scenes[`augdyn:${c.id}:${rarity}`] = { ...r, build: build(d, c, [a], "augment"), input: { ...(r.input || {}), pickedAug: a.id, pickedName: a.name } };
    }
    scenes[`tiers:${c.id}`] = { tiers: tierTop };
  }
  for (const g of gameScenes(d)) {
    // 게임 중 화면처럼 적 구성(받는 마법 비율)을 넣는다. 레벨·골드는 순위 계산에 안 쓰여(18레벨 완성 기준) 기록만 한다
    const opts = g.enemyMagic != null ? { ...OPTS, enemyMagic: g.enemyMagic } : OPTS;
    // 그 판의 실제 상대를 넣고 잰 뒤 반드시 기본값으로 되돌린다 (값이 다음 장면으로 새면 안 된다)
    const tgt = enemyTargetOf(d, g.enemyObjs);
    if (tgt) { global.Stats.setTarget(tgt); S.clearMemo(); }
    const r = ranking(d, g.c, g.chosen, g.fixed, opts);
    if (tgt) { global.Stats.setTarget(null); S.clearMemo(); }
    const assume = g.chosen.filter((a) => ((d.rules.augments[a.id] || {}).basis || {}).assume).map((a) => a.id);
    scenes[g.key] = { ...r, input: { champ: g.champ, level: g.level, items: g.items, augs: g.augs, gold: g.gold,
      enemies: g.enemies, enemyItems: g.enemyItems, enemyMagic: g.enemyMagic, ...(tgt ? { target: tgt } : {}), ...(assume.length ? { assumeAugs: assume } : {}) } };
  }
  // 엔진 버전: 프로그램 버전 + 계산 전체 가정값(기준 상대·ASSUMPTIONS)의 지문. 가정이 바뀌면 지문이 바뀐다
  const ver = (fs.readFileSync(path.join(__dirname, "..", "desktop.py"), "utf8").match(/APP_VERSION = "([^"]+)"/) || [])[1];
  const assumeHash = require("crypto").createHash("sha1").update(JSON.stringify([global.Stats.DEFAULT_TARGET, global.Stats.ASSUMPTIONS])).digest("hex").slice(0, 10);
  global.Stats.setTarget = realSetTarget;
  const env = { ...V.envOf(path.join(__dirname, "..")), setTargetCalls };
  return { dataVersion: d.dataVersion, version: d.version, builtAt: d.builtAt, engine: { app: ver, assumptions: assumeHash }, env, scenes };
}

const names = (a) => (a || []).map((x) => (typeof x === "string" ? x : x.name));
const sameSet = (a, b) => a.length === b.length && a.every((x) => b.includes(x));

// 1순위가 바뀐 원인: 새 1순위가 근거 순서로 올라왔는지, 아니면 두 아이템 점수 차이를 가장 크게 바꾼 항목(지표·태그)
const PART_LABEL = { combo: "한타 피해", dps: "초당 피해", ehp: "버티는 힘", support: "지원", mobility: "기동", control: "제어", tag: "태그 점수" };
function causeOf(a, b) {
  const nb = b.top[0], oldInB = b.top.find((x) => x.name === a.top[0].name), na = a.top.find((x) => x.name === nb.name);
  if (nb.tie && !(na && na.tie)) return ` [근거 순서: ${nb.tie}]`;
  if (!na || !oldInB || !na.parts || !oldInB.parts) return "";
  // (새 1순위 − 옛 1순위) 점수 차이의 변화를 항목별로
  const diff = (s, t) => { const o = {}; for (const k of [...PARTS, "tag"]) o[k] = (k === "tag" ? (s.tag || 0) - (t.tag || 0) : ((s.parts || {})[k] || 0) - ((t.parts || {})[k] || 0)); return o; };
  const before = diff(na, a.top[0]), after = diff(nb, oldInB);
  const ch = Object.keys(after).map((k) => [k, after[k] - before[k]]).sort((x, y) => Math.abs(y[1]) - Math.abs(x[1]));
  return ch[0] && Math.abs(ch[0][1]) > 1e-4 ? ` [${PART_LABEL[ch[0][0]]} ${ch[0][1] > 0 ? "+" : ""}${ch[0][1].toFixed(3)}]` : "";
}

function compare(base, now) {
  const sum = { scenes: 0, top1: [], top3: [], top6: [], build: [], tiers: [], added: [], removed: [],
    tieBase: 0, tieNow: 0, scoreShift: 0 };
  const keys = new Set([...Object.keys(base.scenes), ...Object.keys(now.scenes)]);
  const tieMoved = (s) => s && s.raw && s.top && names(s.top).some((n, i) => n !== s.raw[i]);
  for (const k of [...keys].sort()) {
    const a = base.scenes[k], b = now.scenes[k];
    if (!a) { sum.added.push(k); continue; }
    if (!b) { sum.removed.push(k); continue; }
    sum.scenes++;
    if (tieMoved(a)) sum.tieBase++;
    if (tieMoved(b)) sum.tieNow++;
    if (a.tiers) {
      if (JSON.stringify(a.tiers) !== JSON.stringify(b.tiers)) sum.tiers.push(k);
      continue;
    }
    const ta = names(a.top), tb = names(b.top);
    if (ta[0] !== tb[0]) sum.top1.push(`${k}: ${ta[0]} → ${tb[0]}` + causeOf(a, b));
    if (!sameSet(ta.slice(0, 3), tb.slice(0, 3))) sum.top3.push(k);
    if (!sameSet(ta, tb)) sum.top6.push(k);
    if (a.build && !sameSet(a.build, b.build)) sum.build.push(`${k}: -[${a.build.filter((x) => !b.build.includes(x)).join(", ")}] +[${b.build.filter((x) => !a.build.includes(x)).join(", ")}]`);
    for (const x of a.top) {
      const y = b.top.find((t) => t.name === x.name);
      if (y) sum.scoreShift = Math.max(sum.scoreShift, Math.abs(y.score - x.score));
    }
  }
  return sum;
}

function report(sum, base, now) {
  const eng = (x) => (x.engine ? `v${x.engine.app} 가정 ${x.engine.assumptions}` : "엔진 정보 없음");
  const lines = [`기준선 데이터 ${base.dataVersion} (${eng(base)}) · 지금 ${now.dataVersion} (${eng(now)})`, `장면 ${sum.scenes}개 비교 (양쪽에 다 있는 것만 · 새 장면 ${sum.added.length} · 없어진 장면 ${sum.removed.length})`];
  const n = (label, list, show = 12) => {
    lines.push(`${label}: ${list.length}`);
    for (const x of list.slice(0, show)) lines.push(`  ${x}`);
    if (list.length > show) lines.push(`  … ${list.length - show}개 더`);
  };
  n("1순위 바뀜", sum.top1);
  n("Top3 구성 바뀜", sum.top3, 0);
  n("Top6 구성 바뀜", sum.top6, 0);
  n("빌드 칸 바뀜", sum.build);
  n("증강 등급 Top5 바뀜", sum.tiers);
  lines.push(`점수가 비슷해 계산 순서와 달라진 장면 (tieOrder): 기준선 ${sum.tieBase} → 지금 ${sum.tieNow}`);
  lines.push(`같은 아이템 점수 최대 변화: ${sum.scoreShift.toFixed(4)}`);
  // 제외된 장면은 번호를 다 적는다 (v0.1.95 F5-E): 비교 가능 / 한쪽에만 있는 장면을 가려 두려고
  if (sum.added.length) n("새 장면 (지금만 있음 — 증강·아이템이 새로 생긴 자리)", sum.added, 60);
  if (sum.removed.length) n("없어진 장면 (기준선에만 있음 — 증강·아이템이 사라진 자리)", sum.removed, 60);
  return lines.join("\n");
}

const load = () => require("./exp_env").patchData(JSON.parse(fs.readFileSync(path.join(WEB, "data.json"), "utf8")));  // 실험 설정도 반영

if (require.main === module) {
  const t0 = Date.now();
  const now = snapshot(load());
  const ms = Date.now() - t0;
  if (process.argv.includes("--update")) {
    // 맨 처음 기준선(rec_baseline.json)은 그 패치 그대로 둔다. 지금 패치용 파일에 따로 저장한다
    const out = now.version === JSON.parse(fs.existsSync(FILE) ? fs.readFileSync(FILE, "utf8") : "{}").version ? FILE : baseFileFor(now.version);
    fs.writeFileSync(out, JSON.stringify(now, null, 1) + "\n");
    console.log(`기준선 저장: 장면 ${Object.keys(now.scenes).length}개 → ${path.basename(out)} (${ms}ms)`);
  } else if (!fs.existsSync(FILE)) {
    console.log("기준선이 없어요. --update 로 먼저 저장하세요.");
    process.exitCode = 1;
  } else {
    const picked = pickBase(now);
    const base = picked ? picked.base : JSON.parse(fs.readFileSync(FILE, "utf8"));
    if (!picked) console.log(`⚠️ ${whyNoBase(now)}\n(아래는 패치가 다른 기준선과의 비교라 '바뀐 점'에 패치 차이가 섞여 있어요)`);
    const sum = compare(base, now);
    const v = V.validate(base, now, { baseText: picked ? fs.readFileSync(picked.file, "utf8") : null });
    if (process.argv.includes("--json")) console.log(JSON.stringify({ ...sum, validation: v }, null, 1));
    else console.log(V.reportValidation(v) + "\n" + report(sum, base, now) + `\n(계산 ${ms}ms)`);
    if (!v.ok) process.exitCode = 1;
  }
}

module.exports = { snapshot, compare, report, ranking, rankRows, load, REPS, FILE, pickBase, whyNoBase, baseFileFor, validate: V.validate };
