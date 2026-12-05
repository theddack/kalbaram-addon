"""배포 데이터(web/data.json)가 지금 규칙·버전과 맞는지 본다. 빌드 앞에서 막는 용도 (v0.1.96 P5).

    python tools/data_check.py            맞으면 조용히 0, 틀리면 까닭을 찍고 1

왜 있나: build_data.py 가 중간에 죽어도 옛 web/data.json 이 그대로 남아 있으면
빌드가 그걸 그대로 담아 '규칙은 고쳤는데 프로그램에는 안 들어간' EXE 가 나온다
(2026-12-05 v0.1.96 P5 에 실제로 그럴 뻔했다). 그래서 담기 전에 세 가지를 본다:
  1 web/data.json 이 있고 제대로 읽히나
  2 그 안에 적힌 규칙 지문(rulesHash)이 지금 rules.json 과 같은가 — 칸이 지워진 것까지 잡는다
  3 쓴 규칙이 그대로 들어 있나 (지문이 없는 옛 데이터용 · 어디가 다른지 짚어 준다)
"""
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def rules_hash(rules):
    """build_data.py 의 같은 이름 함수와 같은 계산 (칸 순서·줄 끝에 안 흔들린다)"""
    return hashlib.sha256(json.dumps(rules, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()[:16]


def missing(src, out_, path, acc):
    """rules.json 에 쓴 것(src)이 배포 데이터의 규칙(out_)에 그대로 들어 있나. 빌드가 더한 칸은 봐준다"""
    if isinstance(src, dict):
        if not isinstance(out_, dict):
            acc.append(path)
            return
        for k, v in src.items():
            if k not in out_:
                acc.append(f"{path}.{k} 없음")
            else:
                missing(v, out_[k], f"{path}.{k}", acc)
    elif src != out_:
        acc.append(f"{path} 다름")


def problems(root=ROOT):
    data_f, rules_f = root / "web" / "data.json", root / "rules.json"
    out = []
    if not data_f.exists():
        return [f"배포 데이터가 없어요: {data_f} — python build_data.py 를 먼저 돌리세요"]
    try:
        d = json.loads(data_f.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        return [f"배포 데이터를 못 읽어요: {e}"]
    if not rules_f.exists():
        return ["rules.json 이 없어요"]
    rules = json.loads(rules_f.read_text(encoding="utf-8"))
    got = d.get("rules")
    if got is None:
        out.append("배포 데이터 안에 규칙이 없어요 (옛 형식이거나 빌드가 중간에 끊겼어요)")
    else:
        # 담긴 규칙은 rules.json 에 빌드가 계산한 칸(statsResolved·basisView …)을 더한 것이다.
        # 그래서 '같은가'가 아니라 '쓴 것이 그대로 들어 있는가'를 본다
        miss = []
        missing(rules, got, "rules", miss)
        if miss:
            out.append("rules.json 수정이 배포 데이터에 안 들어갔어요 (" + " / ".join(miss[:5])
                       + (f" 외 {len(miss) - 5}곳" if len(miss) > 5 else "")
                       + ") — python build_data.py 를 다시 돌리세요")
    want = rules_hash(rules)
    have = d.get("rulesHash")
    if have is None:
        out.append("배포 데이터에 규칙 지문(rulesHash)이 없어요 — 옛 빌드예요. python build_data.py 를 다시 돌리세요")
    elif have != want:
        out.append(f"배포 데이터의 규칙 지문이 달라요 ({have} ≠ {want}) — rules.json 이 바뀐 뒤 다시 안 만들었어요")
    for k in ("version", "dataVersion"):
        if not d.get(k):
            out.append(f"배포 데이터에 {k} 가 없어요")
    return out


def main():
    bad = problems()
    for b in bad:
        print("  [데이터 점검]", b)
    if bad:
        print("  → 옛 데이터로 EXE 를 만들지 않도록 빌드를 멈춥니다")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
