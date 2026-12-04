"""저장된 카드 띠 그림으로 '카드 이름 칸만 잘라 읽기' 방법들을 견줘 본다 (윈도우 글자 인식이 필요하다).

    python tools/name_ocr_check.py
    python tools/name_ocr_check.py --dir <기록 폴더>

기록의 offers 이벤트마다 그때 저장한 띠 그림(card_*.png)과 읽어 낸 이름이 같이 남아 있다.
그 이름을 정답으로 두고, 이름 칸만 잘라 여러 방법으로 다시 읽어 몇 개나 되찾는지 센다.
이름이 잘못 읽히는 것이 아니라 **글자 자체가 안 나오는** 칸이 얼마나 되는지 보려는 것이다.
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import augocr  # noqa: E402

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

DEFAULT_DIRS = [Path(r"E:/Downloads/06.Up/칼바람증강Addon/data/logs/games"), ROOT / ".cache" / "games"]
HALF = 0.085  # 이름 칸 반폭 (띠 너비 비율)
TOP = 0.30  # 이름 줄 높이 (띠 높이 비율)


def variants():
    from PIL import Image, ImageEnhance, ImageOps
    big = lambda i, k=2: i.resize((i.width * k, i.height * k), Image.LANCZOS)  # noqa: E731
    return {
        "그대로": lambda i: i,
        "2배 (지금 쓰는 것)": big,
        "3배": lambda i: big(i, 3),
        "2배+자동대비": lambda i: ImageOps.autocontrast(big(i)),
        "2배+대비1.6": lambda i: ImageEnhance.Contrast(big(i)).enhance(1.6),
        "2배+여백": lambda i: ImageOps.expand(big(i), 30, (10, 16, 18)),
    }


def main(argv):
    import numpy as np
    from PIL import Image
    dirs = []
    while "--dir" in argv:
        i = argv.index("--dir")
        dirs.append(Path(argv[i + 1]))
        del argv[i:i + 2]
    cases = []
    for d in dirs or DEFAULT_DIRS:
        if not d.exists():
            continue
        for g in sorted(p for p in d.iterdir() if p.is_dir()):
            f = g / "events.json"
            if not f.exists():
                continue
            for e in json.loads(f.read_text(encoding="utf-8")):
                if e.get("kind") == "offers" and e.get("image") and (g / e["image"]).exists():
                    cases.append((g / e["image"], e.get("offers") or [], e.get("pos")))
    if not cases:
        print("카드 띠 그림을 못 찾았어요. --dir 로 기록 폴더를 알려 주세요.")
        return 1
    ocr = augocr._Ocr()
    print(f"글자 인식 언어: {ocr.lang} · 카드 띠 그림 {len(cases)}장")

    def read(img):
        b = img.convert("RGBA")
        return [t for t, *_ in ocr.words(np.asarray(b)[..., [2, 1, 0, 3]].tobytes(), b.width, b.height)]

    vs = variants()
    got = {k: 0 for k in vs}
    miss = {k: set() for k in vs}
    n = 0
    for path, offers, pos in cases:
        im = Image.open(path).convert("RGB")
        xs = (pos or {}).get("xs") or [0.29, 0.50, 0.71]
        for name, cx in zip(offers, xs):
            if not name:
                continue
            n += 1
            crop = im.crop((max(0, int(im.width * (cx - HALF))), 0,
                            min(im.width, int(im.width * (cx + HALF))), int(im.height * TOP)))
            for k, f in vs.items():
                joined = " ".join(read(f(crop))).replace(" ", "")
                if name.replace(" ", "") in joined:
                    got[k] += 1
                else:
                    miss[k].add(name)
    print(f"이름 {n}개")
    for k in vs:
        print(f"  {k:18s} 되찾음 {got[k]:3d} ({got[k] / n * 100:.1f}%)")
    base = "2배 (지금 쓰는 것)"
    print(f"\n{base} 가 못 읽은 이름: {', '.join(sorted(miss[base]))}")
    print("※ 정답은 그때 앱이 읽어 낸 이름이다. 앱이 끝내 못 읽은 이름(베이가 판 '흡수')은 여기 정답으로도 없다.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
