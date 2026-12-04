"""한 판 기록: 게임 하나 동안 무엇을 읽고 무엇을 보여 줬는지를 폴더 하나에 모은다 (끝나면 zip 도 만든다).

data/logs/games/날짜_시간_챔피언/
  events.json  순서별 기록 (선택 화면 글자 원문·맞춘 이름·클릭·증강 칸 판정·상점·산 아이템·적 구성·보여 준 추천)
  card_*.png   증강 선택 화면의 카드 이름 줄 (선택 화면마다)
  hud_*.png    증강 칸 부분 (새 증강이 생길 때마다)
  shop_*.png   상점 창 위쪽 탭 줄 (처음 한 번)

글자 결과만 남기면 빗나갔을 때 왜 빗나갔는지 알 수 없었다 (증강 칸 읽기는 스크린샷 한 장으로 맞췄다).
게임 화면에서 그 부분만 잘라서 채팅·소환사 이름은 들어가지 않는다. 그림은 한 판에 MAX_IMAGES 장, 최근 KEEP 판만.
"""
import json
import os
import re
import shutil
import threading
import time
import zipfile
from pathlib import Path

KEEP = 15  # 최근 몇 판 기록을 남길지 (실게임 확인 기간: 지인들과 여러 판 한 뒤 한꺼번에 보내도 남게)
# zip 은 폴더보다 오래 둔다 (v0.1.96 P4). 끝난 판은 폴더와 zip 이 같은 내용을 두 벌 갖고 있어서,
# zip 이 멀쩡한지 확인한 뒤에는 폴더만 지우면 된다. 예전엔 KEEP 을 넘으면 폴더와 zip 을 함께 지워 기록이 통째로 사라졌다.
# 폴더 수(KEEP)는 그대로다 — 분석에 쓰고 있는 판이 이번 판 때문에 사라지면 안 된다
ZIP_KEEP = 40
MAX_IMAGES = 32  # 한 판 그림 수 한도 (20개였을 땐 2026-10-15 케일 판에서 마지막 선택 화면·증강 칸 그림이 잘렸다)
# events.json 은 이 간격(초)마다만 다시 쓴다. 이벤트마다 전체를 다시 쓰면 판 후반(수백~수천 건)엔 쓸 때마다 무거워지고,
# 같은 잠금을 기다리는 표시 창이 멈칫했다 (2026-10-23 점검). 시작·끝은 바로 쓴다
FLUSH_EVERY = 2.0


