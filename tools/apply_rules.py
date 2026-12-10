# -*- coding: utf-8 -*-
"""계산 규칙만 web/data.json 에 다시 심는다 (v0.1.96 Step 4-C).

왜 있나: 엔진은 rules.json 이 아니라 web/data.json 안에 복사된 rules 를 읽는다.
rules.json 을 고쳐도 build_data.py 를 다시 돌리기 전에는 계산에 반영되지 않는다.
그런데 build_data.py 는 게임 데이터를 새로 받아 와 패치와 만든 시각까지 바뀌므로,
계산 규칙 수정과 데이터 갱신이 한 변경에 섞인다 (Step 4 기획서 §5.2 가 분리하라고 한 것).

그래서 이 도구는 **rules.json 의 items 와 augments 의 효과 규칙만** 옮겨 심는다. 패치·버전·만든 시각·챔피언·아이템·증강은
하나도 건드리지 않는다. 저장 형식도 build_data.py 와 같은 json.dumps(ensure_ascii=False) 를 쓴다.

  python tools/apply_rules.py          규칙을 심는다
  python tools/apply_rules.py --check  무엇이 달라지는지만 보여 준다 (쓰지 않음)
"""
import json, sys, pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
DATA = ROOT / "web" / "data.json"
RULES = ROOT / "rules.json"

data = json.loads(DATA.read_text(encoding="utf-8"))
rules = json.loads(RULES.read_text(encoding="utf-8"))

old = data.get("rules", {}).get("items", {})
new = rules.get("items", {})

changed = [k for k in set(old) | set(new)
           if json.dumps(old.get(k), ensure_ascii=False, sort_keys=True)
           != json.dumps(new.get(k), ensure_ascii=False, sort_keys=True)]

if not changed:
    print("바뀐 아이템 규칙이 없습니다. (칼바람 보정 덮어쓰기는 그대로 진행합니다)")

if changed:
    print("바뀐 아이템 규칙 %d개: %s" % (len(changed), ", ".join(sorted(changed))))
for k in sorted(changed):
    a, b = old.get(k), new.get(k)
    if a is None:
        print("  + %s (새 규칙)" % k)
    elif b is None:
        print("  - %s (규칙 삭제)" % k)
    else:
        for f in sorted(set(a) | set(b)):
            if json.dumps(a.get(f), ensure_ascii=False, sort_keys=True) != json.dumps(b.get(f), ensure_ascii=False, sort_keys=True):
                print("  ~ %s . %s" % (k, f))

if "--check" in sys.argv:
    print("\n--check 라서 쓰지 않았습니다.")
    sys.exit(0)

# 챔피언·증강 규칙은 build_data.py 의 함수를 그대로 쓴다 (손으로 옮겨 적으면 빌드와 어긋난다)
KIWI = ROOT / ".cache" / "kiwi.bin.json"
KIWI_OK = KIWI.exists()
if KIWI_OK:
    sys.argv = [sys.argv[0], "--no-preview"]          # build_data 가 argv 를 본다
    import build_data

before = dict(data)
data["rules"]["items"] = new
# 엔진은 rules 가 아니라 item.passiveStats 를 읽는다 (web/stats.js). build_data.py 와 같게 규칙의 stats 를 그대로 옮긴다.
moved = 0
moved_bv = []
for it in data.get("items", []):
    rule = new.get(it.get("name"))
    if rule is None:
        continue
    st = rule.get("stats")
    if st is None:
        continue
    if it.get("passiveStats") != st:
        it["passiveStats"] = st
        moved += 1
    # 화면 '근거' 줄도 빌드와 같게 만든다 (build_data.py 2051 과 같은 호출).
    # 안 만들면 tests/test_python.py 의 '규칙이 데이터에 그대로 들어갔나' 검사가 어긋난다
    if KIWI_OK:
        _warn = []
        bv = build_data.rule_basis(rule, st, (it.get("passiveHtml") or "") + it.get("desc", ""), _warn, it["name"])
        if it.get("basisView") != bv:
            it["basisView"] = bv
            moved_bv.append(it["name"])
