// 점수 공식. 화면(app.js)과 분리해 두어 node 로도 검증할 수 있게 한다.
(function (root) {
  const Stats = typeof module !== "undefined" ? require("./stats.js") : root.Stats;
  const TAG_LABEL = {
    AD: "공격력", AP: "주문력", AS: "공격 속도", CRIT: "치명타", ONHIT: "적중 시 효과",
    LETHAL: "물리 관통", MPEN: "마법 관통", HP: "체력", ARMOR: "방어력", MR: "마법 저항력",
    HEALSHIELD: "회복·보호막", VAMP: "흡혈", HASTE: "스킬 가속", ULT: "궁극기",
    MANA: "마나", MS: "이동 속도", CC: "군중 제어", TRUE: "고정 피해",
  };

  // 역할군별 기본 가중치. 챔피언이 여러 역할이면 큰 값을 쓴다.
  const ROLE_PRESET = {
    Marksman: { AS: 1, CRIT: 0.9, ONHIT: 0.5, LETHAL: 0.4, VAMP: 0.4 },
    Mage: { HASTE: 0.8, MPEN: 0.8, MANA: 0.4, ULT: 0.5 },
    Assassin: { LETHAL: 0.9, HASTE: 0.6, MS: 0.4 },
    Fighter: { HP: 0.6, HASTE: 0.6, VAMP: 0.5, ARMOR: 0.3, MR: 0.3 },
    Tank: { HP: 1, ARMOR: 0.8, MR: 0.8, HASTE: 0.4, CC: 0.6 },
    // HEALSHIELD 는 여기서 뺐다 (v0.1.96 Step 5 P3). 라이엇 Support 태그는 아군 회복·보호막 능력을 보장하지 않는다.
    // 43명 중 13명(니코·레오나·벨코즈·브라움·브랜드·아무무·애쉬·자이라·제라스·탈리야·파이크·피들스틱·하이머딩거)은
    // 아군 지원도 자기 유지력도 0 인데 1.0 을 받고 있었고, 반대로 태그가 없는 쉔·리 신·킨드레드·크산테·누누·케일·
    // 피오라는 실제 아군 지원이 있는데 한 푼도 못 받았다. 이제 healShieldW() 가 실제 스킬 산출량으로 정한다.
    Support: { HASTE: 0.7, MS: 0.3, CC: 0.3 },
  };
  // 회복·보호막 가중치를 챔피언의 실제 능력으로 정한다 (Step 5 P3 §8.2: 역할군 공통값이 실제 특성을 덮어쓰지 않게).
  // 아군 몫은 엔진이 스킬에서 뽑은 support(아군 회복+보호막+강화), 자기 몫은 selfHealAll+selfShieldAll 이다.
  // 둘을 유효 체력으로 나눠 '한타 한 번에 내가 메우는 체력의 비율'로 만든다. 기준점은 아군을 돕는 32명의 중앙값
  // 0.065 — 평범한 아군 지원 챔피언이 예전 ROLE_PRESET 값 1.0 을 그대로 받도록 맞춘 값이라 새 상수를 만들지 않았다.
  // HEALSHIELD 는 '아군 지원 지표(support)의 가중치'다 (아래 conceptMetricWeights: support = iw.HEALSHIELD).
  // 그래서 여기에 자기 유지력을 섞으면 안 된다. 아군 지원이 0 인 챔피언에게 이 값을 올리면 늘 0 인 지표에
  // 가중치를 버려 나머지 지표가 희석되고, 실제로 암살자들의 1순위가 뒤집혔다 (카직스: 월식 3.38 → 3.27,
  // 칠흑 3.07 → 3.30 — 두 아이템 다 회복·보호막 태그가 없는데도 바뀌었다).
  // 자기 회복·보호막은 이미 유효 체력과 전투 가치에 들어가 있고 VAMP·HP·traits 가 따로 본다. 건드리지 않는다.
  // 기준점 0.065 = 아군을 돕는 32명의 (아군 지원량 ÷ 유효 체력) 중앙값. 천장 1.0 = 예전 ROLE_PRESET.Support 값.
  // 둘 다 이 엔진에 이미 있던 값에서 가져왔다 (새 상수를 만들지 않았다).
  const HS_MEDIAN = 0.065;
  const _hsMemo = new Map();
  // 두 가지를 갈라 돌려준다 (v0.1.96 Step 5 잔여):
  //   sup   아군 지원 지표(support)의 가중치 — 아군에게 준 회복·보호막·보호·아군이 더 넣은 피해 전부
  //   hs    회복·보호막 효과 증가(HSP·보호막 증가%) 아이템의 가치 — 그 아이템이 실제로 키워 주는 몫만
  // 예전에는 하나였다. 그래서 저항 감소로 아군 피해만 올려 주는 챔피언도 '회복·보호막 효과' 아이템이
  // 좋아 보였고, 무적 궁극기(타릭·케일)도 같은 값을 받았다. 무적과 아군 피해는 HSP 로 커지지 않는다.
  function allyW(champ) {
    const zero = { sup: 0, hs: 0 };
    if (!champ || !champ.spells || typeof Stats === "undefined" || !Stats.evaluate) return zero;
    if (_hsMemo.has(champ.id)) return _hsMemo.get(champ.id);
    let v = zero;
    try {
      const m = Stats.evaluate(champ, 18, [], [], { aram: true }).m;
      const ehp = m.ehp || 1;
      v = { sup: Math.min(1, (m.support || 0) / ehp / HS_MEDIAN),
            hs: Math.min(1, ((m.shield || 0) + (m.heal || 0)) / ehp / HS_MEDIAN) };
    } catch { v = zero; }
    _hsMemo.set(champ.id, v);
    return v;
  }
  function healShieldW(champ) { return allyW(champ).hs; }
  const BASELINE = { HASTE: 0.3, ULT: 0.3, MS: 0.2, TRUE: 0.3 };
  const TRAIT_BOOST = 0.4; // 스킬 특성 강도가 가중치에 더해지는 비율
  const RARITY_BONUS = { 0: 0, 1: 0.1, 2: 0.2 };
  const UNCLASSIFIED_SCORE = 0.25; // 효과 태그를 못 뽑은 증강의 기본 점수
  const GENERIC_SCORE = 0.6; // 골드·모루·전환 같은 범용 증강
  const SYNERGY = 0.4; // 이미 고른 증강과 태그가 겹칠 때 가산 비율
  const ITEM_SYNERGY = 0.25; // 고른 아이템과 태그가 겹칠 때 가산 비율
  const REQ_BONUS = 0.4; // 증강 조건(돌진 스킬 등)을 챔피언이 충족할 때 가산
  const REQ_PENALTY = 0.3; // 조건을 못 맞추면 곱함
  const RULE_ITEM_SYNERGY = 0.3; // 증강이 원하는 아이템을 이미 골랐을 때 가산
  // 증강 태그 기여를 큰 순서로 감쇠 합산. 설명이 길어 태그가 많은 증강이 무조건 유리해지는 것을 막는다.
  const BREADTH_DECAY = [1, 0.75, 0.55, 0.4, 0.3, 0.2, 0.15, 0.1];

  const SLOTS = 6;
  const ITEM_DECAY = 0.7; // 같은 태그 아이템을 또 고를 때 감쇠
  const MAIN_STAT_DECAY = 0.92; // 공격력·주문력은 계속 쌓는 게 정상이라 감쇠를 약하게
  const MISMATCH = 0.3; // 주 공격 스탯이 반대인 아이템 감점
  const RULE_ITEM_BOOST = 1.5; // 고른 증강이 요구하는 아이템(퀘스트·업그레이드) 가산
  // 라이엇 공식 챔피언별 추천 아이템(champ.officialItems, 칼바람 우선) 가산. 목록으로만 고르게 하지는 않는다 (증강 맞춤이 우리 장점).
  // 묶음 순서: 핵심 → 신발 → 3·4·5번째 → 상황별. 변칙(챔피언 성향을 뒤집는 빌드)에는 넣지 않는다.
  // 세기 3: 공식 핵심을 담는 챔피언 24 → 76 / 108, 겹치는 칸 평균 2.4 → 3.9 / 6 (5 면 4.7 칸으로 거의 목록 복사) — tools/official_check.js.
  // (예전엔 몰빵에도 넣었다: 균형에만 넣으면 몰빵 점검이 98.4 → 94.0%. 2026-11-14 계산 오류를 고친 뒤 몰빵에서 빼는 게 낫게 바뀜 — 아래)
  const OFFICIAL_BOOST = 3;
  // 공식 추천 가산 비중: 균형 1, 증강 몰빵 0, 변칙 0 (2026-11-14 결정, docs/추천엔진_후속분석.md).
  // 몰빵: 공식 추천은 증강 없는 기준이라 몰빵이 증강을 따라가는 걸 막았다 — 증강 효과·전투 가치가 둘 다 나은 빌드를 놓친 장면 693 → 5, 악화 44 → 0.
  // 균형: 빼면 전투 가치 계산의 치우침(전사 풀탱·서포터 딜)이 드러나 유지 (공식 핵심 담기 76 → 12명)
  // 실험 설정 setOfficialScale({augment, balanced}): 컨셉별 공식 가산 배율 (0 = 뺌, 0.5 = 절반)
  const OFFICIAL_DEFAULT = { augment: 0, balanced: 1 };
  const OFFICIAL_SCALE = { ...OFFICIAL_DEFAULT };
  // hasAug: 증강을 실제로 골랐나. 몰빵에서 공식 가산을 빼는 까닭은 '공식 추천이 증강을 따라가는 걸 막는다' 인데,
  // 고른 증강이 없으면 막을 것이 없다. 그때 몰빵은 균형과 똑같이 공식 가산을 받는다 (v0.1.96 Step 4-F).
  // 이 보호가 없으면 증강을 고르기 전 몰빵 칸이 '균형에서 공식 추천만 뺀 빌드'가 되어, 173명 중 82명(47%)의
  // 1순위가 균형과 달라진다 — 근거 없는 차이다. 탭 설명('고른 증강 효과를 극대화')과도 어긋난다.
  const officialK = (c, hasAug = true) => (c.flip ? 0 : c.focus && hasAug ? OFFICIAL_SCALE.augment : OFFICIAL_SCALE.balanced);
  // 증강 몰빵의 전투 가치 하한: 전체 전투 가치가 균형 빌드의 (1 − δ)보다 낮은 조합은 받지 않는다. null = 제한 없음 (δ 결정 전 기본)
  let AUG_DELTA = null;
  const OFFICIAL_RANGE_W = { first: 1, middle: 0.7, last: 0.4 };
  // 공식 칼바람 추천이 없는 챔피언(54명, 원딜 다수): 성향이 비슷한 챔피언 SIMILAR_N 명의 공식 추천을 빌려 SIMILAR_K 배로.
  // 성향 = 역할 · 주 피해 유형 · 평타 비중(18레벨 맨몸, 평타 4초 ÷ (평타 4초 + 스킬 한 바퀴)) · 사거리 · 근접 여부.
  // 채점: 공식 추천이 있는 108명에서 자기 것을 가리고 이 방법만 쓰면 공식 핵심 담기 24 → 57명 (tools/official_check.js --loo)
  const SIMILAR_N = 3;
  let SIMILAR_K = 1;
  // 아이템 점수 = 수치 증가분 × NUM_K + 태그 점수 × TAG_K.
  // 수치: 최종 능력치로 계산한 스킬 콤보·DPS·유효 체력·회복/보호막의 상대 증가율 (18레벨, 칼바람 보정 포함)
  // 태그: 고유 효과·증강 연계처럼 수치로 안 잡히는 부분
  let NUM_K = 4;
  // 실험 전용: 정규화 모드를 바꾸면 수치 몫 전체가 같이 커지거나 작아져서, 수치 : 태그 비율까지 같이 바뀐다.
  // 그 두 가지를 갈라 보려고 수치 세기만 따로 맞춘다 (tools/exp_env.js NUMK=, 기본 4 그대로)
  const setNumK = (v) => { NUM_K = v > 0 ? v : 4; clearMemo(); };
  const LIFT_FROM_CALC = 0.6;
  const AUG_GAIN_MIN = 0.02;  // 증강 몰빵이 균형보다 증강 몫(맨몸 대비 %p)을 이만큼은 늘려야 다른 빌드로 (tools/augment_fit.js NONE 과 같음)  // 계산(계수·발동·변환)으로만 찾은 입력 능력치의 lift 세기 = 설명 키워드 태그 세기 (build_data tag_text)
  const TAG_K = 0.4;
  const METRIC_FLOOR = { combo: 300, dps: 60, ehp: 2000, support: 600, mobility: 380, control: 1.5 };
  // 지표 기준값: 맨몸 지표(최소 METRIC_FLOOR). 지표 상대 증가율의 분모. 엔진·화면 이유 문장·점검 도구(augment_fit·item_audit·augment_classify)가 모두 이 함수를 쓴다.
  //   NORM_MODE "sharedAlly"(기본, v0.1.93 P2) 아군을 돕는 챔피언(allysupport)은 한타 피해와 지원을 같은 분모(맨몸 한타 피해 + 맨몸 지원)로.
  //               근거: P1부터 두 지표가 같은 단위(적 체력 1 = 아군 체력 1)인데 분모가 따로라, 맨몸 한타 피해가 작은 회복형 서포터는
  //               같은 체력 1을 공격으로 얻을 때 3~4배 높게 쳤다 (잔나 균형 빌드 가치의 공격 몫 76%). docs/v0.1.93_P2_분석.md
  //             "own"    지표마다 자기 맨몸 값 (v0.1.92까지, 비교 기준선 A: tests/data/p2/)
  //             "shared" 같은 분모를 모든 챔피언에 (자기 보호막이 큰 전사까지 바뀌어 쓰지 않음, 실험용)
  //             "median" 전 챔피언 균형 빌드 지표 중앙값을 모든 챔피언·모든 지표의 분모로 (v0.1.93 P3-F 대안 B, 실험 전용).
  //                      근거: 지표마다 '맨몸 대비 비율'의 척도가 달라 (기동력 1.05 고정 · 초당 피해 최대 24배)
  //                      가중치 합이 1인데도 가중치가 뜻대로 동작하지 않았다. docs/v0.1.93_P3F_목적함수_원인조사.md 6절
  //                      표는 tools/norm_median.js 가 지금 기본값으로 한 번 재서 만든다 (되먹임을 끊으려고 한 번만)
  let NORM_MODE = "sharedAlly";
  let NORM_MEDIAN = null;
  let NORM_SCALE = null;
  const setNormMedian = (t) => { NORM_MEDIAN = t ? { ...t } : null; clearMemo(); };
  const setNormScale = (t) => { NORM_SCALE = t ? { ...t } : null; clearMemo(); };
  function normOf(m0, champ) {
    const n = {};
    for (const k of Object.keys(METRIC_FLOOR)) n[k] = Math.max(m0[k] || 0, METRIC_FLOOR[k]);
    if (NORM_MODE === "median" && NORM_MEDIAN) {
      for (const k of Object.keys(METRIC_FLOOR)) n[k] = NORM_MEDIAN[k] || METRIC_FLOOR[k];
      return n;
    }
    // "scaled" (대안 B′): 챔피언마다 자기 맨몸으로 나누는 건 그대로 두고(sharedAlly), 지표마다 '보통 빌드의 비율'로 한 번 더 나눠
    // 척도만 맞춘다. 대안 B 에서 분모를 전 챔피언 공통으로 바꾼 탓에 생긴 쏠림(전사·암살자가 풀탱이 됨)을 빼고 척도만 고치는 변형
    if (NORM_MODE === "scaled" && NORM_SCALE) {
      const ally = champ && (champ.features || []).includes("allysupport");
      if (ally) n.combo = n.support = Math.max((m0.combo || 0) + (m0.support || 0), METRIC_FLOOR.combo);
      for (const k of Object.keys(METRIC_FLOOR)) n[k] *= NORM_SCALE[k] || 1;
      return n;
    }
    const ally = champ && (champ.features || []).includes("allysupport");
    if (NORM_MODE === "shared" || (NORM_MODE === "sharedAlly" && ally)) n.combo = n.support = Math.max((m0.combo || 0) + (m0.support || 0), METRIC_FLOOR.combo);
    return n;
  }

  // 빌드 컨셉: 챔피언 가중치와 증강 태그를 섞는 비율
  const CONCEPTS = [
    { key: "augment", label: "증강 몰빵", desc: "고른 증강 효과를 극대화", champ: 0.35, aug: 1.2, mismatch: true, focus: 1 },
    { key: "balanced", label: "균형", desc: "증강과 챔피언 성향을 절반씩", champ: 1, aug: 0.7, mismatch: true },
    { key: "twist", label: "변칙", desc: "챔피언 성향을 뒤집고 증강에 맞춤 (AP 마스터 이, 탱커 징크스 같은)", champ: 0.5, aug: 1, flip: true, mismatch: false },
  ];

  const round = (v) => Math.round(v * 20) / 20;

  // 균형 빌드: 증강을 골라도 챔피언 본래 코어(증강 없는 균형 빌드의 전설 아이템)를 지키고, 코어 밖 '반대 유형' 아이템은 OFF_SLOTS 칸까지만
  // (같은 유형의 증강용 아이템은 제한 없음, 2026-11-12 증강 중심 재검토).
  // 통째로 바꾸는 건 증강 몰빵의 몫. 혼합형(케일·카이사처럼 원딜+메이지, 피해 유형 혼합)은 섞는 빌드가 실제로 통계 상위라 한 칸 더.
  // 근거: docs/균형빌드_조사.md (2026-11-12, 반대 성향 증강을 골라도 본래 코어를 유지하는 게 일반적)
  const OFF_SLOTS = 2;
  const isHybrid = (champ) => champ.damageType === "mixed" || (champ.tags.includes("Marksman") && champ.tags.includes("Mage"));
  const offSlots = (champ) => (champ && isHybrid(champ) ? OFF_SLOTS + 1 : OFF_SLOTS);

  function profile(champ, tags) {
    const w = Object.fromEntries(tags.map((t) => [t, 0]));
    const { attack, magic, defense } = champ.info;
    const infoAd = attack + magic > 0 ? attack / (attack + magic) : 0.5;
    // 스킬의 실제 피해 유형 비율이 있으면 라이엇 성향 점수와 반반 섞는다
    // 단 라이엇 주 피해 유형(damageType)과 스킬 비율이 반대면(물리인데 마법 비율 0.5 초과: 바루스·이즈리얼·잭스 등 8명) 섞지 않는다.
    // 스킬 비율은 주문력 계수가 붙은 스킬을 마법으로 세서 커진다. 라이엇 칼바람 추천도 바루스는 전부 물리 아이템
    const against = (champ.damageType === "physical" && champ.magicShare > 0.5) || (champ.damageType === "magic" && champ.magicShare < 0.5);
    const ad = champ.magicShare == null || against ? infoAd : 0.5 * infoAd + 0.5 * (1 - champ.magicShare);
    w.AD = ad;
    w.AP = 1 - ad;
    for (const [t, v] of Object.entries(BASELINE)) w[t] = Math.max(w[t], v);
    for (const role of champ.tags) {
      for (const [t, v] of Object.entries(ROLE_PRESET[role] || {})) w[t] = Math.max(w[t], v);
    }
    // 역할군이 아니라 실제 스킬이 정하는 회복·보호막 가중치. 아래 traits 가 여기에 더 얹힌다
    const aw = allyW(champ);
    w.HEALSHIELD = Math.max(w.HEALSHIELD, aw.hs);
    // 아군 지원 지표의 가중치는 따로 둔다 — 회복·보호막 효과(%) 아이템이 못 키우는 몫(무적·아군 피해)도
    // 아군에게는 똑같이 값이 있어서, 지표 가중치에서까지 빼면 그 챔피언의 지원이 통째로 사라진다
    w.ALLYSUP = Math.max(w.ALLYSUP || 0, aw.sup, w.HEALSHIELD);
    // 이 챔피언이 아군에게 회복·보호막을 실제로 주는가. 회복·보호막 효과(%)가 아군 지원을 키우는 것은
    // 그런 챔피언뿐이라, 아래 metricWeights 가 이 표시를 보고 둘을 잇는다
    w._allyHS = aw.hs > 0 ? 1 : 0;
    w.CRIT *= 0.3 + 0.7 * ad;
    w.AS *= 0.3 + 0.7 * ad;
    w.LETHAL *= 0.3 + 0.7 * ad;
    w.MPEN *= 0.3 + 0.7 * (1 - ad);
    w.HP += defense / 20;
    w.ARMOR += defense / 25;
    w.MR += defense / 25;
    // 공격 속도가 고정인 챔피언(진): 추가 공격 속도는 공격력으로 조금(1%당 0.3%)만 바뀌고 공격 횟수는 늘지 않는다
    // → 공격 속도·적중 시 효과 비중을 낮추고 물리 관통을 올린다 (2026-10-18 진 판: 판 내내 윤 탈·루난·유령 무희를 권했다)
    if (champ.asFixed) { w.AS *= 0.3; w.ONHIT *= 0.3; w.LETHAL = Math.max(w.LETHAL, 0.7); }
    for (const [t, v] of Object.entries((TRAIT_OVERRIDE && TRAIT_OVERRIDE[champ.id]) || champ.traits || {})) if (t in w) w[t] += TRAIT_BOOST * v;
    if (champ.partype !== "마나") w.MANA = 0;
    for (const t of tags) w[t] = Math.min(1.5, round(w[t]));
    // ALLYSUP 는 태그가 아니라 지표 가중치라 위 반올림·상한 줄이 건드리지 않는다. 여기서 같은 손질을 한다.
    // 특성(traits)이 회복·보호막 가중치를 올렸으면 그만큼은 아군 지원 지표에도 실린다 — 회복·보호막을
    // 잘 주는 챔피언은 아군 지원 자체도 잘한다는 뜻이라서, 둘이 어긋나지 않게 아래를 바닥으로 둔다
    w.ALLYSUP = Math.min(1.5, round(Math.max(w.ALLYSUP || 0, w.HEALSHIELD || 0)));
    return w;
  }

  const ruleOf = (rules, aug) => (rules && rules.augments && rules.augments[aug.id]) || {};

  // 고른 증강이 챔피언 특징을 바꾸는 경우(검을 뽑아라: 원거리 → 근접)를 반영한 챔피언
  function withChosenFeatures(champ, chosen, rules) {
    if (!champ) return champ;
    let f = [...(champ.features || [])];
    let changed = false;
    for (const a of chosen) {
      const sf = ruleOf(rules, a).setsFeatures;
      if (!sf) continue;
      f = f.filter((x) => !(sf.remove || []).includes(x)).concat(sf.add || []);
      changed = true;
    }
    return changed ? { ...champ, features: [...new Set(f)], melee: f.includes("melee") } : champ;
  }
  // 규칙에 tags 가 있으면 자동 분류 대신 그것을 쓴다
  const effTags = (rules, aug) => ruleOf(rules, aug).tags || aug.tags;

  function maxTags(list) {
    const s = {};
    for (const tags of list) for (const [t, v] of Object.entries(tags)) s[t] = Math.max(s[t] || 0, v);
    return s;
  }

  // 아이템 태그 중 0.5 이상만 '그 아이템의 성격'으로 본다
  function strongTags(tags) {
    return Object.fromEntries(Object.entries(tags).filter(([, v]) => v >= 0.5));
  }

  function scoreAugment(aug, w, chosen, chosenItems = [], champ = null, rules = null, itemPool = null) {
    const rule = ruleOf(rules, aug);
    const parts = [];
    let score = RARITY_BONUS[aug.rarity] || 0;
    const info = { note: rule.note || "", req: null };
    if (rule.generic) {
      return { score: score + GENERIC_SCORE, parts, generic: true, ...info };
    }
    const tags = effTags(rules, aug);
    const entries = Object.entries(tags);
    if (!entries.length) {
      return { score: score + UNCLASSIFIED_SCORE, parts, unclassified: true, ...info };
    }
    const sel = maxTags(chosen.map((a) => effTags(rules, a)));
    const selItem = maxTags(chosenItems.map((i) => strongTags(i.tags)));
    for (const [t, s] of entries) {
      const base = (w[t] || 0) * s;
      const syn = (sel[t] ? SYNERGY * base : 0) + (selItem[t] ? ITEM_SYNERGY * base : 0);
      if (base + syn > 0) parts.push({ tag: t, value: base + syn, synergy: syn > 0 });
    }
    parts.sort((a, b) => b.value - a.value);
    parts.forEach((p, i) => {
      p.value *= BREADTH_DECAY[Math.min(i, BREADTH_DECAY.length - 1)];
      score += p.value;
    });
    // 조건: 위키에 적용 스킬 목록(eligible)이 있으면 그 챔피언만, 없으면 rules.json 의 스킬 특징
    if (champ && (aug.eligible || rule.requires)) {
      const met = aug.eligible ? aug.eligible.includes(champ.id) : (champ.features || []).includes(rule.requires);
      info.req = { feature: aug.eligible ? "eligible" : rule.requires, met };
      score = met ? score + REQ_BONUS : score * REQ_PENALTY;
    }
    // 평소 쓰는 유형과 다른 아이템을 모두 요구하는 퀘스트(메이지 + 궁극의 히드라): 완료할 수 있는 증강이라 등급·점수는 그대로 두고
    // '변칙 퀘스트' 안내만 붙인다. 발동 불가(req)와 활용이 어려움(hint)을 구분한다 (2026-11-12 증강 중심 원칙 2·3).
    // 예전엔 조건 없음으로 D 를 강제해서 126개 조합(원래 S~C)이 역할만 보고 D 가 됐다. 혼합형은 안내도 붙이지 않는다
    if (champ && itemPool && !info.req && rule.itemsAll && rule.items && !isHybrid(champ)) {
      const off = offTypeFilter(champ, augContext(chosen, rules, champ), CONCEPTS[1], null, chosenItems);
      const need = itemPool.filter((i) => rule.items.includes(i.name));
      if (off && need.length && need.filter(off).length * 2 > need.length) info.hint = { kind: "offTypeQuest", items: rule.items };
    }
    if (rule.items && chosenItems.some((i) => rule.items.includes(i.name))) {
      score += RULE_ITEM_SYNERGY;
      info.itemMatch = true;
    }
    return { score, parts, unclassified: false, ...info };
  }

  // itemPool: 전체 아이템 (퀘스트 요구 아이템이 챔피언에게 맞는 유형인지 볼 때)
  function rankAugments(augs, w, chosen, chosenItems = [], champ = null, rules = null, itemPool = null) {
    champ = withChosenFeatures(champ, chosen, rules);
    const chosenIds = new Set(chosen.map((a) => a.id));
    return augs
      .filter((a) => !chosenIds.has(a.id))
      .map((a) => ({ aug: a, ...scoreAugment(a, w, chosen, chosenItems, champ, rules, itemPool) }))
      .sort((a, b) => b.score - a.score);
  }

  // 고른 증강에서 빌드에 필요한 정보(태그·환산·무시 태그·요구 아이템)를 모은다
  // champ 를 주면 조건을 못 맞추는 증강(근접 + 조준경 부착 등)은 빌드 방향에도 넣지 않는다: 효과 계산(augStatsOf)에서
  // 이미 빼는데 아이템 방향은 따라가서, 근접이 사거리 증강을 고르면 윤 탈·루난으로 기울었다 (2026-11-12 점검)
  function augContext(chosen, rules, champ = null) {
    const tags = {}, src = {}, convert = {}, zero = new Set(), wanted = {}, must = [], mustAll = new Set(), lift = {}, liftSrc = {}, liftBy = {};
    const c = champ && withChosenFeatures(champ, chosen, rules);
    for (const a of chosen) {
      const rule = ruleOf(rules, a);
      if (c && (a.eligible ? !a.eligible.includes(c.id) : rule.requires && !(c.features || []).includes(rule.requires))) continue;
      const et = effTags(rules, a);
      for (const [t, v] of Object.entries(et)) {
        if (v > (tags[t] || 0)) tags[t] = v;
        (src[t] = src[t] || []).push(a.name);
      }
      // 빌드가 따라갈 태그(lift): 증강이 그 능력치 아이템의 가치를 올릴 때만 (계수·배율이 붙거나, 숫자 없이 효과 종류만 있는 증강).
      // 효과 종류 태그를 그대로 따르면 '부식'(적 방어력 감소)에 방어력 아이템, '사악한 정신'(주문력 +80)에 징크스 주문력 아이템이 들어갔다
      // (2026-10-15 추천 품질 점검). 숫자가 있는 증강의 나머지 효과는 수치 계산이 맡는다
      const scales = scaleTags(a, rule);
      // _dmg: 피해 계산에 실제로 쓰이는 능력치 (반대 유형 차단을 풀 근거). rule.lift 로 직접 정한 증강은 그 태그를 근거로 본다
      const dmg = rule.lift ? new Set(Object.keys(rule.lift)) : scaleTags(a, rule, true);
      const mine = (liftBy[a.name] = liftBy[a.name] || { _scales: scales, _dmg: dmg, _convert: Object.values(rule.convert || {}) });
      const up = (t, v) => { lift[t] = Math.max(lift[t] || 0, v); (liftSrc[t] = liftSrc[t] || []).push(a.name); mine[t] = Math.max(mine[t] || 0, v); };
      // rule.lift: 빌드가 따라갈 태그를 직접 정한 증강 ({}면 아이템으로 안 커짐: 티아라 매혹, 눈덩이 가속 …)
      if (rule.lift) for (const [t, v] of Object.entries(rule.lift)) up(t, v);
      else {
        for (const [t, v] of Object.entries(et)) if (scales === null || scales.has(t)) up(t, v);
        // 효과 태그엔 없지만 계산상 증강을 키우는 입력 능력치는 설명 키워드 태그와 같은 세기(0.6)로 (2026-11-14 P2)
        if (scales) for (const t of scales) if (!(t in et)) up(t, LIFT_FROM_CALC);
      }
      for (const to of Object.values(rule.convert || {})) up(to, 1);
      Object.assign(convert, rule.convert || {});
      for (const t of rule.zero || []) zero.add(t);
      for (const n of rule.items || []) (wanted[n] = wanted[n] || []).push(a.name);
      // itemsAll: 퀘스트가 아이템을 모두 요구 (궁극의 히드라 = 히드라 3종). 아니면 그중 하나 (광휘의 검 업그레이드)
      if ((rule.items || []).length) {
        if (rule.itemsAll) for (const n of rule.items) { must.push([n]); mustAll.add(n); }
        else must.push(rule.items);
      }
    }
    return { tags, src, convert, zero, wanted, must, mustAll, lift, liftSrc, liftBy };
  }
  // 증강이 '키우는' 능력치: 효과 계수(주문력 300% 보호막 → 주문력)·배율(체력 +35% → 체력). 고정 수치(주문력 +80)는 아이템 가치를 안 올린다
  // 숫자가 하나도 없는 증강은 null (효과 종류만 믿는다)
  // 효과 계수(자기 능력치) → 그 능력치 아이템. 대상 체력 비례(TGT_*)는 자기 아이템과 연결하지 않는다
  const RATIO_TAG = { AP: ["AP"], AD: ["AD"], bonusAD: ["AD"], HP: ["HP"], bonusHP: ["HP"], ARMOR: ["ARMOR"], bonusARMOR: ["ARMOR"], MR: ["MR"], bonusMR: ["MR"],
    MANA: ["MANA"], bonusMANA: ["MANA"], AS: ["AS"], bonusAS: ["AS"], CRIT: ["CRIT"], MS: ["MS"], bonusMS: ["MS"], LETHALITY: ["LETHAL"], HSP: ["HEALSHIELD"] };
  const MULT_TAG = { APmult: ["AP"], ADmult: ["AD"], HPmult: ["HP"], ASmult: ["AS"], adaptiveMult: ["AD", "AP"], ehpMult: ["HP", "ARMOR", "MR"], shieldMult: ["HEALSHIELD"], HSP: ["HEALSHIELD"],
    // 변환·배수 키의 입력 능력치 (2026-11-14 P2: 유레카·치명적 리듬·간지럼 괴물 등 lift 가 비어 몰빵이 증강을 못 따라갔다)
    APtoHASTE: ["AP"], APtoCRIT: ["AP"], APtoBonusAD: ["AP"], bonusADtoAP: ["AD"], bonusADmult: ["AD"], bonusHPtoAP: ["HP"], bonusHPtoLETHALITY: ["HP"],
    HASTEtoMS: ["HASTE"], HASTEtoDmg: ["HASTE"], itemADtoAS: ["AD"], itemMANAtoAP: ["MANA"], bonusMANAtoAP: ["MANA"], manaToHP: ["MANA"],
    AStoCRITDMG: ["AS"], AStoHASTE: ["AS"], critStackAS: ["CRIT"], onhitOnCrit: ["CRIT", "ONHIT"], effectCritDmg: ["CRIT"], skillCritDmg: ["CRIT"], ultCritDmg: ["CRIT"] };
  // 발동 방식 → 발동을 늘리는 능력치: 평타 발동은 공격 속도·적중, 스킬 발동은 스킬 가속, 치명타 확률 발동은 치명타
  const TRIGGER_TAG = { onhit: ["AS", "ONHIT"], attacks: ["AS", "ONHIT"], onattack: ["AS"], cast: ["HASTE"], boundCast: ["HASTE"] };
  // 치명타가 '스킬·아이템 효과'에 붙는 증강 (보석 건틀릿·보석 팔찌·취약). 치명타 아이템을 원하는 건 평타 증강과 같지만(CRIT 유지),
  // 그 치명타가 터지는 곳은 평타가 아니라 스킬이다. 2026-11-24 B1: 같은 CRIT 태그로 묶여 지표 가중치가 통째로 평타(dps) 칸으로 갔다
  const SKILL_CRIT_KEYS = ["skillCritDmg", "effectCritDmg", "ultCritDmg"];
  const ATTACK_TRIGGER = new Set(["onhit", "attacks", "onattack"]);
  const CRIT_SKILL = "CRITSKILL";  // 아이템 태그가 아니다: metricWeights 가 치명타 몫을 어느 칸에 넣을지 고를 때만 쓴다
  const treeKeys = (n, out = new Set()) => {
    if (Array.isArray(n)) { for (const x of n) treeKeys(x, out); return out; }
    if (n && typeof n === "object") { for (const k of Object.keys(n.r || {})) out.add(k); for (const x of n.a || []) treeKeys(x, out); }
    return out;
  };
  // dmgOnly: 피해 쪽 계산에 쓰이는 능력치만 (회복·보호막 계수는 뺀다).
  // 2026-11-24 B2: '전술적 대비'(사망 시 보호막 = 주문력 300%)의 주문력이 징크스의 반대 유형 차단을 통째로 껐다.
  // 보호막이 커지는 건 맞지만 그건 빌드 유형을 바꿀 근거가 아니다 — 피해 계수에 들어갈 때만 반대 유형을 연다
  function scaleTags(a, rule, dmgOnly = false) {
    const st = rule.statsResolved;
    if (!(a.effects && a.effects.length) && !st) return null;
    const out = new Set();
    for (const e of a.effects || []) {
      const heal = e.kind === "heal" || e.kind === "shield";
      if (!(dmgOnly && heal)) for (const k of [...Object.keys(e.ratios || {}), ...treeKeys(e.tree || [])]) for (const t of RATIO_TAG[k] || []) out.add(t);
      if (!heal) for (const t of TRIGGER_TAG[(e.trigger || {}).type] || []) out.add(t);
      else if (!dmgOnly) out.add("HEALSHIELD");  // 회복·보호막 효과는 회복·보호막 효과(%) 아이템으로 커진다
      if (e.chance === "CRIT" || e.countCrit) {
        out.add("CRIT");
        // 평타로 발동하는 효과가 아니면 그 치명타는 스킬·효과 쪽에서 터진다 (쌍둥이 불꽃: 스킬 피해 시 투사체)
        if (!ATTACK_TRIGGER.has((e.trigger || {}).type)) out.add(CRIT_SKILL);
      }
    }
    for (const k of Object.keys(st || {})) for (const t of MULT_TAG[k] || []) out.add(t);
    for (const k of SKILL_CRIT_KEYS) if (st && k in st) out.add(CRIT_SKILL);
    return out;
  }

  function flipWeights(w) {
    const f = { ...w };
    [f.AD, f.AP] = [w.AP, w.AD];
    [f.LETHAL, f.MPEN] = [w.MPEN, w.LETHAL];
    // 딜러는 탱커 쪽으로, 탱커는 딜러 쪽으로
    const tanky = (w.HP + w.ARMOR + w.MR) / 3;
    const dps = (w.AS + w.CRIT) / 2;
    f.HP = f.ARMOR = f.MR = Math.max(0.2, dps);
    f.AS = f.CRIT = Math.max(0.1, tanky * 0.6);
    return f;
  }

  // 변칙을 받쳐 주는 증강: 챔피언 성향을 뒤집었을 때 커지는 쪽(징크스면 체력·방어·주문력)을 고른 증강이 키우는가.
  // 성향만 뒤집은 빌드는 재미를 보장하지 않는다 (원딜에 탱커 아이템). 증강 때문에 플레이가 바뀔 때가 진짜 변칙 (2026-10-15 검토)
  // s: 0(받쳐 주는 증강 없음) ~ 1. 환산 증강(공격력→주문력 등)이 뒤집힌 쪽으로 바꾸면 1
  const TWIST_TAGS = ["AD", "AP", "LETHAL", "MPEN", "HP", "ARMOR", "MR", "AS", "CRIT"];
  const TWIST_FOCUS = 2; // 변칙: 받쳐 주는 증강이 보태는 가치를 키우는 비율
  const TWIST_GAP = 0.3; // 뒤집었을 때 이만큼 커지는 태그가 '반대쪽'
  function twistSupport(w, ctx) {
    const f = flipWeights(w);
    const opp = TWIST_TAGS.filter((t) => (f[t] || 0) - (w[t] || 0) >= TWIST_GAP);
    let s = 0;
    const by = new Set();
    // 원래 쪽(제드면 공격력)도 같이 키우는 증강(적응형: 공격력·주문력 둘 다 계수)은 뒤집을 이유가 없다 → 반대쪽만 키우는 증강만
    const own = TWIST_TAGS.filter((t) => !opp.includes(t) && (w[t] || 0) >= 0.5);
    // 숫자 없이 효과 종류만 있는 증강은 변칙 근거로 쓰지 않는다 (메아리 시전 '주문력' 태그로 제드가 뒤집혔다: 숫자로 확인되는 것만)
    for (const [name, lifted] of Object.entries(ctx.liftBy || {})) {
      const sc = lifted._convert.length ? new Set(lifted._convert) : lifted._scales;
      if (!sc || own.some((t) => sc.has(t))) continue;
      for (const t of opp) if (lifted[t] && sc.has(t)) { s = Math.max(s, lifted[t]); by.add(name); }
    }
    return { s: Math.min(1, s), by: [...by], opp };
  }
  // 받쳐 주는 증강이 있으면 그만큼만 뒤집는다 (0.5~1). 없으면 성향만 뒤집은 '실험' 빌드 (화면에서 그렇게 알린다)
  const twistK = (sup) => (sup.s > 0 ? 0.5 + 0.5 * sup.s : 1);
  const lerp = (a, b, k) => {
    const out = {};
    for (const t of new Set([...Object.keys(a), ...Object.keys(b)])) out[t] = (a[t] || 0) * (1 - k) + (b[t] || 0) * k;
    return out;
  };

  function conceptWeights(w, ctx, concept) {
    const base = concept.flip ? lerp(w, flipWeights(w), twistK(twistSupport(w, ctx))) : w;
    const lift = ctx.lift || ctx.tags;
    const hasAug = Object.keys(lift).length > 0;  // 빌드가 따라갈 태그가 없는 증강이면 챔피언 성향 그대로
    const champK = hasAug ? concept.champ : 1;
    const out = {};
    for (const t of Object.keys(w)) out[t] = (base[t] || 0) * champK + (lift[t] || 0) * concept.aug;
    for (const t of ctx.zero) out[t] = 0;
    // 증강이 올린 치명타 중 '스킬·효과에 붙는' 몫 (챔피언 본래 치명타 성향은 여기 안 들어간다 → 평타 칸에 그대로 남는다)
    if (lift[CRIT_SKILL]) out[CRIT_SKILL] = Math.min(lift[CRIT_SKILL], lift.CRIT || 0) * concept.aug;
    if (ctx.zero.has && ctx.zero.has("CRIT")) out[CRIT_SKILL] = 0;
    return out;
  }

  // 주 피해 유형 (라이엇 게임 데이터 tacticalInfo.damageType): 물리 챔피언 기본 빌드에 AP 아이템, 마법 챔피언에 AD·치명타를 넣지 않는다.
  // 스킬 계수만으로 계산하면 이렐리아(E·R 이 주문력 계수)가 라바돈·리치베인으로 쏠렸다 (2026-10-14 실제 게임에선 징수의 총).
  // 막지 않는 경우: 변칙(일부러 반대로), 환산 증강(공격력→주문력 등), 고른 증강이 반대 유형을 키울 때 (증강 따라 변신이 재미)
  const OFF_TYPE = {
    physical: { off: ["AP", "MPEN"], own: ["AD", "CRIT", "LETHAL"] },
    magic: { off: ["AD", "CRIT", "LETHAL"], own: ["AP", "MPEN"] },
  };
  // 치명타 아이템은 원거리 딜러·원거리 물리 챔피언·치명타 특성이 있는 챔피언(야스오·요네·트린다미어)만.
  // 다리우스·트런들·볼리베어 같은 전사 기본 빌드에 윤 탈 야생화살이 들어가던 것을 막는다
  // 치명타가 능력치 줄에만 있고 태그엔 없는 아이템이 있다 (윤 탈 야생화살: 치명타 0 에서 기본 지속 효과로 쌓임)
  const critTags = (item, convert = {}) => {
    const t = convertTags(item.tags || {}, convert);
    const st = item.stats || {};
    if (Array.isArray(st) ? st.includes("CRIT") : "CRIT" in st) t.CRIT = Math.max(t.CRIT || 0, 1);
    return t;
  };
  const critUser = (champ) => champ.tags.includes("Marksman") || !champ.melee || ((champ.traits || {}).CRIT || 0) > 0;
  // 라이엇 칼바람 공식 추천(상황별 묶음 제외)의 절반 이상이 반대 유형이면 그 챔피언은 막지 않는다:
  // 케일(마법)은 크라켄·몰락한 왕의 검·구인수, 카이사(물리)는 주문력 아이템 위주인데 반대 유형이라 맨 뒤로 밀렸다
  const officialAgainst = (champ, rule, pool) => {
    const o = champ.officialItems;
    if (!o || !o.ranges || o.ranges.length < 2) return false;
    const ids = [...new Set(o.ranges.slice(0, -1).flat())];
    const isOff = (t) => rule.off.some((k) => (t[k] || 0) >= 0.5) && !rule.own.some((k) => (t[k] || 0) >= 0.5);
    const items = ids.map((id) => (pool || []).find((i) => i.id === id)).filter((i) => i && i.kind === "legendary");
    return items.length > 0 && items.filter((i) => isOff(critTags(i))).length * 2 >= items.length;
  };
  // 살 수 없는 아이템: 게임 데이터 구매 제한 (루난의 허리케인 = 원거리만). 변칙 빌드에도 넣지 않는다
  const cantBuy = (champ, item) => Boolean(champ && item && (item.only === "ranged" ? champ.melee : item.only === "melee" ? !champ.melee : false));
  const buyable = (champ) => (champ ? (item) => cantBuy(champ, item) : null);
  function offTypeFilter(champ, ctx, concept, pool = null, fixed = []) {
    if (!champ) return null;
    if (concept && concept.flip) return buyable(champ);
    const rule = OFF_TYPE[champ.damageType];
    const lift = ctx.lift || ctx.tags;
    const conv = ctx.convert || {};
    // 치명타 아이템은 공격력이 같이 붙어 있어도 뺀다 (치명타를 못 살리는 물리·혼합 챔피언).
    // 주문력 증강을 골랐다고·피해 유형이 혼합이라고 이 막기가 꺼지지 않게 따로 본다 (2026-11-12 점검: 잭스·우디르에 윤 탈·루난)
    const noCrit = champ.damageType !== "magic" && !critUser(champ) && !((lift.CRIT || 0) >= 0.5);
    let typeOff = null, bootsOff = null;
    if (rule) {
      const isOffItem = (t) => rule.off.some((k) => (t[k] || 0) >= 0.5) && !rule.own.some((k) => (t[k] || 0) >= 0.5);
      const isOwnItem = (t) => rule.own.some((k) => (t[k] || 0) >= 0.5);
      // 이미 산 전설 아이템이 내 유형뿐이면 그 방향으로 간다: 공식 추천이 반대 유형이어도 섞지 않는다
      // (2026-11-11 카이사: 삼위일체·윤 탈을 산 뒤 공식 칼바람 추천(AP) 때문에 리안드리를 '다음 구매' 1순위로 섞었다)
      const bought = (fixed || []).filter((i) => i && i.kind === "legendary").map((i) => critTags(i, conv));
      const committed = bought.some(isOwnItem) && !bought.some(isOffItem);
      // 고른 증강이 반대 유형을 키우면 막지 않는다. 내 유형도 똑같이 키우는 증강(불을 밝혀: 공격력·주문력)은 반대로 가는 증강이 아니다
      const liftOf = (keys) => Math.max(0, ...keys.map((t) => lift[t] || 0));
      const converts = Object.keys(conv).some((t) => rule.off.includes(conv[t]) || rule.off.includes(t));
      // 2026-11-24 B2: 반대 유형을 여는 근거는 '그 능력치가 증강의 피해 계산에 실제로 쓰일 때'다.
      // 회복·보호막 계수에만 쓰이는 주문력(전술적 대비: 사망 시 보호막)이나 수치 계산이 아예 없는 설명 태그
      // (3연발·주문 분산·다중 공격의 주문력 태그)로는 열지 않는다 — 물리 챔피언 78명 전원의 차단이 통째로 꺼졌다
      const dmgLift = (t) => Object.values(ctx.liftBy || {}).some((l) => (l[t] || 0) >= 0.5 && l._dmg && l._dmg.has(t));
      const opened = rule.off.filter((t) => (lift[t] || 0) >= 0.5 && dmgLift(t));
      const flips = converts || (opened.length > 0 && liftOf(rule.off) > liftOf(rule.own));
      const off = (item) => isOffItem(critTags(item, conv));
      // 연계되는 능력치를 가진 반대 유형 아이템만 연다: 치명타 증강을 고른 마법 챔피언에게 무한의 대검(공격력+치명타)은 막지 않고,
      // 치명타가 없는 공격력 아이템(몰락한 왕의 검)은 계속 뒤로 민다. 유형 환산 증강은 지금처럼 전체 해제
      const offUnlinked = (item) => { const t = critTags(item, conv); return isOffItem(t) && !opened.some((k) => (t[k] || 0) >= 0.5); };
      if (!flips || !converts) {
        const blocked = flips ? offUnlinked : off;
        bootsOff = blocked;  // 신발은 공식 추천이 반대여도 빌드 유형에 맞춘다 (2026-11-12 점검: 원딜 카이사 빌드에 마법사의 신발)
        if (committed || !officialAgainst(champ, rule, pool)) typeOff = blocked;
      }
    }
    // 마법 챔피언에게 공격 속도 신발(광전사의 군화)은 공격 속도·적중 시 효과를 키우는 증강이나 공식 추천이 있을 때만
    // (2026-11-12 점검: 소라카·밀리오 AP 빌드에 광전사의 군화)
    const officialIds = new Set(((champ.officialItems || {}).ranges || []).flat());
    const noAsBoots = champ.damageType === "magic" && !((lift.AS || 0) >= 0.5 || (lift.ONHIT || 0) >= 0.5);
    return (item) => {
      if (cantBuy(champ, item)) return true;
      // 고른 증강이 이름으로 요구·연계하는 아이템은 반대 유형이어도 막지 않는다 (무한의 대검 업그레이드·궁극의 히드라 …).
      // 2026-11-24 B2: 예전엔 그 증강의 '태그'가 반대 유형 전체를 열어 줘서 같이 통과했다. 이제 그 아이템만 통과시킨다
      if ((ctx.wanted || {})[item.name]) return false;
      const t = critTags(item, conv);
      if (noCrit && (t.CRIT || 0) >= 0.5) return true;
      if (item.kind === "boots") {
        if (bootsOff && bootsOff(item)) return true;
        return noAsBoots && (t.AS || 0) >= 0.5 && !officialIds.has(item.id);
      }
      return typeOff ? typeOff(item) : false;
    };
  }

  // 환산 증강(공격력→주문력 등)이 있으면 아이템 태그를 바꿔서 본다
  function convertTags(tags, convert) {
    const out = { ...tags };
    for (const [from, to] of Object.entries(convert)) {
      if (out[from]) {
        out[to] = Math.max(out[to] || 0, out[from]);
        delete out[from];
      }
    }
    return out;
  }

  // 읽기 전용으로 쓰는 곳(점수·덮은 태그 세기)은 환산한 태그와 그 [태그, 값] 목록을 (아이템 태그, 환산) 쌍마다 한 번만 만든다.
  // 결과는 convertTags 와 같다 (2026-11-14 v0.1.92 성능: 빌드 탐색이 계산마다 태그 객체를 새로 복사했다)
  const NO_CONVERT = {};
  const TAG_VIEW = new WeakMap();
  function tagView(tags, convert) {
    tags = tags || NO_CONVERT;
    convert = convert || NO_CONVERT;
    let m = TAG_VIEW.get(tags);
    if (!m) TAG_VIEW.set(tags, (m = new WeakMap()));
    let v = m.get(convert);
    if (!v) { const out = convertTags(tags, convert); m.set(convert, (v = { tags: out, entries: Object.entries(out) })); }
    return v;
  }

  // 실험 설정 (2026-11-15 태그·수치 중복 점검, tools/tag_overlap.js): {아이템 id: Set(태그)} 를 주면 그 태그는 태그 점수에서 뺀다.
  // 기본 null = 지금 그대로. 화면은 바꾸지 않는다 (tools 에서만 setTagSkip)
  let TAG_SKIP = null;
  // 챔피언 특성(traits) 바꿔 끼우기 {챔피언 id: traits}. 기본 null = 데이터 그대로. 실험용 (tools/exp_env.js HS_TRAIT, v0.1.93 P3)
  let TRAIT_OVERRIDE = null;
  const setTraitOverride = (m) => { TRAIT_OVERRIDE = m || null; clearMemo(); };
  const setTagSkip = (m) => { TAG_SKIP = m || null; clearMemo(); };
  const setNormMode = (m) => { NORM_MODE = m || "sharedAlly"; clearMemo(); };  // 실험·비교용 (tools 에서만, NORM=own 이면 기준선 A)
  function scoreItem(item, iw, covered, opts = {}) {
    const ctx = opts.ctx;
    const view = tagView(item.tags, ctx && ctx.convert);
    const tags = view.tags;
    const parts = [];
    let score = 0;
    const skip = TAG_SKIP && TAG_SKIP[item.id];
    for (const [t, s] of view.entries) {
      if (skip && skip.has(t)) continue;
      const rate = t === "AD" || t === "AP" ? MAIN_STAT_DECAY : ITEM_DECAY;
      const decay = Math.pow(rate, (covered && covered[t]) || 0);
      const v = (iw[t] || 0) * Math.min(s, 1.5) * decay;
      if (v > 0) parts.push({ tag: t, value: v });
      score += v;
    }
    parts.sort((a, b) => b.value - a.value);
    const reasons = [];
    if (ctx) {
      if (ctx.wanted[item.name]) {
        score += RULE_ITEM_BOOST;
        reasons.push(`${ctx.wanted[item.name].join("·")} 증강과 연계`);
      }
      for (const p of parts.slice(0, 3)) {
        if (ctx.src[p.tag]) reasons.push(`${ctx.src[p.tag][0]}: ${TAG_LABEL[p.tag]}`);
      }
      // 라이엇 추천은 증강 연계 이유 뒤에 (고른 증강에 맞춘 이유가 먼저 보이게)
      const off = ctx.official && ctx.official[item.id];
      if (off) {
        score += OFFICIAL_BOOST * off;
        reasons.push(ctx.officialLabel);
      }
    }
    let mismatch = false;
    if (opts.mismatch !== false) {
      const offAD = (tags.AD || 0) >= 0.5 && !(tags.AP >= 0.5) && (iw.AD || 0) < 0.3;
      const offAP = (tags.AP || 0) >= 0.5 && !(tags.AD >= 0.5) && (iw.AP || 0) < 0.3;
      if (offAD || offAP) { score *= MISMATCH; mismatch = true; }
    }
    return { score, parts, reasons: [...new Set(reasons)].slice(0, 3), mismatch };
  }

  // 공식 추천 아이템 → {아이템 id: 가중치} (k = 컨셉의 챔피언 비중). 없으면 비슷한 챔피언 것(similarItems)을 SIMILAR_K 배로, 둘 다 없으면 null
  function officialWeights(champ, k = 1) {
    const own = champ && champ.officialItems;
    const o = own || (champ && champ.similarItems);
    if (!own && o) k *= SIMILAR_K;
    if (!o || !o.ranges || !o.ranges.length || k <= 0) return null;
    const out = {};
    o.ranges.forEach((r, i) => {
      const w = i === 0 ? OFFICIAL_RANGE_W.first : i === o.ranges.length - 1 && o.ranges.length > 2 ? OFFICIAL_RANGE_W.last : OFFICIAL_RANGE_W.middle;
      for (const id of r) out[id] = Math.max(out[id] || 0, w * k);
    });
    return out;
  }
  const officialLabel = (champ) => (champ.officialItems ? (champ.officialItems.mode === "ARAM" ? "라이엇 추천 (칼바람)" : "라이엇 추천 (일반 게임)")
    : `비슷한 챔피언 라이엇 추천 (${champ.similarItems.from.join("·")})`);

  // 평타 비중: 18레벨 맨몸에서 평타 4초 피해 ÷ (평타 4초 + 스킬 한 바퀴)
  function autoShare(champ) {
    const m = Stats.evaluate(champ, 18, [], [], { aram: true }).m;
    const a = m.dps * 4;
    return a / Math.max(1, a + m.combo);
  }
  // 두 챔피언 성향 거리 (작을수록 비슷)
  function champDistance(a, b, fa, fb) {
    const ra = new Set(a.tags || []), rb = new Set(b.tags || []);
    const inter = [...ra].filter((r) => rb.has(r)).length, uni = new Set([...ra, ...rb]).size || 1;
    const dt = a.damageType === b.damageType ? 0 : a.damageType === "mixed" || b.damageType === "mixed" ? 0.5 : 1;
    return (1 - inter / uni) + dt + 2 * Math.abs(fa - fb) + Math.abs((a.range || 0) - (b.range || 0)) / 500 + (a.melee === b.melee ? 0 : 0.5);
  }
  // 공식 칼바람 추천이 없는 챔피언에 similarItems = {from: [이름], ranges: [자주 나온 핵심, [], 나머지]} 를 붙인다.
  // skip: 이 챔피언 id 들은 공식 추천이 있어도 없는 것처럼 (채점용)
  const SHARE = new WeakMap();  // 챔피언 객체 → 평타 비중 (데이터를 새로 받으면 객체도 새것)
  // 주 피해 유형에 맞는 아이템인가 (물리 챔피언에게 주문력만 있는 아이템, 마법 챔피언에게 공격력만 있는 아이템은 아니다)
  function typeOk(c, it) {
    const t = it.tags || {};
    if (c.damageType === "physical") return !((t.AP || 0) >= 0.5 && !((t.AD || 0) >= 0.5));
    if (c.damageType === "magic") return !((t.AD || 0) >= 0.5 && !((t.AP || 0) >= 0.5));
    return true;
  }
  function attachSimilar(champs, skip = null, items = null) {
    const f = (c) => { if (!SHARE.has(c)) SHARE.set(c, autoShare(c)); return SHARE.get(c); };
    const pool = champs.filter((c) => c.officialItems && c.officialItems.mode === "ARAM");
    for (const c of champs) {
      const hide = skip && skip.has(c.id);
      if (c.officialItems && !hide) { delete c.similarItems; continue; }
      const near = pool.filter((x) => x.id !== c.id).map((x) => [champDistance(c, x, f(c), f(x)), x])
        .sort((p, q) => p[0] - q[0]).slice(0, SIMILAR_N).map((p) => p[1]);
      // 내 주 피해 유형과 반대인 아이템은 빌리지 않는다 (카이사 공식 칼바람 추천이 AP 라 킨드레드가 루덴·리안드리를 빌렸다)
      const ok = (id) => { const it = (items || []).find((i) => i.id === id); return !it || typeOk(c, it); };
      const count = {};
      for (const x of near) for (const id of x.officialItems.ranges[0]) if (ok(id)) count[id] = (count[id] || 0) + 1;
      for (const x of near) for (const r of x.officialItems.ranges.slice(2, -1)) for (const id of r) if (ok(id)) count[id] = (count[id] || 0) + 0.5;
      const top = Object.entries(count).sort((p, q) => q[1] - p[1]);
      const max = top.length ? top[0][1] : 0;
      c.similarItems = top.length ? { from: near.map((x) => x.name), ranges: [top.filter(([, v]) => v >= 0.6 * max).map(([id]) => id), [],
        top.filter(([, v]) => v < 0.6 * max).map(([id]) => id)] } : null;
    }
    return champs;
  }
  const setSimilarK = (k) => { SIMILAR_K = k; memo.clear(); };
  const setAugmentOfficial = (on) => { OFFICIAL_SCALE.augment = on ? 1 : 0; memo.clear(); };
  const setOfficialScale = (o) => { Object.assign(OFFICIAL_SCALE, OFFICIAL_DEFAULT, o || {}); clearMemo(); };
  const setAugmentDelta = (dl) => { AUG_DELTA = dl == null ? null : +dl; memo.clear(); };
  function withOfficial(ctx, champ, k) {
    const official = officialWeights(champ, k);
    return official ? { ...ctx, official, officialLabel: officialLabel(champ) } : ctx;
  }

  // 빌드 가중치 → 지표 가중치 (합 1)
  function metricWeights(iw) {
    // 치명타 가중치를 스킬 몫(combo)과 평타 몫(dps)으로 나눈다 (2026-11-24 B1).
    // 둘 다 유효하면 둘 다 남는다: 징크스 + 보석 건틀릿이면 챔피언 본래 치명타는 평타 칸, 증강이 올린 몫은 스킬 칸
    const critSkill = Math.min(iw[CRIT_SKILL] || 0, iw.CRIT || 0);
    const critAtk = Math.max(0, (iw.CRIT || 0) - critSkill);
    const mw = {
      combo: (iw.AP || 0) + (iw.AD || 0) + 0.5 * ((iw.LETHAL || 0) + (iw.MPEN || 0)) + 0.3 * (iw.HASTE || 0) + critSkill,
      dps: (iw.AS || 0) + critAtk + 0.5 * (iw.ONHIT || 0) + 0.3 * (iw.AD || 0),
      ehp: ((iw.HP || 0) + (iw.ARMOR || 0) + (iw.MR || 0)) / 2,
      // 아군 지원 지표는 ALLYSUP 가 몫을 정한다 (회복·보호막 효과 아이템 가치인 HEALSHIELD 와 다르다).
      // 다만 아군에게 회복·보호막을 주는 챔피언(_allyHS)에게는 회복·보호막 효과(%)가 아군 지원을 실제로
      // 키우므로 증강이 올린 HEALSHIELD 도 같이 본다. 그렇지 않은 챔피언에게까지 이으면, 자기 보호막
      // 증강(도주 계획·최종 형태)이 아군 지원 지표의 몫을 올려 저항 감소로 아군 피해를 내는 아이템이
      // 엉뚱하게 1순위가 된다 — 2026-12-10 다리우스·가렌의 칠흑의 양날 도끼가 그랬다 (수정 후보 26의 실제 기전).
      // 예전 가중치만 있는 호출(ALLYSUP 를 안 넣고 부른 곳)에서는 예전처럼 HEALSHIELD 를 쓴다
      support: iw.ALLYSUP == null ? (iw.HEALSHIELD || 0)
        : (iw._allyHS > 0 ? Math.max(iw.ALLYSUP, iw.HEALSHIELD || 0) : iw.ALLYSUP),
      mobility: 0.4 * (iw.MS || 0),  // 기동성은 피해·생존보다 덜 중요하게
      control: 0.8 * (iw.CC || 0),
    };
    const sum = Object.values(mw).reduce((a, b) => a + b, 0) || 1;
    for (const k of Object.keys(mw)) mw[k] /= sum;
    return mw;
  }

  // 증강 활용 안내 (2026-11-14 P7): 계산이 안 된 것(미구현)과 계산했더니 0인 것(효과 없음)을 섞지 않는다.
  //   noNumbers  수치 계산 없음 — 효과 종류(태그)로만 평가 (0이라는 뜻이 아님)
  //   noEffect   계산했는데 이 챔피언의 기본 빌드에서 늘어나는 지표가 없음 (예: 가렌 + 사악한 정신: 주문력 계수 없음)
  //   allDamage  모든 피해·스킬을 같은 비율로 키움 — 특정 아이템과 연결되지 않음
  //   fixed      고정 능력치·고정 피해 — 아이템으로 커지지 않음
  const ALL_DAMAGE_KEYS = ["dmgDealtMult", "trueBonus", "skillDmgMult", "slotDmgMult", "slotHealMult", "effectDmgMult"];
  const USAGE = new Map();
  function augmentUsage(aug, itemPool, w, rules, champ, statOpts = {}) {
    if (!hasNumbers(aug, rules)) return { kind: "noNumbers" };
    if (!champ || !champ.spells) return null;
    const key = [champ.id, aug.id, JSON.stringify(statOpts), objId(rules), objId(itemPool)].join("|");
    if (USAGE.has(key)) return USAGE.get(key);
    const rule = ruleOf(rules, aug);
    let res = null;
    const c = withChosenFeatures(champ, [aug], rules);
    const unmet = aug.eligible ? !aug.eligible.includes(c.id) : rule.requires && !(c.features || []).includes(rule.requires);
    if (!unmet) {
      const base = buildConcepts(itemPool, w, [], [], rules, champ, statOpts, ["balanced"])[0].pick.map((p) => p.item);
      const m0 = Stats.evaluate(c, 18, base, [], statOpts).m, m1 = Stats.evaluate(c, 18, base, augStatsOf([aug], rules, c), statOpts).m;
      const up = Object.keys(METRIC_FLOOR).some((k) => (m1[k] || 0) - (m0[k] || 0) > 1e-6 * Math.max(1, Math.abs(m0[k] || 0)));
      const lift = augContext([aug], rules, c).lift;
      if (!up) res = { kind: "noEffect" };
      else if (!Object.keys(lift).length) {
        // 모든 피해를 키우는 배수만 있는 증강(속전속결 등)과 고정 능력치·피해(천상의 신체 체력 +1500 등)를 나눈다
        const st = Object.entries(rule.statsResolved || {}).filter(([k]) => k !== "goldValue" && k !== "rangedScale");
        const allDmg = st.length && st.every(([k, v]) => ALL_DAMAGE_KEYS.includes(k) && (typeof v !== "number" || v > 0));
        res = { kind: allDmg ? "allDamage" : "fixed" };
      }
    }
    if (USAGE.size > 20000) USAGE.clear();
    USAGE.set(key, res);
    return res;
  }

  // 전체 전투 가치의 지표 가중치 = 챔피언 성향 그대로 (증강 태그는 섞지 않는다).
  // 예전엔 증강 태그(입력 능력치)를 섞어 강타자(최대 체력 비례 '피해')의 체력 태그가 버티는 힘 가중치로 갔다 (2026-11-14 E3).
  // 증강 효과 자체는 계산(증강 능력치·효과를 넣은 지표)에 이미 들어 있다
  function conceptMetricWeights(w, chosen, rules, champ, concept, statOpts = {}) {
    const ctx = augContext(chosen, rules, champ);
    return metricWeights(conceptWeights(w, { ...ctx, lift: {}, tags: {} }, { champ: 1, aug: 0 }));
  }
  // 증강 '출력' 지표 가중치: 맨몸 챔피언에 고른 증강을 넣었을 때 실제로 늘어나는 지표(맨몸 대비 비율, 합 1). 늘어나는 지표가 없으면 null.
  // 증강 몰빵의 '증강 몫'을 이 가중치로 잰다: 챔피언 성향으로 재면 탱커가 고른 피해 증강의 가치가 0에 가까웠다 (2026-11-14 E5: 사이온 + 강타자 0.03)
  const AOW = new Map();
  function augOutputWeights(chosen, rules, champ, statOpts = {}) {
    if (!chosen.length || !champ || !champ.spells) return null;
    const key = [champ.id, ids(chosen).join(","), JSON.stringify(statOpts), objId(rules)].join("|");
    if (AOW.has(key)) return AOW.get(key);
    const c = withChosenFeatures(champ, chosen, rules);
    const m0 = Stats.evaluate(c, 18, [], [], statOpts).m, m1 = Stats.evaluate(c, 18, [], augStatsOf(chosen, rules, c), statOpts).m;
    const out = {};
    let sum = 0;
    const nm = normOf(m0, c);
    for (const k of Object.keys(METRIC_FLOOR)) { out[k] = Math.max(0, (m1[k] || 0) - (m0[k] || 0)) / nm[k]; sum += out[k]; }
    let res = null;
    if (sum > 1e-9) { res = {}; for (const k of Object.keys(out)) res[k] = out[k] / sum; }
    if (AOW.size > 5000) AOW.clear();
    AOW.set(key, res);
    return res;
  }

  function addCovered(covered, tags) {
    for (const [t, s] of (tags && tags.entries) || Object.entries(tags)) if (s >= 0.5) covered[t] = (covered[t] || 0) + 1;
  }

  // 빌드 가치(수치 부분) = Σ 지표 가중치 × 지표 / 기준값. 기준값은 아이템 없는 상태(최소 METRIC_FLOOR)
  function valueOf(m, num) {
    let v = 0;
    for (const k of Object.keys(num.mw)) v += num.mw[k] * m[k] / num.norm[k];
    return v;
  }

  // 이 빌드(아이템 목록)에서 증강 하나가 보태는 가치: 증강을 더한 뒤 − 더하기 전 (지표 가중치는 증강을 고른 균형 기준으로 고정)
  // 추천 품질 점검(tools/augment_quality.js)에서 '몰빵 빌드가 증강을 더 살리나'를 잴 때 쓴다
  function augContribution(items, w, chosen, aug, rules, champ, statOpts = {}) {
    const num = { mw: conceptMetricWeights(w, [...chosen, aug], rules, champ, CONCEPTS[1], statOpts), norm: {} };
    const c = withChosenFeatures(champ, [...chosen, aug], rules);
    const base = augStatsOf(chosen, rules, c, items);
    const empty = Stats.evaluate(c, 18, [], [], statOpts).m;  // 기준값은 증강 없는 맨몸 (buildWith 와 같게)
    num.norm = normOf(empty, c);
    const v0 = valueOf(Stats.evaluate(c, 18, items, base, statOpts).m, num);
    const v1 = valueOf(Stats.evaluate(c, 18, items, [...base, ...augStatsOf([aug], rules, c, items)], statOpts).m, num);
    return v1 - v0;
  }

  // 화면 이유 문장용 실제 숫자 (퍼센트만 보면 원래 값이 작을 때 과장돼 보여서 '112 → 407'로 보여 준다)
  function absParts(m0, m1) {
    const out = {};
    for (const k of Object.keys(METRIC_FLOOR)) out[k] = [m0[k], m1[k]];
    return out;
  }

  function gainParts(m0, m1, champ) {
    const parts = {};
    const nm = normOf(m0, champ);
    for (const k of Object.keys(METRIC_FLOOR)) parts[k] = (m1[k] - m0[k]) / nm[k];
    return parts;
  }

  const BEAM = 6; // 동시에 키우는 후보 빌드 수
  const LOCAL_ROUNDS = 3; // 빔 뒤 한 칸 교체 탐색을 되풀이하는 최대 횟수 (더 오르지 않으면 멈춘다)
  const PER_BEAM = 5; // 후보 빌드마다 다음 아이템 후보 수

  // 6칸. 고정(fixed) 아이템은 그대로 두고 빈 칸만 채운다. 신발은 최대 1개(게임 규칙).
  // 신발이 없고 빈 칸이 있으면 신발 1칸을 먼저 채운다. 증강 보상 아이템(special)은 자동 추천하지 않는다.
  // 빔 탐색: 후보 빌드 BEAM 개를 같이 키워서, 2~3개가 모여야 강해지는 조합(치명타 등)도 찾는다.
  // 이미 많이 확보한 태그는 감쇠시켜 한쪽으로 쏠리지 않게 한다.
  function buildWith(items, iw, fixed, opts) {
    const num = opts.num ? { ...opts.num, mw: opts.mw || metricWeights(iw), augMw: opts.augMw || null } : null;
    // 아이템 업그레이드 증강은 그 아이템을 든 빌드에서만 효과가 난다 → 빌드마다 증강 능력치를 다시 고른다 (augStatsOf items)
    const augFor = (list) => (num.augFor ? num.augFor(list) : num.augStats);
    const evalM = (list) => Stats.evaluate(num.champ, num.level, list, augFor(list), num.statOpts).m;
    // 증강 몰빵: 빌드 전체 가치에 더해 '증강이 보태는 가치'(증강 있음 − 없음)도 키운다 = 증강 효과 극대화
    const focus = num && opts.focus && num.augStats.length ? opts.focus : 0;
    const evalBare = (list) => Stats.evaluate(num.champ, num.level, list, [], num.statOpts).m;
    if (num) {
      // 기준값은 증강 없는 맨몸: 증강이 키운 지표(치명타 증강 → 평타 피해)를 기준에 넣으면 그 지표 아이템이 오히려 싸 보였다
      // (2026-10-16 가렌 + 치명적인 공격 → 탱커 빌드. 레벨당 공격력을 바로잡은 뒤 드러남)
      const m0 = evalBare([]);
      num.norm = normOf(m0, num.champ);
    }
    const step = (state, item, fixedFlag) => {
      const tag = scoreItem(item, iw, state.covered, opts);
      const list = [...state.items, item];
      const m = num ? evalM(list) : null;
      const bare = focus ? evalBare(list) : null;
      const aw = num && num.augMw ? { ...num, mw: num.augMw } : num;  // 증강 몫은 증강 출력 가중치로 (없으면 빌드 가중치)
      const augPart = focus ? (valueOf(m, aw) - valueOf(bare, aw)) - (valueOf(state.m, aw) - valueOf(state.bare, aw)) : 0;
      const numGain = num ? (valueOf(m, num) - valueOf(state.m, num) + focus * augPart) * NUM_K : 0;
      const score = num ? numGain + tag.score * TAG_K : tag.score;
      const covered = { ...state.covered };
      addCovered(covered, tagView(item.tags, opts.ctx.convert));
      return {
        items: list, covered, m, bare, total: state.total + score,
        picks: [...state.picks, { item, ...tag, tagScore: tag.score, score, gain: num ? gainParts(state.m, m, num.champ) : null, fixed: fixedFlag }],
      };
    };
    let beams = [{ items: [], covered: {}, m: num ? evalM([]) : null, bare: focus ? evalBare([]) : null, total: 0, picks: [] }];
    for (const item of fixed) beams = [step(beams[0], item, true)];
    // 코어 밖의 '반대 유형' 아이템 수 (고정 아이템 = 이미 산 것은 세지 않는다).
    // 같은 유형이면 증강에 맞춘 아이템(원 히트 원더 + 스킬 가속 템 등)은 칸 수에 세지 않는다: 예전엔 코어 밖이면 다 세서
    // 오공·일라오이처럼 증강 활용도가 절반 이하로 떨어졌다 (2026-11-12 증강 중심 원칙 5)
    const isOffCore = (i) => opts.core && !opts.core.has(i.name) && (!opts.offType || opts.offType(i));
    const offCount = (st) => st.picks.filter((p) => !p.fixed && p.item.kind === "legendary" && isOffCore(p.item)).length;
    const expand = (pool, perBeam, anyLimit = false, capped = false) => {
      const next = [];
      const seen = new Set();
      for (const st of beams) {
        const names = new Set(st.items.map((i) => i.name));
        const limits = new Set(st.items.map((i) => i.limit).filter(Boolean));
        // 같은 계열 고유 효과(주문 검·히드라·치명 …)는 하나만 적용되니 같이 고르지 않는다
        // anyLimit: 퀘스트가 같은 계열을 모두 요구 (궁극의 히드라 = 히드라 3종을 다 가져야 한다)
        let cand = pool.filter((i) => !names.has(i.name) && (anyLimit || !(i.limit && limits.has(i.limit))));
        // 균형: 코어 밖 반대 유형 칸을 다 썼으면 그런 아이템은 더 넣지 않는다. 넣을 게 없으면(이미 다 샀거나 막힘) 제한 없이
        if (capped && opts.core && offCount(st) >= opts.maxOff) {
          const ok = cand.filter((i) => i.kind !== "legendary" || !isOffCore(i));
          if (ok.length) cand = ok;
        }
        cand
          .map((i) => step(st, i, false))
          .sort((a, b) => b.picks[b.picks.length - 1].score - a.picks[a.picks.length - 1].score)
          .slice(0, perBeam)
          .forEach((c) => {
            const key = c.items.map((i) => i.id).sort().join(",");
            if (!seen.has(key)) { seen.add(key); next.push(c); }
          });
      }
      if (next.length) beams = next.sort((a, b) => b.total - a.total).slice(0, BEAM);
      return next.length > 0;
    };
    const all = items;
    if (opts.off) items = items.filter((i) => !opts.off(i));
    if (!fixed.some((i) => i.kind === "boots") && fixed.length < SLOTS) {
      expand(items.filter((i) => i.kind === "boots"), 2);
    }
    // 아이템 업그레이드 증강(징수의 총 업그레이드 등)은 그 아이템을 사야 효과가 있다: 후보 중 하나를 먼저 넣는다.
    // 점수 가산만으로는 원래 안 사던 챔피언(징크스·징수의 총)에게 끝내 안 들어갔다 (2026-10-15 추천 품질 점검)
    for (const group of (opts.ctx && opts.ctx.must) || []) {
      if (beams[0].items.length >= SLOTS || fixed.some((i) => group.includes(i.name))) continue;
      const pool = all.filter((i) => group.includes(i.name) && i.kind === "legendary");
      const allOf = group.length === 1 && opts.ctx.mustAll && opts.ctx.mustAll.has(group[0]);
      if (pool.length) expand(pool, 1, allOf);
    }
    const legendary = items.filter((i) => i.kind === "legendary");
    while (beams[0].items.length < SLOTS) {
      if (!expand(legendary, PER_BEAM, false, true)) break;
    }
    // ---- 최종 점수(순서 무관)와 교체 탐색 (2026-11-14 P4)
    // 빔은 '다음 한 칸 점수'로 후보를 5개만 남겨, 다른 아이템과 함께여야 커지는 아이템(체력 × 저항)이나 상한 있는 효과(헬리아)에서
    // 더 좋은 조합을 놓쳤다 (못 따라감 2,209장면 중 탐색 실패 275). 같은 목표 함수·같은 제약으로 한 칸씩 바꿔 오르면 받아들인다.
    // 태그 감쇠는 고른 순서에 따라 총점이 달라져, 최종 점수는 태그 점수가 큰 순서로 정해 계산한다 (같은 구성 = 같은 점수)
    const tagSet = (list) => {
      const order = list.map((i) => [i, scoreItem(i, iw, {}, opts).score]).sort((a, b) => b[1] - a[1]).map((x) => x[0]);
      const cov = {};
      let t = 0;
      for (const i of order) { t += scoreItem(i, iw, cov, opts).score; addCovered(cov, tagView(i.tags, opts.ctx.convert)); }
      return t;
    };
    const e0 = num ? evalM([]) : null, b0 = focus ? evalBare([]) : null;
    const valueV = (list) => valueOf(evalM(list), num) - valueOf(e0, num);  // 전체 전투 가치 (챔피언 성향 가중치)
    const minV = num && opts.delta != null && opts.fallback ? (1 - opts.delta) * valueV(opts.fallback) : null;
    // 증강 몫: 이 빌드에서 고른 증강이 보태는 가치 (증강 출력 가중치, 맨몸 대비)
    const augValue = (list, m = evalM(list)) => {
      if (!num || !num.augStats.length) return 0;
      const aw = num.augMw ? { ...num, mw: num.augMw } : num;
      const bare = evalBare(list), eb = b0 || evalBare([]);
      return (valueOf(m, aw) - valueOf(bare, aw)) - (valueOf(e0, aw) - valueOf(eb, aw));
    };
    const finalScore = (list) => {
      if (!num) return tagSet(list);
      const m = evalM(list);
      let v = valueOf(m, num) - valueOf(e0, num);
      const augV = () => augValue(list, m);
      // δ 를 정하면 몰빵 목표 = 증강 몫 최대 (전체 전투 가치 ≥ (1 − δ) × 균형 빌드), 같으면 전투 가치가 큰 쪽 (P3-3)
      if (minV != null) return v < minV - 1e-9 ? -1e9 : augV() * NUM_K + v * 1e-3;
      if (focus) v += focus * augV();
      return v * NUM_K + tagSet(list) * TAG_K;
    };
    let best = beams[0];
    const scoredBeams = beams.map((b) => [b, finalScore(b.items)]).sort((a, b) => b[1] - a[1]);
    best = scoredBeams[0][0];
    let cur = best.items.slice(), curScore = scoredBeams[0][1];
    // 하한을 넘는 빔이 없으면 균형 빌드에서 시작한다 (균형 빌드는 하한을 늘 넘는다)
    if (minV != null && curScore <= -1e9 && opts.fallback && opts.fallback.length === cur.length) { cur = opts.fallback.slice(); curScore = finalScore(cur); }
    const mustNames = new Set(((opts.ctx && opts.ctx.must) || []).flat());
    const locked = (i) => fixed.includes(i) || mustNames.has(i.name);
    const legal = (list) => {
      const names = new Set(), lim = new Set();
      let boots = 0;
      for (const i of list) {
        if (names.has(i.name)) return false;
        names.add(i.name);
        if (i.kind === "boots" && ++boots > 1) return false;
        if (i.limit && !mustNames.has(i.name)) { if (lim.has(i.limit)) return false; lim.add(i.limit); }
      }
      if (opts.core && list.filter((i) => !fixed.includes(i) && i.kind === "legendary" && isOffCore(i)).length > opts.maxOff) return false;
      return true;
    };
    const candPool = { legendary: items.filter((i) => i.kind === "legendary"), boots: items.filter((i) => i.kind === "boots") };
    if (num) {
      for (let round = 0; round < LOCAL_ROUNDS; round++) {
        let improved = false;
        for (let k = 0; k < cur.length; k++) {
          const old = cur[k];
          if (locked(old) || !(old.kind in candPool)) continue;
          for (const it of candPool[old.kind]) {
            if (it === old) continue;
            const cand = cur.slice(); cand[k] = it;
            if (!legal(cand)) continue;
            const v = finalScore(cand);
            if (v > curScore + 1e-9) { cur = cand; curScore = v; improved = true; }
          }
        }
        if (!improved) break;
      }
      if (cur.some((i, k) => i !== best.items[k])) {
        // 바뀐 구성으로 단계 정보(점수·이유·지표 이득)를 다시 만든다 (화면은 picks 를 쓴다)
        let st = { items: [], covered: {}, m: evalM([]), bare: focus ? evalBare([]) : null, total: 0, picks: [] };
        for (const i of cur) st = step(st, i, fixed.includes(i));
        best = st;
      }
    }
    // improve: 다른 목표(scoreFn)로 seed 구성에서 같은 제약·같은 후보의 한 칸 교체 탐색 (몰빵 균형 재사용 뒤 증강 몫 올리기)
    const improve = (seed, scoreFn) => {
      let c = seed.slice(), cs = scoreFn(c);
      for (let round = 0; round < LOCAL_ROUNDS; round++) {
        let up = false;
        for (let k = 0; k < c.length; k++) {
          const old = c[k];
          if (locked(old) || !(old.kind in candPool)) continue;
          for (const it of candPool[old.kind]) {
            if (it === old) continue;
            const cand = c.slice(); cand[k] = it;
            if (!legal(cand)) continue;
            const v = scoreFn(cand);
            if (v > cs + 1e-9) { c = cand; cs = v; up = true; }
          }
        }
        if (!up) break;
      }
      if (c.every((i, k) => i === seed[k])) return null;
      let st = { items: [], covered: {}, m: num ? evalM([]) : null, bare: focus ? evalBare([]) : null, total: 0, picks: [] };
      for (const i of c) st = step(st, i, fixed.includes(i));
      return { pick: st.picks, final: st.m };
    };
    // scoreOf·valueOf·augOf: 같은 목표 함수로 다른 구성을 재는 점검 도구용 (tools/augment_classify.js)
    return { improve, pick: best.picks, final: best.m, score: num ? curScore : null, scoreOf: finalScore, valueOf: num ? valueV : null, augOf: num ? (l) => augValue(l) : null, minV };
  }

  // 능력치 계산에 넘길 증강 데이터: 능력치(rules stats) + 피해·보호막 효과(게임 데이터)
  // champ 를 주면 증강 조건(밀어내기 스킬 등)을 못 맞출 때 효과를 뺀다 (발동하지 않으니까)
  // items: 지금 평가하는 아이템 목록. 주면 '아이템 업그레이드' 증강(rules augments items)은 그 아이템을 가졌을 때만 센다.
  // 2026-11-17 v0.1.93 P3-F: 꽃피는 새벽의 검 업그레이드가 아이템 없이도 공격 속도 +100% 를 줘서,
  // 그 아이템을 꼭 들어야 하는 몰빵 빌드가 들지 않아도 되는 '상한' 빌드보다 증강 효과가 낮게 나왔다 (역행).
  // items 를 안 주면(아이템과 무관한 계산: 증강 출력 가중치·설명 칸) 예전처럼 그냥 넣는다.
  // 능력치 두 벌을 더한다 (같은 키는 합). 퀘스트 보상 차이를 증강 능력치에 얹을 때 쓴다
  function mergeStats(base, add) {
    const out = {};
    for (const [k, v] of Object.entries(add || {})) {
      if (typeof v !== "number") continue;
      const b = base && typeof base[k] === "number" ? base[k] : 0;
      out[k] = b + v;
    }
    return out;
  }

  function augStatsOf(chosen, rules, champ = null, items = null) {
    champ = withChosenFeatures(champ, chosen, rules);
    return chosen.map((a) => {
      const rule = ruleOf(rules, a);
      const unmet = champ && (a.eligible ? !a.eligible.includes(champ.id) : rule.requires && !(champ.features || []).includes(rule.requires));
      // 조건을 못 맞추면 능력치도 효과도 없다 (능력치만 남아 'D등급인데 계산상 강해짐'이 나왔다: 럭스 + 승리를 위한 회전)
      const need = (rule.items || []).length ? rule.items : null;
      const noItem = need && items && !items.some((i) => need.includes(i.name));
      if (unmet || noItem) return { _effects: [] };
      // 퀘스트 보상: 재료를 다 들었으면 재료가 보상 아이템으로 바뀐다 (위키 "convert the items you obtained
      // for the quest into ..."). 바뀐 몫 = 보상 능력치 − 재료 능력치 를 apply_rules 가 미리 계산해 둔다
      // (questRewardDelta). 재료에 고유 효과가 있는 퀘스트는 그 효과가 사라지는 걸 뺄 수 없어 넣지 않는다 —
      // rules.uncounted 참고 (2026-12-10: 완료해도 증강 없을 때와 점수가 똑같았다).
      // 재료 둘이 보상 하나가 되어 비는 칸은 세지 않는다 → 실제보다 낮게 잡힌다
      let reward = null;
      if (rule.questRewardDelta && need && items && need.every((n) => items.some((i) => i.name === n))) reward = rule.questRewardDelta;
      return { ...(rule.statsResolved || {}), ...(reward ? mergeStats(rule.statsResolved || {}, reward) : {}),
        _effects: (a.effects || []).map((e) => ({ ...e, src: a.name })) };
    });
  }

  const hasNumbers = (a, rules) => (a.effects && a.effects.length > 0) || !!ruleOf(rules, a).statsResolved;

  // 실제 숫자 평가: 지금 균형 빌드(완성 6칸, 18레벨)에 이 증강을 더했을 때 빌드 가치가 얼마나 오르나.
  // 숫자가 없는 증강(무적·CC·쿨 반환 등)은 null.
  // weightsFrom: 지표 가중치를 정할 증강 목록 (기본 = chosen). 궁합(같이 − 따로)은 양쪽을 같은 가중치로 재야 한다
  function numericAugmentGainsRaw(augs, itemPool, w, chosen, fixed, rules, champ, statOpts = {}, weightsFrom = null) {
    champ = withChosenFeatures(champ, chosen, rules);
    const bal = buildConcepts(itemPool, w, chosen, fixed, rules, champ, statOpts, ["balanced"])[0];
    const items = bal.pick.map((p) => p.item);
    const num = { mw: conceptMetricWeights(w, weightsFrom || chosen, rules, champ, CONCEPTS[1], statOpts), norm: {} };
    const base = augStatsOf(chosen, rules, champ, items);
    const empty = Stats.evaluate(champ, 18, [], [], statOpts).m;  // 기준값은 증강 없는 맨몸 (buildWith 와 같게)
    num.norm = normOf(empty, champ);
    const m0 = Stats.evaluate(champ, 18, items, base, statOpts).m;
    const v0 = valueOf(m0, num);
    const out = {};
    // 아이템 업그레이드 증강(쓸 아이템이 정해진 증강)을 지금 빌드가 안 들고 있으면, 전설 한 칸을 그 아이템으로 바꿔서 잰다.
    // 이 증강을 고른다는 건 그 아이템을 산다는 뜻이라서다. 바꾸는 칸은 빌드에서 마지막(가장 나중에 뽑힌) 전설 칸.
    // (v0.1.93 P3-F: 보유 조건을 넣고 나니 안 넣으면 프리즘 업그레이드 증강이 '수치 이득 0'이 됐다)
    const swapIn = (a) => {
      const need = (ruleOf(rules, a).items || []).filter(Boolean);
      if (!need.length || items.some((i) => need.includes(i.name))) return null;
      const it = itemPool.find((i) => need.includes(i.name));
      if (!it) return null;
      let k = -1;
      items.forEach((i, idx) => { if (i.kind === "legendary" && !fixed.some((f) => f.name === i.name)) k = idx; });
      if (k < 0) return null;
      const list = items.slice();
      list[k] = it;
      return list;
    };
    for (const a of augs) {
      if (!hasNumbers(a, rules) || chosen.some((c) => c.id === a.id)) continue;
      const list = swapIn(a) || items;
      const b = list === items ? base : augStatsOf(chosen, rules, champ, list);
      const mA = list === items ? m0 : Stats.evaluate(champ, 18, list, b, statOpts).m;
      const vA = list === items ? v0 : valueOf(mA, num);
      const m1 = Stats.evaluate(champ, 18, list, [...b, ...augStatsOf([a], rules, champ, list)], statOpts).m;
      out[a.id] = { gain: valueOf(m1, num) - vA, parts: gainParts(mA, m1, champ), abs: absParts(mA, m1) };
    }
    return { gains: out, build: items };
  }

  // champ 를 주면 수치 평가(18레벨)를 같이 한다
  // keys 를 주면 그 컨셉만 계산한다 (선택지 비교처럼 하나만 필요할 때)
  // 증강 몰빵: 숫자 없이 효과 종류만 있는 증강(메아리 시전 → 스킬 가속 등)은 그 효과 아이템을 하나는 넣는다.
  // 숫자가 없으면 수치 계산이 증강을 못 보고, 태그 가산만으로는 평타 빌드(이즈리얼·베인)를 못 뒤집었다 (2026-10-16 추천 품질 점검).
  // 회복·보호막은 뺀다: 회복 스킬 없는 챔피언(징크스)에게 회복 아이템을 억지로 넣게 된다
  const TAG_MUST_MIN = 0.6;
  function tagMust(items, chosen, rules, ctx, off) {
    const out = [];
    for (const a of chosen) {
      if (hasNumbers(a, rules)) continue;
      for (const [t, v] of Object.entries((ctx.liftBy || {})[a.name] || {})) {
        if (t.startsWith("_") || v < TAG_MUST_MIN || t === "HEALSHIELD" || ctx.zero.has(t)) continue;
        const g = items.filter((i) => i.kind === "legendary" && !(off && off(i)) && (convertTags(i.tags || {}, ctx.convert || {})[t] || 0) >= 0.5).map((i) => i.name);
        if (g.length) out.push(g);
      }
    }
    return out;
  }

  function buildConceptsRaw(items, w, chosen, fixed = [], rules = null, champ = null, statOpts = {}, keys = null) {
    const champ0 = champ;
    champ = champ && withChosenFeatures(champ, chosen, rules);  // 고른 증강이 챔피언 특징을 바꾸면(검을 뽑아라 → 근접) 그 기준으로
    const ctx = augContext(chosen, rules, champ);
    const num = champ && champ.spells
      ? { champ, level: 18, augStats: augStatsOf(chosen, rules, champ), augFor: (list) => augStatsOf(chosen, rules, champ, list), statOpts } : null;
    // 변칙: 균형 빌드가 중시하는 지표를 뒤집어서, 챔피언이 원래 약한 쪽(럭스면 탱킹·평타)을 키운다
    const normal = conceptMetricWeights(w, chosen, rules, champ0 || champ, CONCEPTS[1], statOpts);
    const inv = {};
    for (const k of Object.keys(normal)) inv[k] = Math.max(0.05, 1 - normal[k] * 2);
    const invSum = Object.values(inv).reduce((a, b) => a + b, 0);
    for (const k of Object.keys(inv)) inv[k] /= invSum;
    return CONCEPTS.filter((c) => !keys || keys.includes(c.key)).map((c) => {
      const iw = conceptWeights(w, ctx, c);
      const off = offTypeFilter(champ, ctx, c, items, fixed);
      const octx = withOfficial(ctx, champ, officialK(c, chosen.length > 0));
      let cctx = c.focus ? { ...octx, must: [...ctx.must, ...tagMust(items, chosen, rules, ctx, off)] } : octx;
      // 균형: 맞지 않는 유형의 아이템을 모두 요구하는 퀘스트(메이지 + 궁극의 히드라)엔 빌드를 맞추지 않는다 (몰빵은 맞춘다).
      // 증강 자체가 그 유형을 키우니(lift) 증강 방향을 빼고 챔피언 본래 유형으로 판단
      if (c.key === "balanced" && champ && !isHybrid(champ) && ctx.mustAll.size) {
        const own = offTypeFilter(champ, { ...ctx, lift: {}, tags: {}, wanted: {} }, c, items, fixed);
        const byName = (n) => items.find((i) => i.name === n);
        if (own) cctx = { ...cctx, must: cctx.must.filter((g) => !(g.length === 1 && ctx.mustAll.has(g[0]) && byName(g[0]) && own(byName(g[0])))) };
      }
      // 균형 + 증강 있음: 증강 없는 균형 빌드의 전설 아이템이 코어
      const core = c.key === "balanced" && chosen.length && champ0
        ? new Set(buildConcepts(items, w, [], fixed, rules, champ0, statOpts, ["balanced"])[0].pick.filter((p) => !p.fixed && p.item.kind === "legendary").map((p) => p.item.name))
        : null;
      // 반대 유형 = 증강이 키우는 방향(lift)을 뺀 챔피언 본래 유형 기준
      const offType = core && champ ? offTypeFilter(champ, { ...ctx, lift: {}, tags: {}, wanted: {} }, c, items, fixed) : null;
      const cmw = num ? conceptMetricWeights(w, chosen, rules, champ0, c, statOpts) : null;
      const amw = num && c.focus ? augOutputWeights(chosen, rules, champ0, statOpts) : null;
      const fallback = c.focus && AUG_DELTA != null && num && chosen.length
        ? buildConcepts(items, w, chosen, fixed, rules, champ0, statOpts, ["balanced"])[0].pick.map((p) => p.item) : null;
      if (!c.flip) {
        const bo = { ctx: cctx, mismatch: c.mismatch, num, mw: cmw, augMw: amw, focus: c.focus, off, core, offType, maxOff: offSlots(champ), fallback, delta: fallback ? AUG_DELTA : null };
        let built = buildWith(items, iw, fixed, bo);
        // 혼합형(물리·마법 둘 다 쓰는 챔피언: 케일·코그모·카이사 …)은 물리 갈래·마법 갈래를 따로 한 번씩 더 찾는다 (2026-11-14 후속 분석).
        // 한 칸 교체로는 주문력 빌드 ↔ 공격력 빌드처럼 4~5칸을 같이 바꿔야 하는 갈래를 못 넘어, 케일은 같은 목표 함수에서 공격력 치명타가 5% 높은데도
        // 공식 가산·가정값이 조금만 달라지면 주문력 빌드에 머물렀다. 같은 목표 함수(scoreOf)로 비교해 높은 쪽을 쓴다
        if (num && champ && isHybrid(champ)) {
          const keep = new Set([...(cctx.must || []).flat(), ...Object.keys(cctx.wanted || {})]);
          // 찾은 빌드의 반대 갈래만 한 번 더 (계산 시간: 둘 다 찾으면 빌드 3종 95% 631 → 1,149ms)
          const only = (l, t) => l.filter((p) => p.item.kind === "legendary" && ((p.item.tags || {})[t] || 0) >= 0.5 && !(((p.item.tags || {})[t === "AD" ? "AP" : "AD"] || 0) >= 0.5)).length;
          const nAD = only(built.pick, "AD"), nAP = only(built.pick, "AP");
          for (const drop of nAD > nAP ? ["AD"] : nAP > nAD ? ["AP"] : []) {
            const other = drop === "AP" ? "AD" : "AP";
            const pool = items.filter((i) => keep.has(i.name) || !(((i.tags || {})[drop] || 0) >= 0.5 && !(((i.tags || {})[other] || 0) >= 0.5)));
            if (pool.length === items.length) continue;
            const alt = buildWith(pool, iw, fixed, bo);
            const s = built.scoreOf(alt.pick.map((p) => p.item));
            if (s > built.score + 1e-9) built = { ...alt, score: s, scoreOf: built.scoreOf, valueOf: built.valueOf, augOf: built.augOf, minV: built.minV, improve: built.improve };
          }
        }
        // 증강 몰빵인데 균형 빌드보다 증강 몫을 못 늘리면(아이템으로 증강 효과를 더 키울 수 없음) 균형 빌드를 그대로 쓴다 (2026-11-14 릴리스 후보 점검).
        // 증강 몫이 늘어도 늘어난 비율이 전체 전투 가치가 늘어난 비율보다 작으면 균형을 쓴다: 바뀐 까닭이 증강이 아니라
        // 공식 추천을 뺀 전투 가치 계산 최적이라서다 (소라카 + 원기 회복: 증강 몫 +3% · 전투 가치 +24% → 딜 빌드, 사이온 + 강타자 +2% · +9% → 풀탱).
        // 비율끼리 비교라 정한 기준값이 없다. 증강을 크게 키우는 경우는 남는다 (나미 + 흡수 +199% · +104%, 럭스 + 마법 명사수 +40% · +6%)
        // 안내 종류(효과 없음·고정·아이템과 무관)로 일괄 빼지 않고 실제 증강 몫으로 판단: '고정 효과'로 분류돼도 아이템을 거쳐 커지는 간접 연계가 670장면 있었다
        // (베인 + 빵과 버터 등). 기준 AUG_GAIN_MIN 은 점검표의 '아이템 무관' 기준과 같다. 예전엔 전투 가치 계산 최적으로 바뀌었다 (가렌 + 사악한 정신 → 풀탱)
        // 꼭 넣을 아이템이 있는 증강(퀘스트·업그레이드·효과 종류)은 빼고, 수치 없이 효과 종류만 있는 증강은 키울 능력치(lift)가 없을 때만
        // (수치 계산이 효과 종류 증강의 이득을 못 보니까. 근접 + 조준경 부착처럼 발동하지 않는 증강은 균형 그대로)
        const tagOnlyGrows = chosen.some((a) => !hasNumbers(a, rules) && Object.keys((ctx.liftBy || {})[a.name] || {}).some((t) => !t.startsWith("_")));
        if (c.focus && num && chosen.length && champ0 && built.augOf && !(cctx.must || []).length && !tagOnlyGrows) {
          const bal = buildConcepts(items, w, chosen, fixed, rules, champ0, statOpts, ["balanced"])[0];
          const balL = bal.pick.map((p) => p.item);
          const mine = built.pick.map((p) => p.item);
          const a0 = built.augOf(balL), v0 = built.valueOf(balL);
          const gain = (built.augOf(mine) - a0) * 100;
          const ga = a0 > 1e-9 ? (built.augOf(mine) - a0) / a0 : Infinity, gv = v0 > 1e-9 ? (built.valueOf(mine) - v0) / v0 : 0;
          if (gain < AUG_GAIN_MIN || ga < gv) {
            // 균형 빌드에서 시작해, 전체 전투 가치를 잃지 않고(≥ 균형) 같은 규칙(증강 몫 증가율 ≥ 전투 가치 증가율)을 지키면서
            // 증강 몫을 더 키우는 한 칸 교체를 찾는다. 몰빵 탐색이 내놓은 후보가 전투 가치 쪽이라 규칙에 걸려도, 증강을 키우는 다른 조합이
            // 있으면 그걸 쓴다 (2026-11-14 전체 검증 P5: 재사용 장면 269개 중 260개에 그런 조합이 있었다 — 럭스 + 속전속결 증강 몫 +43% · 전투 가치 +5%)
            const ok = (l) => {
              const a = built.augOf(l), v = built.valueOf(l);
              if (v < v0 - 1e-12) return -Infinity;
              const g = (a - a0) * 100, r = a0 > 1e-9 ? (a - a0) / a0 : Infinity, rv = v0 > 1e-9 ? (v - v0) / v0 : 0;
              return g >= AUG_GAIN_MIN && r >= rv ? a : l.every((i, k) => i === balL[k]) ? a0 : -Infinity;
            };
            const up = built.improve(balL, ok);
            built = up ? { ...built, pick: up.pick, final: up.final, score: built.scoreOf(up.pick.map((p) => p.item)), fromBalanced: true }
              : { ...built, pick: bal.pick, final: bal.final, score: built.scoreOf(balL), sameAsBalanced: true };
          }
        }
        return { ...c, weights: iw, ...built };
      }
      const twist = twistSupport(w, ctx);
      const k = twistK(twist);
      const mw = k >= 1 ? inv : lerp(metricWeights(iw), inv, k);
      // 받쳐 주는 증강이 있으면 그 증강이 보태는 가치도 키운다 (뒤집은 쪽 아이템이 증강 덕분에 쓸모가 생기는 방향으로)
      const built = buildWith(items, iw, fixed, { ctx, mismatch: c.mismatch, num, mw, focus: twist.s > 0 ? TWIST_FOCUS : 0, off });
      // 받쳐 주는 증강이 있어도 실제로 뒤집힌 아이템이 2개 미만이면 '실험 빌드'로 (s = 0): 주문력 계수가 없는 제드에게
      // '마나 없음, 상관없음'(총 주문력 15%)이 변칙 근거로 잡혔지만 빌드는 그대로 공격력이었다 (2026-10-22 '어떤 증강이든 재밌게' 점검)
      const flipped = built.pick.filter((p) => !p.fixed && twist.opp.some((t) => ((p.item.tags || {})[t] || 0) >= 0.5)).length;
      const tw = twist.s > 0 && flipped < 2 ? { ...twist, s: 0, by: [], weak: twist.by } : twist;
      return { ...c, weights: iw, twist: { ...tw, k }, ...built };
    });
  }

  // 아이템 목록 정렬용: 균형 컨셉 기준으로 '지금 빌드에 하나 더 넣으면' 점수 (추천 빌드와 같은 가치 함수)
  // conceptKey: 아이템 목록 정렬 기준 컨셉 (증강을 골랐으면 "augment" 로 연계 아이템을 위로)
  // statsChosen: 능력치·효과를 넣을 증강 (기본 = chosen). 가중치·태그는 chosen 기준 그대로 두고 증강 능력치만 뺀 비교용 (itemSynergy)
  function rankItems(items, w, chosen, fixed = [], rules = null, champ = null, statOpts = {}, conceptKey = "balanced", statsChosen = null) {
    const sc = statsChosen || chosen;
    champ = champ && withChosenFeatures(champ, sc, rules);
    const concept = CONCEPTS.find((c) => c.key === conceptKey) || CONCEPTS[1];
    const ctx = withOfficial(augContext(chosen, rules, champ), champ, officialK(concept, chosen.length > 0));
    const iw = conceptWeights(w, ctx, concept);
    const off = offTypeFilter(champ, ctx, concept, items, fixed);
    const covered = {};
    for (const it of fixed) addCovered(covered, tagView(it.tags, ctx.convert));
    const num = champ && champ.spells ? { champ, level: 18, augStats: augStatsOf(sc, rules, champ), statOpts, mw: metricWeights(iw) } : null;
    let m0 = null;
    if (num) {
      const empty = Stats.evaluate(champ, 18, [], [], statOpts).m;  // 기준값은 증강 없는 맨몸 (buildWith 와 같게)
      num.norm = normOf(empty, champ);
      m0 = Stats.evaluate(champ, 18, fixed, augStatsOf(sc, rules, champ, fixed), statOpts).m;
    }
    return items
      .filter((i) => !fixed.some((f) => f.name === i.name))
      .map((i) => {
        const tag = scoreItem(i, iw, covered, { ctx });
        if (!num) return { item: i, ...tag, tagScore: tag.score };
        const m1 = Stats.evaluate(champ, 18, [...fixed, i], augStatsOf(sc, rules, champ, [...fixed, i]), statOpts).m;
        const score = (valueOf(m1, num) - valueOf(m0, num)) * NUM_K + tag.score * TAG_K;
        return { item: i, ...tag, tagScore: tag.score, score, gain: gainParts(m0, m1, champ) };
      })
      .map((r) => (off && off(r.item) ? { ...r, offType: true, cantBuy: cantBuy(champ, r.item) } : r))
      // 주 피해 유형과 반대인 아이템은 목록 맨 뒤로 (지우지는 않는다: 직접 골라 보는 건 자유)
      .sort((a, b) => (a.offType ? 1 : 0) - (b.offType ? 1 : 0) || b.score - a.score);
  }

  // 현재 구매 추천 (안정화 기획서 8.2): 완성 빌드 순위(18레벨·6칸)와 따로, '지금 레벨·지금 가진 것'에 더했을 때 당장 얼마나 강해지나.
  // cands = [{id, name, gold(지금 내야 하는 돈), stats, effects?, uses(이걸 사면 없어지는 가진 부품 id)}], have = 지금 가진 완성 아이템 + 부품(능력치만)
  // → [{id, gain(지금 강해지는 정도, 완성 빌드 순위와 같은 단위), perGold}] gain 큰 순. 지표 가중치·기준값은 rankItems 와 같게 (레벨만 지금)
  function buyNowGains(cands, w, chosen, have, rules, champ, statOpts = {}, level = 18) {
    if (!champ || !champ.spells || !cands.length) return [];
    champ = withChosenFeatures(champ, chosen, rules);
    const concept = CONCEPTS.find((c) => c.key === (chosen.length ? "augment" : "balanced"));
    const ctx = withOfficial(augContext(chosen, rules, champ), champ, officialK(concept));
    const num = { mw: metricWeights(conceptWeights(w, ctx, concept)), norm: {} };
    const L = Math.max(1, Math.min(18, Math.round(level)));
    const empty = Stats.evaluate(champ, L, [], [], statOpts).m;
    num.norm = normOf(empty, champ);
    const v0 = valueOf(Stats.evaluate(champ, L, have, augStatsOf(chosen, rules, champ, have), statOpts).m, num);
    return cands.map((c) => {
      const used = [...(c.uses || [])];
      const after = have.filter((h) => { const i = used.indexOf(h.id); if (i < 0) return true; used.splice(i, 1); return false; }).concat([c]);
      const gain = (valueOf(Stats.evaluate(champ, L, after, augStatsOf(chosen, rules, champ, after), statOpts).m, num) - v0) * NUM_K;
      return { id: c.id, name: c.name, gold: c.gold, gain, perGold: c.gold > 0 ? gain / c.gold : 0 };
    }).sort((a, b) => b.gain - a.gain);
  }

  // 점수가 비슷하면(애매하면) 믿을 만한 근거 순서로 (2026-10-19 사용자 결정):
  // 고른 증강이 직접 요구 → 고른 증강과 연계(🔗) → 라이엇 공식 추천(비슷한 챔피언 추천 포함) → 계산 점수.
  // '비슷하다' = 남은 것 중 1위 점수와 TIE_BAND 안. 차이가 크면 계산 순서 그대로 (증강 연계라도 확실히 손해면 안 올린다)
  const TIE_BAND = 0.05;
  const TIE_WHY = { 0: "고른 증강에 필요", 1: "증강 연계", 2: "라이엇 추천" };
  function tieOrder(rows, prio, bandK = TIE_BAND) {
    const head = rows.filter((r) => !r.offType), tail = rows.filter((r) => r.offType);
    const left = head.slice(), out = [];
    while (left.length) {
      const best = left.reduce((m, x) => (x.score > m.score ? x : m));
      const band = left.filter((r) => r.score >= best.score - Math.abs(best.score) * bandK);
      const pick = band.reduce((m, x) => (prio(x) < prio(m) || (prio(x) === prio(m) && x.score > m.score) ? x : m));
      if (pick !== best && prio(pick) < prio(best)) pick.tie = `점수 비슷 → ${TIE_WHY[prio(pick)]} 우선`;
      out.push(pick);
      left.splice(left.indexOf(pick), 1);
    }
    return out.concat(tail);
  }

  // 연계 티어: 지금까지 고른 증강 기준으로 같은 등급 증강을 S/A/B/C/D 로 나눈다.
  // 숫자로 평가되는 증강은 빌드 가치 증가(같이 골랐을 때)로, 나머지는 효과 점수로 각각 순위를 매긴다.
  // 궁합(interaction) = 같이 골랐을 때 가치 − 혼자 골랐을 때 가치 (고른 증강이 있을 때만)
  const TIER_CUTS = [["S", 0.1], ["A", 0.3], ["B", 0.6], ["C", 0.85], ["D", 1]];
  const SYNERGY_MARK = 0.05; // 궁합 표시 기준 (가치 ×100 기준 ±5)

  // ---- 화면 '🔗 연계' 표시 기준 (내부 계산 기준과 다르다, 2026-12-10 수정 후보 27)
  // 내부 계산은 SYNERGY_MARK(절대 ±0.05)와 LINK_STRONG_REL(혼자일 때보다 30% 더)로 등급을 올리고 내린다.
  // 화면 표시는 그것과 같은 잣대를 쓸 수 없다: 아이템 연계 점수(itemSynergy 의 delta)는 증강 하나만 골라도
  // 60개 중 55개가 0.1 을 넘는다(코르키 + 태풍 실측). 문턱이 사실상 아무것도 거르지 못해서, 지금까지 화면에
  // 무엇이 뜨는지는 아래 TOP 자르기가 혼자 정하고 있었다.
  // 그래서 이 둘은 '문턱'이 아니라 '이 증강이 가장 많이 살려 주는 몇 개'를 고르는 순위 규칙임을 이름으로 밝힌다.
  // 값은 바꾸지 않았다 — 무엇이 옳은지 보여 주는 근거가 없는 채로 표시를 흔들지 않는다 (§8.3).
  const SYNERGY_SHOW_TOP = 6;   // 연계로 표시할 최대 개수 (실제로 표시를 정하는 것)
  const SYNERGY_SHOW_MIN = 0.1; // 그 안에서도 이만큼은 올라야 (거의 모두 통과한다)
  // 증강이 규칙으로 '이 아이템을 쓰라' 고 지정한 것(ctx.wanted)은 계산된 연계가 아니라 적힌 것이다.
  // 화면에서도 '🎯 증강에 필요' 로 따로 보여 주므로 연계 표시와 섞지 않는다
  function synergyShow(syn, rows, wanted) {
    const link = rows
      .filter((r) => r.item.kind !== "special" || (wanted && wanted[r.item.name]))
      .filter((r) => syn[r.item.id] && syn[r.item.id].delta > SYNERGY_SHOW_MIN)
      .sort((a, b) => syn[b.item.id].delta - syn[a.item.id].delta)
      .slice(0, SYNERGY_SHOW_TOP).map((r) => r.item.id);
    return new Set(link);
  }

  // ---- 연계 상태: 등급(S~D, 같은 등급 증강끼리의 순위)과 따로 '고른 증강과 실제로 맞는가'를 보여 준다 (2026-10-15 기획)
  // strong 강한 연계 / some 일반 연계 / none 직접 연계 없음 / conflict 효과 충돌 / unsure 판정 불확실
  // 숫자 근거 = 궁합(같이 골랐을 때 가치 − 따로 골랐을 때 가치, 고른 증강 전부 누적). 숫자가 없으면 연계라고 단정하지 않는다
  const LINK_STRONG = SYNERGY_MARK; // 화면 '궁합'과 같은 기준 (가치 ×100 기준 +5)
  const LINK_SOME = 0.01;
  // 강한 연계는 절대값만이 아니라 '혼자일 때 가치보다 이만큼 더' 일 때만: 딜 증강끼리는 서로 곱해져 대부분 +5 를 넘어서,
  // 증강을 2개 고르면 다음 추천 목록이 전부 '🔗 강한 연계'였다 (2026-10-20 피드백 #13: 코르키 증강 2개 39개 → 6개)
  const LINK_STRONG_REL = 0.3;
  const ULT_STATS = ["ultHaste", "ultHasteAdd", "ultRefundEvery", "ultTriggerHaste", "ultTriggerDur", "ultTriggerMs"];
  const setsMelee = (r) => ((r.setsFeatures || {}).add || []).includes("melee");
  const usesUlt = (rules, a) => (effTags(rules, a).ULT || 0) >= 0.6 || ULT_STATS.some((k) => k in (ruleOf(rules, a).statsResolved || {}));
  // 규칙으로 아는 충돌: 한 증강이 다른 증강의 발동·효과를 막는 경우만 (단순히 안 맞는 건 '직접 연계 없음')
  function ruleConflict(a, chosen, rules) {
    const ra = ruleOf(rules, a);
    for (const c of chosen) {
      const rc = ruleOf(rules, c);
      if ((rc.zero || []).includes("ULT") && usesUlt(rules, a)) return `${c.name} 때문에 궁극기를 못 써서 이 증강의 궁극기 효과가 사라져요.`;
      if ((ra.zero || []).includes("ULT") && usesUlt(rules, c)) return `궁극기를 봉인해서 ${c.name}의 궁극기 효과가 사라져요.`;
      for (const [f, to] of Object.entries(ra.convert || {})) {
        if ((rc.convert || {})[to] === f) return `${c.name}의 능력치 환산과 방향이 반대라 서로 효과를 지워요.`;
        if (f === "AS" && (effTags(rules, c).AS || 0) >= 0.6) return `공격 속도가 스킬 가속으로 바뀌어서 ${c.name}의 공격 속도 효과가 사라져요.`;
      }
      if ((rc.convert || {}).AS && (effTags(rules, a).AS || 0) >= 0.6) return `${c.name} 때문에 공격 속도가 스킬 가속으로 바뀌어서 이 증강의 공격 속도 효과가 사라져요.`;
      if (setsMelee(rc) && ra.requires === "ranged") return `${c.name}로 근접이 돼서 원거리 전용 효과가 사라져요.`;
      if (setsMelee(ra) && rc.requires === "ranged") return `근접이 돼서 ${c.name}의 원거리 전용 효과가 사라져요.`;
    }
    return null;
  }
  function linkOf(a, chosen, rules, interaction, numeric, synTag, aloneGain = null) {
    if (!chosen.length) return null;
    const why = ruleConflict(a, chosen, rules);
    if (why) return { kind: "conflict", why };
    // 숫자상 손해(궁합 음수)는 '충돌'이라 하지 않는다: 같이/따로 비교할 때 기준 빌드가 달라 생기는 차이가 섞여 있다.
    // 충돌은 규칙으로 아는 것(궁극기 봉인·반대 환산·근접 전환)만
    const sure = numeric && chosen.every((c) => hasNumbers(c, rules));
    if (interaction != null && interaction >= LINK_STRONG
        && (aloneGain == null || interaction >= LINK_STRONG_REL * Math.max(aloneGain, LINK_STRONG))) return { kind: "strong" };
    if (interaction != null && interaction >= LINK_SOME) return { kind: "some" };
    if (sure) return { kind: "none" };
    // 숫자로 계산이 안 되는 쪽이 있으면 '연계 없음'이라고도 '강한 연계'라고도 하지 않는다
    return { kind: "unsure", hint: synTag > 0 };
  }

  // mode: "total"(같이 골랐을 때 총 가치 + 궁합 보정) / "synergy"(고른 증강과의 궁합만)
  function augmentTiers(augs, itemPool, w, chosen, fixed, rules, champ, statOpts = {}, mode = "total") {
    const synergyMode = mode === "synergy" && chosen.length > 0;
    const withC = numericAugmentGains(augs, itemPool, w, chosen, fixed, rules, champ, statOpts).gains;
    // 따로 골랐을 때도 지표 가중치는 고른 증강 기준으로: 가중치가 다르면 증강끼리 아무 관계가 없어도 궁합이 ±로 나왔다
    // (2026-10-21 칼리스타 판: 광신자 공격 속도 이득은 같은데 떴다, 징크스를 고른 뒤 초당 피해 비중이 줄어 궁합 −0.15 → '충돌'로 한 단계 내림)
    const alone = chosen.length ? numericAugmentGains(augs, itemPool, w, [], fixed, rules, champ, statOpts, chosen).gains : withC;
    const tagged = rankAugments(augs, w, chosen, fixed, champ, rules, itemPool);
    const tagScore = Object.fromEntries(tagged.map((r) => [r.aug.id, r]));
    const out = {};
    const chosenIds = new Set(chosen.map((a) => a.id));
    for (const rarity of [0, 1, 2]) {
      const pool = augs.filter((a) => a.rarity === rarity && !chosenIds.has(a.id));
      // 연계만 보기: 숫자 증강은 궁합(같이 − 혼자), 나머지는 효과 점수 중 시너지로 붙은 부분만
      const inter = (a) => withC[a.id].gain - (alone[a.id] ? alone[a.id].gain : 0);
      const synTag = (a) => ((tagScore[a.id] || {}).parts || []).filter((p) => p.synergy).reduce((t, p) => t + p.value, 0)
        + ((tagScore[a.id] || {}).itemMatch ? 0.3 : 0);
      const num = pool.filter((a) => withC[a.id])
        .sort((x, y) => (synergyMode ? inter(y) - inter(x) : withC[y.id].gain - withC[x.id].gain));
      const rest = pool.filter((a) => !withC[a.id])
        .sort((x, y) => (synergyMode ? synTag(y) - synTag(x) : 0) || (tagScore[y.id]?.score || 0) - (tagScore[x.id]?.score || 0));
      // 정렬 기준 값이 같으면 같은 등급: 예전엔 동점이어도 목록 순서 위치로 잘려 효과 기반의 30.7%가 S/A·B/C 로 갈렸다
      // (2026-10-24 진단 C03: 가렌 효과 점수 0.6 — 폴터가이스트 S · 점멸 2 A · 전환: 골드 A)
      const numKey = (a) => (synergyMode ? inter(a) : withC[a.id].gain);
      const restKey = (a) => `${synergyMode ? synTag(a) : 0}|${tagScore[a.id]?.score || 0}`;
      for (const [list, basis, keyOf] of [[num, "수치", (a) => numKey(a).toFixed(9)], [rest, "효과", restKey]]) {
        const firstAt = {};
        list.forEach((a, i) => { const k = keyOf(a); if (!(k in firstAt)) firstAt[k] = i; });
        list.forEach((a, i) => {
          const pct = (firstAt[keyOf(a)] + 1) / list.length;
          let tier = TIER_CUTS.find(([, cut]) => pct <= cut)[0];
          const sc = tagScore[a.id] || {};
          const g = withC[a.id];
          const reasons = [];
          if (sc.req && !sc.req.met) { tier = "D"; reasons.push("조건 없음"); }
          if (!synergyMode && g && g.gain < 0) { tier = "D"; reasons.push("손해"); }
          const interaction = g && chosen.length && alone[a.id] ? g.gain - alone[a.id].gain : null;
          if (synergyMode && interaction != null && interaction <= 0 && tier !== "D") { tier = "D"; reasons.push("연계 없음"); }
          if (synergyMode && !g && synTag(a) <= 0 && tier !== "D") { tier = "D"; reasons.push("연계 없음"); }
          // 종합 보기에서는 궁합이 크면 한 단계 올리고, 충돌이면 한 단계 내린다 (연계만 보기는 궁합이 이미 기준)
          const order = ["S", "A", "B", "C", "D"];
          if (!synergyMode && interaction != null && tier !== "D") {
            if (interaction >= SYNERGY_MARK) { tier = order[Math.max(0, order.indexOf(tier) - 1)]; reasons.push("궁합"); }
            else if (interaction <= -SYNERGY_MARK) { tier = order[Math.min(4, order.indexOf(tier) + 1)]; reasons.push("충돌"); }
          }
          if (synergyMode && interaction != null && interaction > 0) reasons.push("궁합");
          const link = sc.req && !sc.req.met ? null : linkOf(a, chosen, rules, interaction, !!g, synTag(a), alone[a.id] ? alone[a.id].gain : null);
          // 연계 기준 보기의 S(🔥 강력 추천)는 강한 연계일 때만: 상위 10%라도 연계가 약하면 A (전부 🔥 로 보이지 않게, 피드백 #13·#14)
          if (synergyMode && tier === "S" && !(link && link.kind === "strong")) tier = "A";
          // 규칙으로 아는 충돌(궁극기 봉인 + 궁극기 증강 등)은 숫자에 안 잡히는 경우가 있어 등급도 한 단계 내린다
          if (link && link.kind === "conflict" && link.why && !reasons.includes("충돌")) {
            reasons.push("충돌");
            if (tier !== "D") tier = order[Math.min(4, order.indexOf(tier) + 1)];
          }
          out[a.id] = { tier, pct, basis, gain: g ? g.gain : null, interaction, reasons, link, rank: i + 1, n: list.length, mode: synergyMode ? "synergy" : "total" };
        });
      }
    }
    return out;
  }

  // 아이템 연계: 고른 증강이 있을 때와 없을 때 점수 차이. 클수록 "증강 때문에 좋아진" 아이템
  // 같은 기준(균형)끼리 비교한다: 예전엔 '증강 있음'을 몰빵(챔피언 성향 0.35)으로, '없음'을 균형(1)으로 계산해서
  // 증강 효과가 아니라 기준 차이가 연계 점수로 잡혔다 (2026-10-20: 징크스 + 탄환 세례 → 고속 연사포 −0.93, 라바돈이 연계로 표시)
  function itemSynergy(items, w, chosen, fixed, rules, champ, statOpts = {}) {
    if (!chosen.length) return {};
    // 증강 때문에 오른 점수 = 수치(같은 지표 가중치로 증강 능력치만 넣고 뺀 차이) + 태그(증강 효과와 맞는 태그 가산).
    // 예전엔 '증강 있음'과 '없음'의 지표 가중치가 달라 관계없는 증강도 모든 아이템 점수를 흔들어 가짜 연계(🔗)가 생겼다
    // (2026-10-21 칼리스타 판: '필멸자의 운명·루난 ← 떴다, 징크스', '윤 탈 ← 무한 반복')
    const withA = rankItems(items, w, chosen, fixed, rules, champ, statOpts, "balanced");
    const bare = Object.fromEntries(rankItems(items, w, chosen, fixed, rules, champ, statOpts, "balanced", []).map((r) => [r.item.id, r]));
    const noCtx = Object.fromEntries(rankItems(items, w, [], fixed, rules, champ, statOpts, "balanced").map((r) => [r.item.id, r]));
    const numPart = (r) => (r ? r.score - (r.tagScore || 0) * TAG_K : 0);
    return Object.fromEntries(withA.map((r) => {
      const b = bare[r.item.id], n = noCtx[r.item.id];
      const delta = numPart(r) - numPart(b) + ((r.tagScore || 0) - ((n && n.tagScore) || 0)) * TAG_K;
      return [r.item.id, { delta, score: r.score, reasons: r.reasons, gain: r.gain }];
    }));
  }

  // ---- 계산 결과 기억 (같은 챔피언·증강·아이템·가중치·상대면 다시 계산하지 않는다)
  // 증강 목록·선택지·추천 빌드·게임 화면 표시가 같은 계산을 여러 번 부르고, 게임 연동은 3초마다 다시 그린다.
  // 결과는 읽기 전용으로 쓴다 (부르는 쪽에서 고치면 다음 호출에 그대로 나온다).
  let MEMO_MAX = 40;  // 가벼운 모드(저사양 PC)에선 setMemoMax 로 줄인다
  const memo = new Map();
  const ids = (list) => (list || []).map((x) => x.id);
  // 목록·규칙은 내용(id)으로 구분한다 (길이만 보면 다른 후보 목록에 앞 결과가 나왔다). 규칙은 객체마다 번호 (데이터 갱신)
  const objNo = new WeakMap();
  let objSeq = 0;
  const objId = (o) => (o && typeof o === "object" ? (objNo.get(o) || (objNo.set(o, ++objSeq), objSeq)) : null);
  function memoKey(name, list, w, chosen, fixed, champ, statOpts, extra, rules = null) {
    const T = (typeof Stats !== "undefined" && Stats.TARGET) || {};
    // 상대 회복량(HEAL)도 키에: 치유 감소 아이템의 값이 여기서 나온다. 빠져 있어 회복량만 바뀌면 옛 빌드가 그대로 나왔다 (2026-11-24 B3)
    // 공식 추천 아이템 유무도 키에 (같은 챔피언을 공식 추천 없이 비교하는 점검·테스트가 이전 결과를 돌려받지 않게)
    return JSON.stringify([name, ids(list).join(","), champ && champ.id, (champ && champ.features) || null,
      Boolean(champ && champ.officialItems), champ && champ.similarItems ? champ.similarItems.from.join() : null, ids(chosen), ids(fixed),
      w, statOpts, extra, objId(rules), [T.ARMOR, T.MR, T.HP, T.BONUS_HP, T.HEAL],
      // 아군도 열쇠에 (C9-B): 저항 감소 점수에 아군의 피해 유형·관통·이미 들고 있는 감소가 들어간다
      (typeof Stats !== "undefined" && Stats.allyKey && Stats.allyKey()) || ""]);
  }
  let memoHit = 0, memoMiss = 0;  // 적중률 확인용 (게임 중 성능 점검·테스트에서만 읽는다)
  function remember(key, fn) {
    if (memo.has(key)) {
      const v = memo.get(key);
      memo.delete(key); memo.set(key, v);  // 최근 사용으로
      memoHit++;
      return v;
    }
    memoMiss++;
    const v = fn();
    memo.set(key, v);
    if (memo.size > MEMO_MAX) memo.delete(memo.keys().next().value);
    return v;
  }
  function numericAugmentGains(augs, itemPool, w, chosen, fixed, rules, champ, statOpts = {}, weightsFrom = null) {
    return remember(memoKey("gains", augs, w, chosen, fixed, champ, statOpts, [ids(itemPool).join(","), weightsFrom && ids(weightsFrom)], rules),
      () => numericAugmentGainsRaw(augs, itemPool, w, chosen, fixed, rules, champ, statOpts, weightsFrom));
  }
  // 빌드는 종류(증강 몰빵·균형·변칙)마다 따로 기억한다: 균형만 계산해 둔 뒤 3종을 달라고 하면 균형을 다시 찾던 중복을 없앤다
  function buildConcepts(items, w, chosen, fixed = [], rules = null, champ = null, statOpts = {}, keys = null) {
    return CONCEPTS.filter((c) => !keys || keys.includes(c.key)).map((c) =>
      remember(memoKey("build", items, w, chosen, fixed, champ, statOpts, c.key, rules),
        () => buildConceptsRaw(items, w, chosen, fixed, rules, champ, statOpts, [c.key])[0]));
  }
  const clearMemo = () => { memo.clear(); AOW.clear(); USAGE.clear(); };
  // 적중률: 열쇠가 맞아 다시 계산하지 않은 비율. reset 은 세는 값만 0으로 (기억한 결과는 그대로)
  const memoStats = (reset = false) => {
    const r = { hit: memoHit, miss: memoMiss, size: memo.size, rate: memoHit + memoMiss ? memoHit / (memoHit + memoMiss) : 0 };
    if (reset) { memoHit = 0; memoMiss = 0; }
    return r;
  };
  const setMemoMax = (n) => { MEMO_MAX = n; while (memo.size > MEMO_MAX) memo.delete(memo.keys().next().value); };

  const api = {
    SLOTS, TAG_LABEL, CONCEPTS, profile, scoreAugment, rankAugments, augContext, augStatsOf, ruleOf, metricWeights,
    numericAugmentGains, hasNumbers, augmentTiers, twistSupport, augContribution, ruleConflict, SYNERGY_MARK, SYNERGY_SHOW_TOP, SYNERGY_SHOW_MIN, synergyShow, itemSynergy,
    conceptWeights, conceptMetricWeights, augOutputWeights, augmentUsage, setAugmentOfficial, setOfficialScale, setAugmentDelta, buildConcepts, rankItems, offSlots, scoreItem, setTagSkip, setTraitOverride, setNormMode, setNormMedian, setNormScale, setNumK, normOf, clearMemo, memoStats, setMemoMax, withChosenFeatures, officialWeights, attachSimilar, autoShare, setSimilarK, tieOrder, TIE_BAND, TIER_CUTS, buyNowGains,
  };
  if (typeof module !== "undefined") module.exports = api;
  else root.Scoring = api;
})(this);
