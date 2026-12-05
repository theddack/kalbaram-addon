"""실사용 기록으로 화면 안내의 안정성과 전환 속도를 잰다 (v0.1.96 P5).

    python tools/ui_measure.py [기록폴더]        기본: %LOCALAPPDATA%/칼바람증강Addon/logs/games
    python tools/ui_measure.py --since 20261206  그 뒤 판만 (수정 전후를 가를 때)

재는 것 — 모두 '바뀐 그 순간'만 남은 기록에서 세기 때문에 추정이 아니라 실측이다:
  1 안내 상자 글이 몇 번 바뀌었나 (boxchange, 없으면 shown 으로 되짚음)
  2 안내 상자의 최대 크기와 높이가 몇 번 오르내렸나 (drawn.where, 1920x1080 환산)
  3 증강을 누른 뒤 카드 팁이 사라지기까지 / 아이템 추천이 뜨기까지 (pickflow) — 따로
  4 리롤·선택 실패로 팁이 되돌아온 횟수 (pickflow.back)
  5 기록 용량: 판당 바이트와 이벤트 종류별 몫
"""
import json
import re
import os
import sys
from pathlib import Path

W, H = 1920, 1080  # 비율을 사람이 읽는 크기로 바꿀 때 쓰는 기준 화면


def games(base, since=None):
    for d in sorted(p for p in Path(base).iterdir() if p.is_dir()):
        if since and d.name < since:
            continue
        f = d / "events.json"
        if f.exists():
            try:
                yield d, json.loads(f.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                pass


def mid(a):
    a = sorted(a)
    return a[len(a) // 2] if a else None


def pct(a, q):
    a = sorted(a)
    return a[min(len(a) - 1, int(len(a) * q))] if a else None


# ── v0.1.96 P5 수정 효과 되짚기 (옛 기록 × 지금 규칙) ─────────────────────────
# 옛 판(수정 전)에 적힌 상자 글에 지금 규칙을 입혀, 같은 판이 지금 코드였다면 몇 번 흔들렸을지 센다.
#   · 확인용 줄(산 아이템·고른 증강)은 기본 상자에서 빠진다 (자세히에서만)
#   · 💰 줄에 가진 골드를 넣지 않는다 (1~2초마다 바뀌어 글이 계속 달라졌다)
#   · 💰 줄은 살 것이 없어도 사라지지 않는다 (모으는 중 → …)
#   · 적 조언의 비율은 거친 단위(10%)로
# 새 판을 받지 않고도 고친 효과를 가늠하려는 것이다. 실제 값은 v0.1.96 판을 새로 기록해 다시 재야 한다.
MORE_HEAD = ("산 아이템", "고른 증강")


def as_now(box):
    """옛 상자 글 한 벌을 지금 규칙대로 고친 모습으로"""
    out = []
    for line in box:
        line = str(line)
        if line.startswith(MORE_HEAD):
            continue
        if line.startswith("💰"):
            line = re.sub(r"\s*[·(][^)]*기준\)?", "", line)
        line = re.sub(r"(\d+)%", lambda m: "%d%%" % (round(int(m.group(1)) / 10) * 10), line)
        out.append(line)
    if not any(l.startswith("💰") for l in out):
        out.append("💰 모으는 중")
    return out


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    since = None
    if "--since" in sys.argv:
        since = sys.argv[sys.argv.index("--since") + 1]
    base = args[0] if args else os.path.join(os.environ.get("LOCALAPPDATA", ""), "칼바람증강Addon", "logs", "games")
    if not Path(base).is_dir():
        print(f"기록 폴더가 없어요: {base}")
        return 1

    n_games = 0
    box_changes = 0          # 상자 글이 실제로 달라진 횟수
    line_changes = 0         # 줄 수가 달라진 횟수 (= 상자 높이가 바뀌는 자리)
    box_src = "boxchange"
    widths, heights = [], []
    h_up = h_down = 0
    tips, buys, lags, backs = [], [], [], []
    first_tip, rest_tip = [], []
    sizes, by_kind = [], {}
    was_box = now_box = was_line = now_line = 0
    size_was, size_now = [], []

    for d, ev in games(base, since):
        n_games += 1
        sizes.append((d / "events.json").stat().st_size)
        prev_h = None
        prev_box = None
        prev_raw = prev_now = None
        nth = 0
        has_boxchange = any(e.get("kind") == "boxchange" for e in ev)
        for e in ev:
            k = e.get("kind")
            by_kind[k] = by_kind.get(k, 0) + len(json.dumps(e, ensure_ascii=False).encode("utf-8"))
            if k == "boxchange":
                box_changes += 1
                a, b = e.get("lines") or [0, 0]
                if a != b:
                    line_changes += 1
            elif k == "shown" and not has_boxchange:
                box_src = "shown (옛 기록)"
                cur = tuple(e.get("box") or [])
                if cur and prev_box is not None and cur != prev_box:
                    box_changes += 1
                    if len(cur) != len(prev_box):
                        line_changes += 1
                if cur:
                    prev_box = cur
            if k == "shown" and e.get("box"):
                cur_n = [str(l) for l in e["box"]]
                cur_w = as_now(cur_n)
                if prev_now is not None:
                    if cur_n != prev_raw:
                        was_box += 1
                    if cur_w != prev_now:
                        now_box += 1
                    if len(cur_n) != len(prev_raw):
                        was_line += 1
                    if len(cur_w) != len(prev_now):
                        now_line += 1
                size_was.append(len(cur_n))
                size_now.append(len(cur_w))
                prev_raw, prev_now = cur_n, cur_w
            elif k == "drawn" and e.get("where") and "카드" not in (e.get("kinds") or ""):
                x0, y0, x1, y1 = e["where"]
                widths.append(round((x1 - x0) * W))
                hh = round((y1 - y0) * H)
                heights.append(hh)
                if prev_h is not None and hh != prev_h:
                    if hh > prev_h:
                        h_up += 1
                    else:
                        h_down += 1
                prev_h = hh
            elif k == "pickflow":
                nth += 1
                if e.get("tip") is not None:
                    (first_tip if nth == 1 else rest_tip).append(e["tip"])
                    tips.append(e["tip"])
                if e.get("buy") is not None:
                    buys.append(e["buy"])
                if e.get("lag") is not None:
                    lags.append(e["lag"])
                backs.append(e.get("back") or 0)

    if not n_games:
        print(f"판 기록이 없어요: {base}" + (f" (--since {since})" if since else ""))
        return 1

    print(f"기록 {n_games}판 · {base}" + (f" · {since} 이후" if since else ""))
    print(f"\n1) 안내 상자 글 바뀜 [{box_src}]")
    print(f"   전체 {box_changes}회 · 판당 {box_changes / n_games:.0f}회")
    print(f"   그중 줄 수까지 바뀐 것 {line_changes}회 · 판당 {line_changes / n_games:.0f}회")

    if widths:
        print(f"\n2) 안내 상자 크기 ({W}x{H} 환산, 카드 제외 {len(widths)}번 그림)")
        print(f"   가로 {min(widths)}~{max(widths)}px (가운데 {mid(widths)})")
        print(f"   세로 {min(heights)}~{max(heights)}px (가운데 {mid(heights)})  ← 최대 높이")
        print(f"   높이 바뀜 {h_up + h_down}회 (커짐 {h_up} · 줄어듦 {h_down}) · 판당 {(h_up + h_down) / n_games:.0f}회")
        print(f"   화면에서 차지하는 몫: 최대 {max(widths) * max(heights) / (W * H) * 100:.1f}%")

    if tips or buys:
        print(f"\n3) 증강을 누른 뒤 (pickflow {len(backs)}건)")
        for name, a in (("카드 팁 사라짐", tips), ("아이템 추천 표시", buys)):
            if a:
                print(f"   {name}: 가운데 {mid(a):.1f}초 · 평균 {sum(a) / len(a):.1f}초 · P95 {pct(a, 0.95):.1f}초 · 최대 {max(a):.1f}초")
        if lags:
            print(f"   팁 사라짐 → 아이템 추천 사이: 가운데 {mid(lags):.1f}초 · 평균 {sum(lags) / len(lags):.1f}초 · 최대 {max(lags):.1f}초")
            print("     (이 값이 크면 '팁만 빨리 사라지고 아이템 추천은 그대로 늦다'는 뜻이다)")
        if first_tip:
            print(f"   첫 증강 팁: n={len(first_tip)} 가운데 {mid(first_tip):.1f}초 · 최대 {max(first_tip):.1f}초")
        if rest_tip:
            print(f"   이후 증강 팁: n={len(rest_tip)} 가운데 {mid(rest_tip):.1f}초 · 최대 {max(rest_tip):.1f}초")
        print(f"\n4) 리롤·선택 실패로 팁이 돌아온 횟수: 합계 {sum(backs)}회 · 돌아온 적 있는 선택 {sum(1 for b in backs if b)}건")
    else:
        print("\n3) pickflow 기록이 없어요 (v0.1.96 P5 앞 판이거나 증강 선택 전)")

    if size_was:
        print(f"\n6) v0.1.96 P5 수정 효과 되짚기 (옛 기록 {len(size_was)}번 그림에 지금 규칙을 입혀 다시 셈)")
        aw, an = sum(size_was) / len(size_was), sum(size_now) / len(size_now)
        print(f"   기본 상자 줄 수: 평균 {aw:.2f} → {an:.2f}줄 ({(1 - an / aw) * 100:.1f}% 줄어듦) · 최대 {max(size_was)} → {max(size_now)}줄")
        if was_box:
            print(f"   상자 글 바뀜: {was_box} → {now_box}회 ({(1 - now_box / was_box) * 100:.1f}% 줄어듦)")
        if was_line:
            print(f"   줄 수 바뀜(높이가 움직임): {was_line} → {now_line}회 ({(1 - now_line / was_line) * 100:.1f}% 줄어듦)")
        print("   옛 글에 지금 규칙을 입힌 값이다. 실제 값은 v0.1.96 판을 새로 기록해 다시 재야 한다")
    print(f"\n5) 기록 용량")
    print(f"   events.json 판당 가운데 {mid(sizes) / 1024:.0f}KB · 최대 {max(sizes) / 1024:.0f}KB")
    tot = sum(by_kind.values()) or 1
    top = sorted(by_kind.items(), key=lambda x: -x[1])[:8]
    for k, v in top:
        print(f"   {str(k):12s} {v / 1024 / n_games:7.1f}KB/판 ({v / tot * 100:4.1f}%)")
    new = sum(by_kind.get(k, 0) for k in ("boxchange", "pickflow", "reclog"))
    print(f"   v0.1.96 에서 더한 기록(boxchange·pickflow·reclog): {new / 1024 / n_games:.1f}KB/판 ({new / tot * 100:.1f}%)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