print("item.passiveStats 를 고친 아이템: %d개" % moved)
if moved_bv:
    print("아이템 근거 줄을 고친 아이템: %s" % ", ".join(moved_bv))

# 칼바람 전용 보정 덮어쓰기 (item_fixes.json): 자동으로 뽑힌 효과가 협곡 값을 쓰는 자리를 칼바람 값으로
FIXES = ROOT / "item_fixes.json"
fixed = 0
if FIXES.exists():
    table = json.loads(FIXES.read_text(encoding="utf-8")).get("items", {})
    for it in data.get("items", []):
        for spec in table.get(it.get("name"), []):
            for e in it.get("effects", []):
                if e.get("name") != spec["effect"]:
                    continue
                for path_ in spec.get("unset", []):
                    node, key = e, path_
                    if "." in path_:
                        head, key = path_.split(".", 1)
                        node = e.get(head) or {}
                    node.pop(key, None)
                for path_, val in spec.get("set", {}).items():
                    node, key = e, path_
                    if "." in path_:
                        head, key = path_.split(".", 1)
                        node = e.setdefault(head, {})
                    if isinstance(val, list):
                        node[key] = val                      # 이미 배열이면 그대로 (두 번 돌려도 같은 결과)
                    elif isinstance(node.get(key), list):
                        node[key] = [val]
                    else:
                        node[key] = val
                fixed += 1
print("칼바람 보정을 덮어쓴 효과: %d개" % fixed)

# 챔피언 특징 중 설명 글에서 뽑는 것(build_data FEATURES)에 '새로 생긴 이름'만 채운다.
# 데이터에 한 명도 없는 특징만 건드린다 — 이미 있는 특징은 빌드가 본 글과 여기 글(data.json 안 설명)이
# 조금 달라서 어긋날 수 있다 (2026-12-10: 나피리 summon 이 사라지고 르블랑에 생겼다). 빼지도 않는다.
if KIWI_OK:
    import re as _re
    _plain = lambda h: _re.sub(r"<[^>]+>", "", h or "")
    have = set()
    for c in data["champions"]:
        have |= set(c.get("features") or [])
    fresh = [f for f in build_data.FEATURES if f not in have]
    feat_hit = []
    if fresh:
        for c in data["champions"]:
            if not c.get("spells"):
                continue
            texts = [_plain((c.get("passive") or {}).get("tooltip") or (c.get("passive") or {}).get("desc"))]
            texts += [_plain(sp.get("tooltip") or sp.get("desc")) for sp in c["spells"]]
            add = [f for f in fresh if any(_re.search(build_data.FEATURES[f], t) for t in texts)]
            if add:
                c["features"] = sorted(set(c.get("features") or []) | set(add))
                feat_hit.append(c["name"])
        print("새 챔피언 특징(%s)을 채운 자리: %d명" % (", ".join(fresh), len(feat_hit)))

# 챔피언 특징 이름표(rules.features): 화면 '쓰는 법' 한 줄이 여기서 이름을 읽는다
if rules.get("features") and data["rules"].get("features") != rules["features"]:
    data["rules"]["features"] = rules["features"]
    print("챔피언 특징 이름표를 반영했습니다")

# 계산에 넣지 않은 효과 목록 (rules.uncounted): 그대로 옮긴다. 빌드(build_data)는 rules 를 통째로 넣는다
if rules.get("uncounted") is not None and data["rules"].get("uncounted") != rules["uncounted"]:
    data["rules"]["uncounted"] = rules["uncounted"]
    print("계산에 넣지 않은 효과 목록을 반영했습니다: %d건" % len(rules["uncounted"]))

