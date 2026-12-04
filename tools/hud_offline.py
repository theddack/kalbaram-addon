"""저장된 증강 칸 그림(hudarea_*.png)으로 증강 칸 읽기를 다시 재 본다 — 게임을 켜지 않고.

    python tools/hud_offline.py            기록 폴더 전체
    python tools/hud_offline.py --dir <폴더>
    python tools/hud_offline.py --plain    자리 다듬기를 끄고 (v0.1.95 와 같은 조건) — 수정 전후 비교용

한 판에 한 장씩 저장되는 그림이다 (첫 선택 화면 직후, 화면 아래 가운데 띠).
정답은 그 시각까지 고른 증강이고, 경기 결과(eog)로 확인한다.
비교 대상은 실제 앱과 같게 **그 판 선택 화면에 떴던 증강만** 쓴다 (augocr 가 그렇게 추린다).

세는 법
  맞음    정답 증강을 그대로 읽음
  오인식  다른 증강을 읽음 (가장 나쁜 쪽: 틀린 것을 확인으로 올린다)
  미확정  아무것도 못 읽음 (또는 묶음을 못 가림) — 틀린 것을 올리지는 않는다
  칸 없음 능력치 창이 증강 칸 자리를 차지해 칸 자체가 화면에 없음 (읽을 것이 없으니 '미확정'이 맞는 답)
"""
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import augocr  # noqa: E402
import hudicons  # noqa: E402

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

DEFAULT_DIRS = [Path(r"E:/Downloads/06.Up/칼바람증강Addon/data/logs/games"), ROOT / ".cache" / "games"]
# 저장된 그림을 눈으로 보고 가린 것: 이 판들만 증강 칸이 화면에 있었다.
# 나머지 판은 같은 자리를 능력치 창(공격력·방어력… 숫자 상자)이 차지하고 있어 증강 칸이 아예 없다 (v0.1.96 P1)
GRID_SHOWN = {"20261129_223347_Volibear", "20261129_225421_KogMaw", "20261129_230135_Zaahen"}


def read_one(gdir, plain=False):
    import numpy as np
    from PIL import Image
    ev = json.loads((gdir / "events.json").read_text(encoding="utf-8"))
    ha = next((e for e in ev if e.get("kind") == "hudarea"), None)
    if not ha or not (gdir / ha["image"]).exists():
        return None
    gw, gh = ha["window"]
    offered = {n for e in ev if e.get("kind") == "offers" and e.get("t") <= ha["t"]
               for n in (e.get("offers") or []) if n}
    truth = [e.get("picked") for e in ev if e.get("kind") == "picked" and e.get("t") <= ha["t"] and e.get("picked")]
    eog = next((e for e in ev if e.get("kind") == "eog"), None)
    real = set(eog.get("augments") or []) if eog else set()
    truth = [n for n in truth if not real or n in real]  # 경기 결과에 없는 것은 기록이 틀린 것이라 정답으로 쓰지 않는다
    names = {a["id"]: a["name"] for a in json.loads((ROOT / "web" / "data.json").read_text(encoding="utf-8"))["augments"]}
    if not truth and real:
        truth = [sorted(real)[0]] if len(real) == 1 else []
    nm = {i: n for i, n in names.items() if n in offered}
    if not nm:
        return None
    img = np.asarray(Image.open(gdir / ha["image"]).convert("RGB"), dtype=np.uint8)
    tpl = hudicons.Templates(str(ROOT / "web" / "icons" / "augment"), nm)
    t1 = time.time()
    line = hudicons.grid_line(np, img, gh, tuple(ha.get("box") or (0.12, 0.80, 0.70, 1.0)))        # 칸 격자 가로선 세기 (P2: 능력치 창이면 찾기를 건너뛴다)
    line_ms = (time.time() - t1) * 1000
    t0 = time.time()
    rows = []
    for s in hudicons.SIZES:
        hits = hudicons.find_icons(tpl, img, max(hudicons.GRID, s * gh))
        if hits:
            rows.append((float(np.mean([h[1] for h in hits])), s, hits))
    ms = (time.time() - t0) * 1000
    rows.sort(key=lambda r: -r[0])
    hits = rows[0][2] if rows else []
    groups = [h[0] for h in hits]
    best = {h[0]: h[1] for h in hits}
    ids, unsure = augocr.resolve_groups(groups, names, offered, [best.get(g, 0.0) for g in groups])
    got = [names.get(i, i) for i in ids]
    return {"game": gdir.name, "truth": truth, "got": got, "unsure": unsure, "ms": ms,
            "line": line, "line_ms": line_ms, "skip": 0 < line < hudicons.GRID_LINE,
            "shown": gdir.name in GRID_SHOWN, "scores": [round(h[1], 3) for h in hits]}