class GameRecorder:
    def __init__(self, base_dir, keep=KEEP, max_images=MAX_IMAGES):
        self.base = Path(base_dir)
        self.keep = keep
        self.max_images = max_images
        self.enabled = True  # 꺼져 있으면 새 판 기록을 시작하지 않는다 (일반 사용자 기본값: 꺼짐, 설정 '개선용 기록 남기기')
        self.dir = None
        self.last_dir = None  # 마지막으로 끝난 판 (경기 결과 파일로 정리할 때)
        self.last_end = 0.0
        self._eog = None  # 판 기록이 끝나기 전에 온 경기 결과의 증강 이름 (끝낼 때 맞춰 본다)
        self.events = []
        self.images = 0
        self._t0 = 0.0
        self._lock = threading.Lock()
        self._last = {}  # 같은 내용이 되풀이되면 남기지 않으려고 (종류별 마지막 값)
        self._flushed = 0.0

    @property
    def active(self):
        return self.dir is not None

    def start(self, champion, info=None):
        """새 게임 시작: 폴더를 만들고 앞 게임은 마무리"""
        with self._lock:
            self._finish_locked()
            self._eog = None
            # 새 판이 시작되면 지난 판 폴더와는 더 맞춰 보지 않는다 (지난 판 경기 결과가 안 온 채 다음 판 결과가 오면
            # 엉뚱한 폴더에 'eog'·'다름'이 붙었다, 2026-10-23 점검)
            self.last_dir = None
            if not self.enabled:
                return
            safe = re.sub(r"[^A-Za-z0-9_-]", "", str(champion or "unknown"))[:30] or "unknown"
            self.dir = self.base / (time.strftime("%Y%m%d_%H%M%S") + f"_{safe}")
            try:
                self.dir.mkdir(parents=True, exist_ok=True)
            except OSError:
                self.dir = None
                return
            self.events, self.images, self._last = [], 0, {}
            self._t0 = time.time()
            self._add("start", {"champion": champion, **(info or {})}, force=True)
            self._prune()

    def event(self, kind, data=None, dedupe=False):
        """kind: 기록 종류, data: 내용(dict). dedupe=True 면 같은 종류의 직전 내용과 같을 때 남기지 않는다"""
        with self._lock:
            if not self.dir:
                return
            if dedupe:
                key = json.dumps(data, ensure_ascii=False, sort_keys=True, default=str)
                if self._last.get(kind) == key:
                    return
                self._last[kind] = key
            self._add(kind, data or {})

    def image(self, name, bgra, w, h):
        """화면 조각 저장 (BGRA 바이트). Pillow 가 없거나 한도를 넘으면 건너뛴다. 저장한 파일 이름을 돌려준다"""
        with self._lock:  # 자리(번호)만 잠그고 PNG 저장은 잠금 밖에서 (저장하는 동안 기록·표시 창이 기다리지 않게)
            if not self.dir or self.images >= self.max_images or w <= 0 or h <= 0:
                return None
            self.images += 1
            folder, fname = self.dir, f"{name}_{self.images:02d}.png"
        try:
            from PIL import Image
            im = Image.frombuffer("RGBA", (w, h), bgra, "raw", "BGRA", 0, 1).convert("RGB")
            im.save(folder / fname, optimize=True)
        except Exception:
            return None
        return fname

    def finish(self):
        """판을 끝낸다. 경기 결과가 먼저 와 있었으면 맞춰 본 결과(tidy)를 돌려준다"""
        with self._lock:
            self._finish_locked()
            saved, self._eog = self._eog, None
        if not saved:
            return None
        names, slots = saved if isinstance(saved, tuple) else (saved, None)
        return self.end_of_game(names, slots)

    def end_of_game(self, eog_names, slots=None):
        """경기 결과(고른 증강 정답)가 오면 방금 끝난 판과 맞춰 본다 (tidy). 돌려주는 값: tidy 결과 또는 None.
        경기 결과가 판 끝 처리보다 먼저 올 수 있다 (2026-10-18 세나 판: 결과 09:07:10, 판 끝 09:07:14 → 대조를 건너뛰었다).
        그때는 기억해 두고 finish() 에서 맞춘다"""
        with self._lock:
            if self.dir:
                self._eog = (list(eog_names), slots)
                return None
            d, self.last_dir = self.last_dir, None
            if not d or time.time() - self.last_end > 30 * 60:
                return None
        return tidy(d, eog_names, slots)

    # ---- 안쪽
    def _add(self, kind, data, force=False):
        self.events.append({"t": round(time.time() - self._t0, 1), "kind": kind, **data})
        if force or time.time() - self._flushed >= FLUSH_EVERY:
            self._flush()

    def _flush(self):
        self._flushed = time.time()
        try:
            tmp = self.dir / "events.json.tmp"
            tmp.write_text(json.dumps(self.events, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
            os.replace(tmp, self.dir / "events.json")
        except OSError:
            pass

    def _finish_locked(self):
        """끝난 게임은 zip 하나로도 묶는다 (보내기 쉽게)"""
        if not self.dir:
            return
        self._add("end", {}, force=True)
        try:
            with zipfile.ZipFile(str(self.dir) + ".zip", "w", zipfile.ZIP_DEFLATED) as z:
                for p in sorted(self.dir.iterdir()):
                    z.write(p, f"{self.dir.name}/{p.name}")
        except OSError:
            pass
        self.last_dir, self.last_end = self.dir, time.time()
        self.dir = None

    @staticmethod
    def zip_ok(folder, zp):
        """zip 이 그 폴더를 빠짐없이 담았나 (폴더를 지워도 되는지). 파일 이름과 크기를 다 맞춰 본다"""
        try:
            if not zp.exists():
                return False
            with zipfile.ZipFile(zp) as z:
                if z.testzip() is not None:
                    return False
                have = {Path(i.filename).name: i.file_size for i in z.infolist() if not i.is_dir()}
            for f in folder.iterdir():
                if f.is_dir() or have.get(f.name) != f.stat().st_size:
                    return False
            return True
        except (OSError, zipfile.BadZipFile, ValueError):
            return False

    def _prune(self):
        """폴더는 최근 KEEP 판, zip 은 최근 ZIP_KEEP 판. 폴더는 zip 이 멀쩡할 때만 지운다 (아니면 그대로 둔다)"""
        try:
            games = sorted((p for p in self.base.iterdir() if p.is_dir()), key=lambda p: p.name, reverse=True)
            keep_dirs = {self.dir, self.last_dir}
            for old in games[self.keep:]:
                if old in keep_dirs:
                    continue  # 진행 중인 판·경기 결과를 기다리는 판은 건드리지 않는다
                if self.zip_ok(old, Path(str(old) + ".zip")):
                    shutil.rmtree(old, ignore_errors=True)
            zips = sorted((p for p in self.base.iterdir() if p.is_file() and p.suffix == ".zip"),
                          key=lambda p: p.name, reverse=True)
            for old in zips[ZIP_KEEP:]:
                old.unlink()
        except OSError:
            pass


EOG_SLOTS = 6  # 경기 결과의 증강 칸 수 (playerAugment1~6). 이보다 많이 고르면 결과에 다 남지 않는다


def tidy(game_dir, eog_names, slots=None):
    """경기 결과 파일(고른 증강 정답)로 끝난 판을 정리한다.
    고른 증강이 모두 맞았으면 맞게 읽은 화면 그림(카드 이름 줄·알아본 상점)은 지운다. 한 판 그림이 6~7MB 라 15판이면 200MB 가까이 쌓였다.
    하나라도 틀리면 그림을 그대로 둔다 (틀린 판의 그림이 고칠 때 필요하다). 못 알아본 상점(shopmiss)·증강 칸 그림은 늘 남긴다.
    eog_names: 경기 결과의 증강 이름 (고른 순서) · slots: 경기 결과에서 채워진 증강 칸 수 (EOG_SLOTS 개가 끝)
    돌려주는 값: (맞았나, 지운 그림 수) 또는 기록이 없으면 None

    '칸 모자람'(shortfall): 경기 결과 칸이 꽉 찼고, 기록에만 있는 증강이 있고, 경기 결과에만 있는 증강은 없는 경우.
    2026-11-15 미스 포츈 판: 표시용 칸(펜타킬 3176)이 한 칸을 써서 실제로 고른 증강 하나가 결과에 안 남았다 → 감지 실패가 아니다"""
    game_dir = Path(game_dir)
    try:
        events = json.loads((game_dir / "events.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    picked = [e.get("picked") for e in events if e.get("kind") == "picked"]
    # 고른 순서는 보지 않는다: 펜타킬 판은 경기 결과에서 펜타킬 증강이 앞쪽 칸에 온다 (2026-11-08 쉬바나 판)
    match = bool(eog_names) and sorted(map(str, picked)) == sorted(map(str, eog_names))
    only_log = [n for n in picked if n not in (eog_names or [])]
    only_game = [n for n in (eog_names or []) if n not in picked]
    shortfall = bool(not match and slots is not None and slots >= EOG_SLOTS and only_log and not only_game)
    removed = []
    if match:
        for p in sorted(game_dir.glob("card_*.png")) + sorted(game_dir.glob("shop_*.png")):
            try:
                p.unlink()
                removed.append(p.name)
            except OSError:
                pass
    events.append({"t": events[-1].get("t", 0) if events else 0, "kind": "eog", "augments": list(eog_names),
                   "picked": picked, "match": match, "removed": len(removed),
                   **({"shortfall": True, "slots": slots, "onlyInLog": only_log} if shortfall else {})})
    try:
        (game_dir / "events.json").write_text(json.dumps(events, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
        with zipfile.ZipFile(str(game_dir) + ".zip", "w", zipfile.ZIP_DEFLATED) as z:
            for p in sorted(game_dir.iterdir()):
                z.write(p, f"{game_dir.name}/{p.name}")
    except OSError:
        pass
    return match, len(removed)