# 챔피언 규칙 중 통째로 덮어쓰는 것 (build_data.py 1798~1804 와 같다): 한타 기준 능치·스킬 효과,
# 공격 속도 상한·고정. 효과 목록을 그 자리에서 고치는 규칙(effectTarget·dropEffects·spellCd)은 여러 번
# 돌리면 겹쳐 쌓일 수 있어 여기서 다루지 않는다 — 그건 빌드로만 반영한다.
ch_hit = []
for c in data["champions"]:
    rc = rules.get("champions", {}).get(c["id"])
    if not rc:
        continue
    # fightStats 는 통째로 바꾸지 않고 규칙에 있는 항목만 덮는다. 빌드가 규칙에 없는 항목을 덧붙이기
    # 때문이다 (스킬에서 뽑은 자기 공격 속도 AS: 카이사 0.5333·코그모 0.25). 통째로 바꿨더니 그 둘이
    # 날아갔다 (2026-12-10). 그래서 규칙에서 항목을 뺀 것은 여기로는 반영되지 않는다 — 그건 빌드로만.
    if rc.get("fight"):
        dst = c.setdefault("fightStats", {})
        for k, v in rc["fight"].items():
            if dst.get(k) != v:
                dst[k] = v
                ch_hit.append(c["name"] + " fight." + k)
    for key, dst in (("asCap", "asCapLv"), ("asFixed", "asFixed")):
        if rc.get(key) and c.get(dst) != rc[key]:
            c[dst] = rc[key]
            ch_hit.append(c["name"] + " " + dst)
# 아군 지원 효과를 더하거나 뺐으면 회복·보호막 특성(= 아군을 돕는 스킬·패시브 수 × 0.4)도 다시 센다.
# 빌드가 fightStats 뒤에 하는 일이라 여기서도 해야 한다 (tests/scale.test.js 가 데이터와 엔진 계산을 맞대 본다)
if ch_hit and KIWI_OK:
    for c in data["champions"]:
        if not c.get("spells") or "allysupport" not in (c.get("features") or []):
            continue
        v = build_data.ally_healshield_trait(c)
        if (c.get("traits") or {}).get("HEALSHIELD", 0) != v:
            c.setdefault("traits", {})["HEALSHIELD"] = v
            ch_hit.append(c["name"] + " traits.HEALSHIELD=" + str(v))
print("챔피언 규칙을 반영한 자리: %d곳%s" % (len(ch_hit), (" — " + ", ".join(ch_hit[:8])) if ch_hit else ""))

# 증강 효과 규칙 (rules.augments[*].effects): build_data.py 의 rule_effects 를 그대로 쓴다.
# 수치는 캐시해 둔 게임 원본(kiwi.bin.json)에서 읽으므로 손으로 적은 값이 아니다 (패치를 따라간다).
aug_warn = []
if KIWI_OK:
    kiwi = json.loads(KIWI.read_text(encoding="utf-8"))
    aug_data = {v["AugmentNameId"]: v for v in kiwi.values()
                if isinstance(v, dict) and v.get("__type") == "AugmentData"}
    aug_spells = {n: (kiwi.get(a.get("RootSpell", ""), {}) or {}).get("mSpell", {}) for n, a in aug_data.items()}
    # rules.augments 를 통째로 덮어쓰면 빌드가 만들어 둔 statsResolved·basisView·auto·model·items·wikiCheck 가
    # 사라진다 (2026-12-10: 132개 증강에서 날아가 골드·프리즘 추천까지 바뀌었다). 규칙에 있는 항목만 덮고,
    # 빌드가 붙인 항목은 그대로 둔 뒤 statsResolved 만 규칙에서 다시 푼다
    build_data.resolve_rule_stats(rules, aug_spells)
    # statsResolved 는 두 군데서 온다: rules.json 의 stats 를 푼 값, 그리고 설명에서 자동으로 뽑은 값(auto).
    # 규칙에 stats 가 없으면 자동으로 뽑은 값이므로 그대로 둔다 (2026-12-10: 꽃피는 새벽의 검 업그레이드의
    # 공격 속도 100% 가 날아가 케일 초당 피해가 146 → 89 로 떨어졌다)
    KEEP = ("basisView", "auto", "model", "items", "wikiCheck")
    dst = data["rules"].setdefault("augments", {})
    for aid, r in rules.get("augments", {}).items():
        old_e = dst.get(aid) or {}
        keep = {k: v for k, v in old_e.items() if k in KEEP}
        if not r.get("stats") and "statsResolved" in old_e:
            keep["statsResolved"] = old_e["statsResolved"]
        dst[aid] = {**r, **keep}
