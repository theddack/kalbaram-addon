# -*- coding: utf-8 -*-
"""계산 규칙만 web/data.json 에 다시 심는다 (v0.1.96 Step 4-C).

왜 있나: 엔진은 rules.json 이 아니라 web/data.json 안에 복사된 rules 를 읽는다.
rules.json 을 고쳐도 build_data.py 를 다시 돌리기 전에는 계산에 반영되지 않는다.
그런데 build_data.py 는 게임 데이터를 새로 받아 와 패치와 만든 시각까지 바뀌므로,
계산 규칙 수정과 데이터 갱신이 한 변경에 섞인다 (Step 4 기획서 §5.2 가 분리하라고 한 것).

그래서 이 도구는 **rules.json 의 items 만** 옮겨 심는다. 패치·버전·만든 시각·챔피언·아이템·증강은
하나도 건드리지 않는다. 저장 형식도 build_data.py 와 같은 json.dumps(ensure_ascii=False) 를 쓴다.

  python tools/apply_rules.py          규칙을 심는다
  python tools/apply_rules.py --check  무엇이 달라지는지만 보여 준다 (쓰지 않음)
"""
import json, sys, pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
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

before = dict(data)
data["rules"]["items"] = new
# 엔진은 rules 가 아니라 item.passiveStats 를 읽는다 (web/stats.js). build_data.py 와 같게 규칙의 stats 를 그대로 옮긴다.
moved = 0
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
print("item.passiveStats 를 고친 아이템: %d개" % moved)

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
# 패치 정보가 그대로인지 확인하고 쓴다
for key in ("version", "dataVersion", "builtAt"):
    assert data.get(key) == before.get(key), "패치 정보가 바뀌었습니다: " + key
DATA.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
print("\nweb/data.json 에 심었습니다 (패치 %s · 만든 때 %s 그대로)" % (data.get("version"), data.get("builtAt")))