def main(argv):
    plain = "--plain" in argv
    dirs = []
    while "--dir" in argv:
        i = argv.index("--dir")
        dirs.append(Path(argv[i + 1]))
        del argv[i:i + 2]
    if plain:  # 자리 다듬기를 끈다 (v0.1.95 와 같은 조건)
        hudicons.REFINE_NEAR = -1.0
    targets = []
    for d in dirs or DEFAULT_DIRS:
        if d.exists():
            targets += sorted(p for p in d.iterdir() if p.is_dir())
    if not targets:
        print("기록 폴더를 못 찾았어요. --dir 로 알려 주세요.")
        return 1
    print(f"자리 다듬기: {'끔 (수정 전)' if plain else '켬'}")
    rows = [r for r in (read_one(p) for p in targets) if r]
    n = {"맞음": 0, "오인식": 0, "미확정": 0}
    for r in rows:
        if r["got"] and sorted(r["got"]) == sorted(r["truth"]):
            r["판정"] = "맞음"
        elif r["got"]:
            r["판정"] = "오인식"
        else:
            r["판정"] = "미확정"
        n[r["판정"]] += 1
        mark = "칸 보임" if r["shown"] else "칸 없음"
        print(f"  {r['game']:30s} {mark} {r['판정']:6s} 정답 {str(r['truth']):24s} 읽음 {str(r['got']):24s}"
              f" 못 가림 {len(r['unsure'])} {r['ms']:5.0f}ms 칸선 {r['line']:5.1f}"
              f"{' 건너뜀' if r['skip'] else '      '} {r['scores']}")
    shown = [r for r in rows if r["shown"]]
    print(f"\n칸이 보인 {len(shown)}장: 맞음 {sum(r['판정'] == '맞음' for r in shown)}"
          f" · 오인식 {sum(r['판정'] == '오인식' for r in shown)}"
          f" · 미확정 {sum(r['판정'] == '미확정' for r in shown)}")
    blind = [r for r in rows if not r["shown"]]
    print(f"칸이 없던 {len(blind)}장: 미확정 {sum(r['판정'] == '미확정' for r in blind)}"
          f" · 오인식 {sum(r['판정'] == '오인식' for r in blind)} (칸이 없으니 미확정이 맞는 답)")
    ok = sum(r["skip"] == (not r["shown"]) for r in rows)
    lt = sorted(r["line_ms"] for r in rows)
    print(f"칸선 보기: {ok}/{len(rows)}장 맞음 (칸 보임=안 건너뜀 · 칸 없음=건너뜀)"
          f" · 재는 데 가운데 {lt[len(lt) // 2]:.1f}ms")
    saved = [r for r in rows if r["skip"]]
    if saved:
        print(f"  건너뛰어 아낀 시간: {len(saved)}장 x 가운데 {sorted(r['ms'] for r in saved)[len(saved) // 2]:.0f}ms")
    ts = sorted(r["ms"] for r in rows)
    if ts:
        print(f"크기를 모를 때 한 번 훑는 시간: 가운데 {ts[len(ts) // 2]:.0f}ms · 평균 {sum(ts) / len(ts):.0f}ms"
              f" · P95 {ts[min(len(ts) - 1, int(len(ts) * 0.95))]:.0f}ms · 가장 오래 {ts[-1]:.0f}ms")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