# 퀘스트 보상(questReward): 재료가 보상 아이템으로 바뀌는 퀘스트 증강.
# 보상 능력치 − 재료 능력치 를 미리 계산해 questRewardDelta 로 넣는다 (엔진은 아이템 목록을 모른다).
# 재료에 고유 효과(_effects)가 있으면 그 효과가 사라지는 것을 뺄 수 없으므로 여기서 거부한다 —
# 그런 퀘스트는 rules.uncounted 에 적어 둔다 (궁극의 히드라).
def _item_by_name(name):
    for i in data["items"]:
        if i["name"] == name:
            return i
    return None

qr_hit = []
for aid, rule in (rules.get("augments") or {}).items():
    qr = (rule or {}).get("questReward")
    if not qr:
        continue
    reward = _item_by_name(qr["item"])
    mats = [_item_by_name(n) for n in (rule.get("items") or [])]
    assert reward and all(mats), "%s: 보상·재료 아이템을 데이터에서 못 찾음" % aid
    for m in mats:
        assert not ((m.get("passiveStats") or {}).get("_effects") or m.get("effects")), \
            "%s: 재료 %s 에 고유 효과가 있어 뺄 수 없음 — uncounted 로 옮기세요" % (aid, m["name"])
    delta = {}
    def _add(d, sign):
        for k, v in (d or {}).items():
            if k == "_effects" or not isinstance(v, (int, float)):
                continue
            delta[k] = delta.get(k, 0) + sign * v
    _add(reward.get("stats"), 1)
    _add(reward.get("passiveStats"), 1)
    for m in mats:
        _add(m.get("stats"), -1)
        _add(m.get("passiveStats"), -1)
    delta = {k: round(v, 6) for k, v in delta.items() if abs(v) > 1e-9}
    dst = data["rules"].setdefault("augments", {}).setdefault(aid, {})
    if dst.get("questRewardDelta") != delta or dst.get("questReward") != qr:
        dst["questReward"] = qr
        dst["questRewardDelta"] = delta
        qr_hit.append("%s → %s %s" % (aid, qr["item"], delta))
if qr_hit:
    print("퀘스트 보상을 계산했습니다: " + " · ".join(qr_hit))

    # 규칙에 아예 없는 증강(자동으로만 만들어진 것)은 손대지 않는다
    before_fx = {a["id"]: json.dumps(a.get("effects"), ensure_ascii=False, sort_keys=True) for a in data["augments"]}
    # build_data.py 1988~1994 와 같은 순서로 전부 부른다. rule_effects 만 부르면 다른 규칙이 붙여 둔
    # 재사용 대기시간·발동 횟수가 날아간다 (2026-12-10: 장갑 충격이 대기시간 10초를 잃었다)
    build_data.rule_drop_effects(rules, data["augments"], aug_warn)
    build_data.rule_effects(rules, aug_spells, data["augments"], aug_warn)
    build_data.rule_effect_cooldowns(rules, aug_spells, data["augments"], aug_warn)
    build_data.rule_effect_counts(rules, aug_spells, data["augments"], aug_warn)
    build_data.rule_effect_crit_below(rules, aug_spells, data["augments"], aug_warn)
    build_data.prune_target_hp_tags(rules, data["augments"])
    hit = [a["id"] for a in data["augments"]
           if json.dumps(a.get("effects"), ensure_ascii=False, sort_keys=True) != before_fx[a["id"]]]
    print("증강 효과 규칙을 반영한 증강: %d개%s" % (len(hit), (" — " + ", ".join(hit)) if hit else ""))
    for w in aug_warn:
        print("  [경고]", w)
else:
    print("[건너뜀] .cache/kiwi.bin.json 이 없어 증강 효과 규칙은 반영하지 못했습니다")
# 패치 정보가 그대로인지 확인하고 쓴다
for key in ("version", "dataVersion", "builtAt"):
    assert data.get(key) == before.get(key), "패치 정보가 바뀌었습니다: " + key
DATA.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
print("\nweb/data.json 에 심었습니다 (패치 %s · 만든 때 %s 그대로)" % (data.get("version"), data.get("builtAt")))
