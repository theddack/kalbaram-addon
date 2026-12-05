"""게임 화면 표시 (윈도우 전용): 롤 게임 창 위에 투명한 표시 창을 겹친다.

- 게임에 끼어들지 않는다. 다른 창 하나를 게임 창 위치에 맞춰 띄울 뿐이라 안티치트와 무관하다.
- 클릭은 그대로 게임으로 통과한다 (WS_EX_TRANSPARENT). 표시 창을 건드릴 수 없어서 조작에 영향이 없다.
- 게임 창이 맨 앞일 때만 보인다. 전체 화면(독점) 모드에서는 다른 창이 위에 못 올라가서 보이지 않는다.
- tkinter 로 그린다 (파이썬 기본 포함, 투명 색 지정 가능). 자체 스레드에서 돈다.

표시 내용은 화면(app.js)이 api.set_overlay(payload) 로 넘긴다:
  {"cards": [ {name, label, icon, color, reason} | null ] x3,   # 왼쪽·가운데·오른쪽 증강 카드 밑
   "hud": ["고른 증강: …", "다음 구매: …"],                     # 오른쪽 위 작은 상자
   "timers": [{id, name, kind: "auto"|"hp", period|cd, base, readyAt, below}],  # 증강 쿨타임 아이콘 (예상, 표시 창이 매초 센다)
   "pos": {"y": 0.80, "spread": 0.17}}                          # 카드 밑 표시 세로 위치, 카드 간격 (게임 창 비율)
"""
import queue
import sys
import threading
import time

GAME_TITLE = "League of Legends (TM) Client"
BEST_EDGE = "#ffd54f"  # 1순위 카드 테두리
KEY = "#ff00ff"  # 이 색은 투명하게 처리된다
TIER_COLORS = {"S": "#ff7043", "A": "#ffb300", "B": "#9ccc65", "C": "#90a4ae", "D": "#78909c", "X": "#546e7a"}
# 기본 위치: 위키의 칼바람 증강 선택 화면 스크린샷 기준 추정 (카드 안 설명 밑 빈 곳, 카드 간격 ≈ 화면 폭 25%).
# 실제 화면에서 '위치 맞추기' 슬라이더로 조정한다
DEFAULT_POS = {"y": 0.70, "spread": 0.246}
# 증강 인식으로 카드 이름 줄 위치를 알면: 이름 줄 + 이만큼 (게임 창 높이 비율) 밑에 붙인다.
# 실제 화면(2026-10-14): 이름 0.46 · 설명 0.53~0.57 · 빈 곳 0.59~0.69 · 블리츠 배지 0.70~ → 설명 밑 빈 곳 위쪽
BELOW_NAME = 0.15
# 카드 밑 표시는 이름 줄 + 이만큼 위에서 끝낸다 (그 밑은 새로고침 버튼. 실제 화면: 이름 0.46 · 새로고침 0.70).
# 이유가 길면 글자를 줄여 이 안에 맞춘다 (2026-10-15 지적: 설명이 커서 새로고침 버튼이 안 보임)
CARD_BOTTOM = 0.22
# 카드 아래 끝 (이름 줄 + 이만큼). 평가 상자는 이 위에 바닥을 맞춰 쌓는다: 이름 밑에서부터 내려 쓰면 설명 줄이 많은 카드에서
# 설명을 덮었다 (2026-10-20 피드백 #18). 실제 화면: 16:10 이름 0.41 · 카드 끝 0.66, 16:9 이름 0.46 · 빈 곳 ~0.69
CARD_EDGE = 0.23
FONT_PX = (20, 15, 11)  # 글자 크기(픽셀, 1080p 기준): 제목, 이유·상자, 가장 작게.
# 포인트로 주면 화면 배율(150% 등)만큼 한 번 더 커졌다 (게임 창 크기 비례 + 배율 = 두 번 키움)
# 상점 상자 글자(픽셀, 1080p 기준). 이유 글자(15)와 같이 쓰면 작아서 읽기 어려웠다 (2026-10-19 지적)
HUD_PX = 19
HUD_HEAD = "#e3c06b"  # 머리줄(다음 구매·지금 살 것·6칸 완성) 색
BOX_W = 0.22  # 상자 폭 (게임 창 너비 비율). 증강 인식이 이 안의 글자를 우리 상자로 보고 뺀다 (augocr.OWN_BOX_RIGHT)
BOX_X, BOX_Y = 16, 0.08  # 상점 옆 상자 자리: 게임 창 왼쪽 위 (픽셀, 높이 비율)
TIMER_X, TIMER_Y = 16, 0.34  # 증강 쿨타임 자리: 게임 창 왼쪽, 상점 상자 밑 (실제 화면 확인 전 추정)
# 상자 자리 고르기 (안정화 기획서 UX-06): 이름 → (가로 기준, 세로 비율, 붙는 쪽). 가로 기준이 음수면 오른쪽 끝에서
BOX_PRESETS = {"left-top": (BOX_X, BOX_Y, "nw"), "left-middle": (BOX_X, 0.45, "nw"), "right-middle": (-16, 0.30, "ne")}
# 상자 크기 한도 (UX-05): 줄 수·한 줄 글자 수. 넘으면 줄인다 (길어지면 게임 화면을 덮었다)
HUD_MAX_LINES, HUD_MAX_CHARS = 7, 44
# 상자 '자세히' (설정, 2026-10-19 사용자 요청: 간단히가 기본): 죽어 있을 때도 상세, 줄 수 한도만 넓게, 글자는 안 자른다
HUD_MAX_LINES_DETAIL = 12
# 상자 글자 크기 설정 (표시 설정 '글자 크기'): HUD_PX 에 곱한다
BOX_FONT_SCALE = {"small": 0.85, "normal": 1.0, "large": 1.2}
# 미리 보기 예시 상자 (게임 밖에서 자리·글자 크기를 볼 때)
PREVIEW_HUD = ("다음 구매: 예시 아이템 > 예시 아이템 > 예시 아이템", "💰 지금 예시 부품 (1100G)", "적 회복 많음 → 치유 감소: 예시 아이템")
# 상자 아래 끝 한도 (게임 창 높이 비율): 어떤 설정에서도 이 밑으로 내려가지 않는다 — 왼쪽 아래 채팅(60~77%)·능력치 창을 가리지 않게
# (2026-10-19 사용자: '자세히 12줄이 게임에 영향을 주면 안 된다'). 넘는 줄은 '…' 한 줄로
BOX_MAX_BOTTOM = 0.58
# 죽어 있을 때 왼쪽 위 상자는 죽음 정보 창(왼쪽 위 높이 0~27%, 2026-10-19 스크린샷) 밑으로 내린다
DEAD_Y = 0.30
# 죽어 있을 때 '보통'에서 다음 구매·지금 살 것 밑에 하나만 붙이는 조언 (콕 집은 대응이 먼저)
DEAD_ADVICE = ("치유 감소", "관통", "보호막 감소", "군중 제어", "공격 속도", "우선")

IS_WINDOWS = sys.platform == "win32"


# ---------------------------------------------------------------- 윈도우 API (ctypes)
SLOW_DRAW_MS = 300  # 이보다 오래 걸린 표시 그리기는 한 판 기록(drawn)에 걸린 시간을 남긴다
SLOW_DRAW_LAG_MS = 800  # 내용을 받고 그리기까지 이보다 오래 기다렸으면 남긴다

class _Win:
    def __init__(self):
        import ctypes
        from ctypes import wintypes
        self.ct, self.wt = ctypes, wintypes
        self.user32 = u = ctypes.windll.user32
        # 64비트 창 번호(HWND)가 int 로 잘리지 않게 인자·반환 형식을 정해 둔다
        u.FindWindowW.restype = wintypes.HWND
        u.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
        u.GetForegroundWindow.restype = wintypes.HWND
        u.IsIconic.argtypes = [wintypes.HWND]
        u.IsWindowVisible.argtypes = [wintypes.HWND]
        u.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
        u.ClientToScreen.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]
        u.GetParent.restype = wintypes.HWND
        u.GetParent.argtypes = [wintypes.HWND]
        u.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
        u.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_long]
        u.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.UINT]
        u.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
        self.hwnd = None

    def place(self, x, y, w, h):
        """표시 창을 옮기고 맨 위로 — 활성화하지 않는다 (게임이 키 입력을 잃지 않게)"""
        if not self.hwnd:
            return False
        HWND_TOPMOST = self.wt.HWND(-1)
        SWP_NOACTIVATE, SWP_SHOWWINDOW, SWP_NOOWNERZORDER = 0x10, 0x40, 0x200
        return bool(self.user32.SetWindowPos(self.hwnd, HWND_TOPMOST, int(x), int(y), int(w), int(h),
                                             SWP_NOACTIVATE | SWP_SHOWWINDOW | SWP_NOOWNERZORDER))

    def raise_top(self):
        """위치·크기는 그대로 맨 위로 다시 올린다 (활성화 없이). 게임이 화면을 다시 잡으면(선택 화면 연출 등) 표시 창이 뒤로
        밀려 알트탭을 해야 보였다 (2026-10-19 지적) → 보이는 동안 1초마다"""
        if not self.hwnd:
            return False
        SWP_NOSIZE, SWP_NOMOVE, SWP_NOACTIVATE, SWP_NOOWNERZORDER = 0x1, 0x2, 0x10, 0x200
        return bool(self.user32.SetWindowPos(self.hwnd, self.wt.HWND(-1), 0, 0, 0, 0,
                                             SWP_NOSIZE | SWP_NOMOVE | SWP_NOACTIVATE | SWP_NOOWNERZORDER))

    def _pid(self, hwnd):
        pid = self.wt.DWORD(0)
        self.user32.GetWindowThreadProcessId(hwnd, self.ct.byref(pid))
        return pid.value

    def game_rect(self):
        """롤 게임 창의 화면 좌표 (x, y, w, h) 와 맨 앞 여부. 없거나 최소화면 None"""
        u = self.user32
        hwnd = u.FindWindowW(None, GAME_TITLE)
        if not hwnd or u.IsIconic(hwnd) or not u.IsWindowVisible(hwnd):
            return None, False
        rc = self.wt.RECT()
        u.GetClientRect(hwnd, self.ct.byref(rc))
        pt = self.wt.POINT(0, 0)
        u.ClientToScreen(hwnd, self.ct.byref(pt))
        w, h = rc.right - rc.left, rc.bottom - rc.top
        if w < 200 or h < 200:
            return None, False
        # 맨 앞 여부는 창 번호가 아니라 프로세스로 본다: 게임이 맨 앞인데 다른 창 번호(게임이 띄운 다른 창)가 잡히면
        # '게임 창이 뒤에 있음'으로 보고 표시·글자 읽기를 멈췄다가 알트탭해야 다시 떴을 수 있다
        fg = u.GetForegroundWindow()
        front = bool(fg) and (fg == hwnd or self._pid(fg) == self._pid(hwnd))
        return (pt.x, pt.y, w, h), front

    def click_through(self, tk_root):
        """표시 창을 클릭 통과·작업 표시줄 숨김·포커스 안 받게"""
        u = self.user32
        hwnd = u.GetParent(tk_root.winfo_id()) or tk_root.winfo_id()
        self.hwnd = hwnd
        GWL_EXSTYLE = -20
        WS_EX_LAYERED, WS_EX_TRANSPARENT = 0x80000, 0x20
        WS_EX_TOOLWINDOW, WS_EX_NOACTIVATE, WS_EX_TOPMOST = 0x80, 0x8000000, 0x8
        style = u.GetWindowLongW(hwnd, GWL_EXSTYLE)
        u.SetWindowLongW(hwnd, GWL_EXSTYLE, style | WS_EX_LAYERED | WS_EX_TRANSPARENT
                         | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE | WS_EX_TOPMOST)


# 롤 화면 설정 파일 (설치 위치가 다르면 여러 후보를 본다)
GAME_CFG_CANDIDATES = [
    r"C:\Riot Games\League of Legends\Config\game.cfg",
    r"D:\Riot Games\League of Legends\Config\game.cfg",
    r"C:\Program Files\Riot Games\League of Legends\Config\game.cfg",
    r"C:\Program Files (x86)\Riot Games\League of Legends\Config\game.cfg",
]
WINDOW_MODE = {0: "전체 화면", 1: "창 모드", 2: "테두리 없음"}


def read_window_mode(extra_dirs=()):
    """롤 화면 모드를 game.cfg 의 [General] WindowMode 에서 읽는다. (모드 이름, 파일 경로) 또는 (None, None)"""
    import os
    import re as _re
    # 실행 중인 게임의 설치 폴더를 먼저 본다 (기본 위치에 남은 옛 설정 파일을 잘못 읽지 않게)
    cands = [os.path.join(d, "Config", "game.cfg") for d in extra_dirs] + list(GAME_CFG_CANDIDATES)
    for path in cands:
        try:
            with open(path, encoding="utf-8", errors="ignore") as f:
                text = f.read()
        except OSError:
            continue
        m = _re.search(r"^\s*WindowMode\s*=\s*(\d+)", text, _re.M)
        if m:
            return WINDOW_MODE.get(int(m.group(1)), f"알 수 없음({m.group(1)})"), path
    return None, None


def game_install_dirs():
    """실행 중인 롤 게임 프로세스 경로에서 설치 폴더를 찾는다 (기본 위치가 아닐 때 대비)"""
    if not IS_WINDOWS:
        return []
    import ctypes
    from ctypes import wintypes
    try:
        u, k = ctypes.windll.user32, ctypes.windll.kernel32
        u.FindWindowW.restype = wintypes.HWND
        hwnd = u.FindWindowW(None, GAME_TITLE)
        if not hwnd:
            return []
        pid = wintypes.DWORD()
        u.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        h = k.OpenProcess(0x1000, False, pid.value)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return []
        buf = ctypes.create_unicode_buffer(1024)
        size = wintypes.DWORD(1024)
        ok = k.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size))
        k.CloseHandle(h)
        if not ok:
            return []
        import os
        game_dir = os.path.dirname(buf.value)  # …\League of Legends\Game
        return [os.path.dirname(game_dir)]
    except Exception:
        return []


def set_dpi_aware():
    """화면 배율(125%·150%)에서도 게임 창 좌표와 표시 창 좌표가 맞도록. 창을 만들기 전에 불러야 한다"""
    if not IS_WINDOWS:
        return
    import ctypes
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


# ---------------------------------------------------------------- 그리기 (OS 무관, 맥에서도 확인 가능)
def with_live(payload, live):
    """그리는 순간의 상점 열림·죽음으로 상자를 띄울지 다시 정한다.
    예전엔 화면(JS)이 보낼 때의 값으로만 정해서, 상점을 닫거나 부활해도 화면이 다시 보낼 때까지(최대 약 13초)
    상자가 남았다 (2026-10-20 피드백 #11 영상: 부활 후 이동·교전 중에도 상자). live = {"shop": 상점 위치|None, "dead": bool}"""
    if not live or payload.get("shop") == "preview":
        return payload
    p = dict(payload)
    shop, dead = live.get("shop"), bool(live.get("dead"))
    # 화면(JS)이 정한 이유 중 '게임 시작 직후(start)'·'아이템을 산 직후(bought, 6초)'는 그대로 둔다: 상점 글자 인식을 못 해도 상자를 띄운다.
    # 'bought' 는 화면이 6초 뒤 다시 보내서 지운다 (상점을 닫고 남는 시간은 그만큼뿐)
    keep = p.get("box") if p.get("box") in ("start", "bought") else None
    p["shop"] = shop or ("dead" if dead else keep)
    p["dead"] = dead
    return p


# Tk 는 컬러 이모지를 못 그려 흑백 대체 글자(☑ 등)로 어색하게 보였다 (2026-10-20 피드백 #20) → 상자 글자에선 기호로
HUD_GLYPHS = {"✅": "✔", "⚠️": "⚠", "👍": "✔", "🤔": "△"}


def hud_text(line):
    for k, v in HUD_GLYPHS.items():
        line = line.replace(k, v)
    return line


def layout(payload, w, h):
    """그릴 항목 목록: (종류, x, y, 내용). 좌표는 표시 창 기준"""
    pos = {**DEFAULT_POS, **(payload.get("pos") or {})}
    items = []
    cy = int(h * pos["y"])
    xs = pos.get("xs")
    for i, card in enumerate((payload.get("cards") or [None] * 3)[:3]):
        if not card:
            continue
        cx = round(w * xs[i]) if xs and i < len(xs) and xs[i] is not None else int(w * (0.5 + (i - 1) * pos["spread"]))
        items.append(("card", cx, cy, card))
    # 상태별 표시 (안정화 기획서 3장, 2026-10-19 외부 테스터 제보): 우선순위 증강 선택 > 상점 열림 > 죽음 > 전투.
    # - 증강 선택 중엔 카드 밑 평가만 (상자가 카드·새로고침 버튼과 겹쳤다, UX-01)
    # - 상점 창이 열렸을 때만 상세 (다음 구매·조언·바꾸기). 죽어 있기만 하면 한 줄 요약 (죽음 정보가 가려졌다, UX-04)
    # - 상태를 모르면 띄우지 않는다 (시작 75초 동안 늘 띄우던 것은 없앴다, UX-03)
    picking = any(c for c in (payload.get("cards") or []))
    mode = payload.get("boxDetail") if payload.get("boxDetail") in ("simple", "detail") else "auto"  # 기본 '보통(자동)'
    detail = mode == "detail"
    # 확인용 줄(산 아이템·고른 증강)은 '자세히'에서만 붙인다 — 평소에는 게임 화면을 덜 가린다
    hud = hud_fit((payload.get("hud") or []) + ((payload.get("hudMore") or []) if detail else []), detail)
    shop = payload.get("shop")
    if hud and shop and not picking:
        pos_name = payload.get("boxPos") or "left-top"
        # 오른쪽 가운데는 상점 창(16:10 에서 게임 폭 약 0.31~0.91)과 겹친다 → 상점이 열려 있으면 왼쪽 위로 (피드백 #19)
        if pos_name == "right-middle" and isinstance(shop, dict):
            pos_name = "left-top"
        bx, by, anchor = BOX_PRESETS.get(pos_name, BOX_PRESETS["left-top"])
        x = w + bx if bx < 0 else bx
        # 죽어 있으면 상점이 열려 있어도 죽음 정보 창(왼쪽 위 0~27%) 밑으로 (예전엔 상점 인식 값이 먼저라 창을 덮었다, 피드백 #19)
        if (shop == "dead" or payload.get("dead")) and by < DEAD_Y:
            by = DEAD_Y
        if shop == "dead" and not detail:
            # 죽어 있을 때 = 칼바람에서 아이템을 사는 때. 간단히: 다음 구매·지금 살 것 / 보통: 거기에 가장 중요한 적 대응 1줄.
            # 첫 줄만 보이던 v0.1.49 는 '지금 살 것'까지 빠지고 다음 구매가 잘려 '나오다 마는' 상자였다 (2026-10-19 퀸 판).
            # 짧게 보여 줄 땐 상자도 글자에 맞춰 작게 (compact: 큰 상자 크기를 기억해 두지 않는다, 2026-10-19 사용자 지적)
            lines = [l for l in hud if l.startswith(("다음 구매", "💰", "✅"))][:2] or hud[:1]
            if mode == "auto":
                tips = [l for l in hud if "→" in l and not l.startswith(("다음 구매", "💰", "✅", "🔁"))]
                tip = next((l for k in DEAD_ADVICE for l in tips if k in l.split("→", 1)[1]), None)
                if tip:
                    lines = lines + [tip]
            items.append(("hud", x, int(h * by), (lines, anchor, True)))
        else:
            items.append(("hud", x, int(h * by), (hud, anchor)))
            sw = payload.get("swap")
            if sw and sw.get("sell") and sw.get("buy"):
                # 아이템 칸이 다 찼을 때 바꾸기: 상자 바로 밑에 아이콘 두 개 (판다 ✕ → 산다). 자리는 상자를 그린 뒤 정한다
                items.append(("swap", x if anchor == "nw" else int(w * (1 - BOX_W)), None, (sw["sell"], sw["buy"])))
    st = timer_state(payload.get("timers"))
    if st and not picking:
        items.append(("timers", TIMER_X, int(h * TIMER_Y), tuple(st)))
    return items


def hud_fit(lines, detail=False):
    """상자 줄 수·글자 수 한도 (UX-05). 머리줄(다음 구매·6칸 완성)은 첫 줄이라 늘 남는다.
    '다음 구매: a > b > c' 는 그릴 때 아이템마다 한 줄씩 나누니 자르지 않는다 (잘라서 마지막 아이템이 '몰락한 왕의 …'로 보였다)"""
    if detail:
        return [str(line) for line in lines[:HUD_MAX_LINES_DETAIL]]
    out = []
    for line in lines[:HUD_MAX_LINES]:
        line = str(line)
        # 살 아이템이 들어 있는 조언 줄(→)은 자르지 않고 줄을 바꾼다 (이름이 '도미닉 경의 인사 또는 세릴…'로 잘렸다, 피드백 #20)
        keep = len(line) <= HUD_MAX_CHARS or line.startswith("다음 구매") or "→" in line
        out.append(line if keep else line[:HUD_MAX_CHARS - 1] + "…")
    return out


TIMER_ICON = (24, 32, 40)  # 쿨타임 아이콘 크기(픽셀): (가장 작게, 1080p 기준, 가장 크게). 게임 창 높이에 비례 (창 모드면 작아진다)
TIMER_STEPS = 36  # 덮개 각도 단계 (10도씩): 그림을 이 수만큼만 만들어 두고 다시 쓴다


def timer_size(h):
    lo, base, hi = TIMER_ICON
    return max(lo, min(hi, round(base * h / 1080)))


def timer_state(timers, now=None):
    """증강 쿨타임 상태: 표시 창이 스스로 1초마다 센다 (화면과 매초 주고받지 않게). 초가 바뀔 때만 다시 그려진다 (layout 비교).
    모두 예상값: 게임 연동은 증강 발동을 알려 주지 않아서 고른 시각·내 체력으로 짐작한다.
    (id, 이름, 남은 초, 남은 비율 단계 0~TIMER_STEPS, 준비됨) 목록"""
    if not timers:
        return []
    now = time.time() if now is None else now
    out = []
    for t in timers:
        if t.get("kind") == "auto" and t.get("period"):
            total = t["period"]
            left = total - ((now - t.get("base", now)) % total)
        elif t.get("kind") == "hp" and t.get("cd"):
            total = t["cd"]
            left = max(0.0, (t.get("readyAt") or 0) - now)
        else:
            continue
        secs = int(left + 0.999)
        out.append((t.get("id"), t.get("name", "?"), secs, round(TIMER_STEPS * min(1.0, left / total)), secs == 0))
    return out


_ICON_CACHE = {}


def timer_image(path, size, step):
    """증강 아이콘 + 남은 만큼 어두운 덮개 (게임 스킬 쿨 표시처럼 12시부터 시계 방향으로 걷힘). Pillow 그림(RGB)"""
    from PIL import Image, ImageDraw
    key = (path, size, step)
    if key in _ICON_CACHE:
        return _ICON_CACHE[key]
    img = Image.new("RGBA", (size, size), (17, 24, 32, 255))
    try:
        img.alpha_composite(Image.open(path).convert("RGBA").resize((size, size)))
    except (OSError, ValueError):
        pass  # 아이콘이 없으면 어두운 칸에 숫자만
    if step > 0:
        shade = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        start = -90 + 360 * (1 - step / TIMER_STEPS)  # 지나간 만큼 12시부터 걷힌다
        ImageDraw.Draw(shade).pieslice([-size, -size, size * 2, size * 2], start=start, end=270, fill=(0, 0, 0, 170))
        img.alpha_composite(shade)
    out = img.convert("RGB")
    if len(_ICON_CACHE) > 400:
        _ICON_CACHE.clear()
    _ICON_CACHE[key] = out
    return out


def hud_lines(lines):
    """상자 줄 → 그릴 줄 [(글자, 머리줄 여부)]. '다음 구매: a > b > c' 는 한 줄에 하나씩 번호를 붙인다
    (작은 글자로 한 줄에 몰아 쓰면 줄이 꺾여 어디서 끊기는지 읽기 어려웠다, 2026-10-19 지적)"""
    out = []
    for line in lines:
        if line.startswith("다음 구매"):
            out.append(("다음 구매", True))
            # '다음 구매:' 뒤를 아이템마다 한 줄로. 머리글은 '다음 구매(증강 반영 전):' 처럼 길어질 수 있다 (v0.1.96 P5)
            out += [(f"{i}. {n}", False) for i, n in enumerate(line.split(": ", 1)[-1].split(" > "), 1)]
        else:
            out.append((line, line.startswith(("💰", "✅"))))
    return out


# 게임 화면 표시에 쓰는 이모지 (등급·연계·상자 줄 머리). 윈도우 Tk 는 이모지를 처음 그릴 때 대체 글꼴을 찾느라 오래 걸린다
# (이 PC 바탕화면 0.3~0.4초, 게임 중 0.5코어 상한에선 첫 카드 그리기 4.2초 — 2026-10-24 멜 판). 그 뒤엔 크기가 달라도 0.02초
WARM_GLYPHS = "🔥👍🙂🤔🎲⛔❔🔗➕➖⚠️💪🎉🔄🛡️💰🔁🧩🎯✅📌⏱️👀"


def warm_glyphs(canvas, h=1080, text=""):
    """이모지·글자를 한 번 그려 두고 지운다 → 게임 중 첫 카드·상자 그리기가 대체 글꼴 찾기·글자 폭 재기를 안 한다.
    글꼴은 크기마다 따로라 그 게임 창 높이(h)에서 쓰는 크기를 만든다: 카드 제목, 이유(넘치면 한 픽셀씩 줄이는 크기 전부), 상자(글자 크기 설정마다).
    text(화면에 나오는 한글 글자들)도 크기마다 잰다: Tk 는 글자마다 폭을 처음 잴 때 오래 걸린다 (켤 때 한 번 약 2초).
    2026-10-25 라이즈 판: 첫 카드 1.2초·13분쯤 카드 1.8초. 이 PC 1575 높이: 이모지만 미리 그리면 0.44초 → 한글까지 0.12초 (두 번째부터 0.09초)"""
    font = "Malgun Gothic" if IS_WINDOWS else "Apple SD Gothic Neo"
    scale = h / 1080
    big, small, tiny = (max(1, round(px * scale)) for px in FONT_PX)
    hud = max(1, round(HUD_PX * scale))
    sizes = [(big, ("bold",)), (small, ()), (hud, ("bold",)), (hud, ())] + [(px, ()) for px in range(tiny, small)]
    for k in BOX_FONT_SCALE.values():
        px = max(1, round(HUD_PX * scale * k))
        sizes += [(px, ("bold",)), (px, ())]
    ids = [canvas.create_text(0, 0, text=WARM_GLYPHS + " 0123456789" + text,
                              font=(font, -px, *style), anchor="nw", width=4000) for px, style in dict.fromkeys(sizes)]
    for i in ids:
        canvas.bbox(i)  # 글자 배치를 실제로 계산하게
    canvas.delete(*ids)


def draw(canvas, payload, w, h, scale=1.0, icon_dir=None):
    canvas.delete("all")
    canvas.images = []  # 그림을 붙잡아 둔다 (안 그러면 Tk 그림이 지워진다)
    font = "Malgun Gothic" if IS_WINDOWS else "Apple SD Gothic Neo"
    # 글자 크기는 음수 = 픽셀 (Tk). 게임 창 높이에만 비례하고 윈도우 화면 배율은 타지 않는다
    big, small, tiny = (-max(1, round(px * scale)) for px in FONT_PX)
    pos = payload.get("pos") or {}
    bottom = int(h * pos["bottom"]) if pos.get("bottom") else None
    box_bottom = left_bottom = None
    for kind, x, y, c in layout(payload, w, h):
        if kind == "card":
            color = c.get("color") or TIER_COLORS.get(c.get("tier"), "#78909c")
            # 평가 상자 바로 밑에서부터 이유를 써 내려간다 (두 줄이 돼도 위를 덮지 않게)
            title = canvas.create_text(x, y, text=f"{c.get('icon', '')} {c.get('label', '')}".strip(),
                                       font=(font, big, "bold"), fill="#111111", anchor="n")
            tb = canvas.bbox(title)  # 글자가 비면 None
            y2 = tb[3] if tb else y
            # 이유 글 폭은 카드 안쪽 (카드 폭 ≈ 창 너비 18%에서 상자 여백을 뺀 만큼. 넘쳐서 옆 카드·설명을 덮었다)
            reason = canvas.create_text(x, y2 + 12, text=c.get("reason", ""), width=max(80, int(w * 0.18) - 28),
                                        font=(font, small), fill="#ffffff", anchor="n")
            # 1순위 카드는 금색 굵은 테두리로 한눈에 (선택 순간 3초 안에 보이게)
            edge, ew = (BEST_EDGE, 3) if c.get("best") else ("", 0)
            parts = [title, reason]
            if tb:
                parts.append(canvas.create_rectangle(tb[0] - 10, tb[1] - 4, tb[2] + 10, tb[3] + 4, fill=color, outline=edge, width=ew))
            rb = canvas.bbox(reason)
            # 새로고침 버튼을 가리지 않게: 넘치면 이유 글자를 한 픽셀씩 줄인다 (가장 작게까지)
            size = small
            while bottom and rb and rb[3] + 4 > bottom and size < tiny:
                size += 1
                canvas.itemconfig(reason, font=(font, size))
                rb = canvas.bbox(reason)
            # 가장 작게 해도 넘치면 뒤 문장부터 덜어 낸다 (첫 문장 = 평가 이유는 남긴다)
            text = c.get("reason", "")
            while bottom and rb and rb[3] + 4 > bottom:
                cut = max(text.rfind(". ", 0, len(text) - 2), text.rfind(" · ", 0, len(text) - 2))
                if cut <= 0:
                    break
                text = text[:cut].rstrip(" .·") + "…"
                canvas.itemconfig(reason, text=text)
                rb = canvas.bbox(reason)
            if rb:
                parts.append(canvas.create_rectangle(rb[0] - 8, rb[1] - 4, rb[2] + 8, rb[3] + 4, fill="#111820", outline=edge or color, width=ew or 1))
            canvas.tag_raise(title)
            canvas.tag_raise(reason)
            # 카드 아래 끝에 바닥을 맞춘다 (pos.edge). 위로 올라가도 이름 밑(y)보다는 위로 가지 않는다
            edge_y = int(h * pos["edge"]) if pos.get("edge") else None
            low = max([b[3] for b in (canvas.bbox(title), canvas.bbox(reason)) if b] or [0])
            if edge_y and low and low + 4 < edge_y:
                for it in parts:
                    canvas.move(it, 0, edge_y - (low + 4))
        elif kind == "timers":
            # 상자 글자가 커져 길어지면 쿨타임 아이콘과 겹친다 → 상자(·바꾸기) 밑으로 내린다
            canvas.timer_y = max(y, left_bottom + 8) if left_bottom is not None else y  # 쿨타임만 다시 그릴 때도 같은 자리
            # 아래 끝 한도를 넘지 않게 (넘으면 상자 아래쪽에 겹쳐 그린다: 우리 상자를 가리는 게 채팅을 가리는 것보다 낫다, 규칙 9)
            canvas.timer_y = min(canvas.timer_y, int(h * BOX_MAX_BOTTOM) - timer_size(h))
            draw_timers(canvas, c, x, canvas.timer_y, h, icon_dir)
        elif kind == "hud":
            lines_list, anchor, compact = (c + (False,))[:3] if isinstance(c, tuple) else (c, "ne", False)
            bw = int(w * BOX_W)
            px = -max(1, round(HUD_PX * scale * BOX_FONT_SCALE.get(payload.get("boxFont"), 1.0)))
            gap = max(2, round(4 * scale))
            ty, texts = y, []
            limit = h * BOX_MAX_BOTTOM - abs(px) * 1.4  # 이 밑으로는 글자를 안 쓴다 (채팅·능력치 창을 가리지 않게)
            for i, (line, head) in enumerate(hud_lines([hud_text(str(l)) for l in lines_list])):
                if head and i:
                    ty += gap * 2  # 묶음 사이를 조금 띄운다
                if ty > limit and texts:
                    if ty + abs(px) * 1.4 > h * BOX_MAX_BOTTOM:
                        # '…' 줄도 한도 안에 안 들어가면 마지막 줄 자리에 쓴다 (예전엔 '…' 이 늘 한 줄만큼 한도 밑으로 나갔다, 2026-10-23 점검)
                        last, lb = texts.pop()
                        canvas.delete(last)
                        ty = lb[1]
                    t = canvas.create_text(x - 10 if anchor == "ne" else x + 10, ty, text="…", anchor=anchor, font=(font, px), fill="#e6e9ec", width=bw)
                    tb = canvas.bbox(t)
                    if tb:
                        texts.append((t, tb))
                    break
                t = canvas.create_text(x - 10 if anchor == "ne" else x + 10, ty, text=line, anchor=anchor,
                                       font=(font, px, "bold") if head else (font, px), fill=HUD_HEAD if head else "#e6e9ec", width=bw)
                tb = canvas.bbox(t)
                if tb and texts and tb[3] > h * BOX_MAX_BOTTOM:
                    # 줄바꿈으로 2~3줄이 되어 한도 밑까지 내려가는 줄은 쓰지 않는다 (한도 검사는 쓰기 전 위치만 봤다, 2026-10-23 점검)
                    canvas.delete(t)
                    t = canvas.create_text(x - 10 if anchor == "ne" else x + 10, ty, text="…", anchor=anchor, font=(font, px), fill="#e6e9ec", width=bw)
                    tb = canvas.bbox(t)
                    if tb:
                        texts.append((t, tb))
                    break
                if tb:
                    texts.append((t, tb))
                    ty = tb[3] + gap
            hb = (min(b[0] for _, b in texts), texts[0][1][1], max(b[2] for _, b in texts), texts[-1][1][3]) if texts else None
            if hb:
                # 상자 크기를 고정: 폭은 글자 폭 한도 그대로, 높이는 이 게임 창에서 본 가장 큰 높이 (줄 수가 바뀔 때마다
                # 상자가 커졌다 작아졌다 해서 '창이 움직인다'고 느꼈다, 2026-10-17 로그: 가로 0.20↔0.25 · 세로 0.15~0.30)
                if compact:
                    # 짧은 상자 (죽어 있을 때 다음 구매·지금 살 것): 큰 상자 높이를 이어받지 않되, 짧은 상자끼리는 가장 큰 크기로 고정
                    # (💰 줄이 골드에 따라 생겼다 없어져 상자가 5초마다 커졌다 작아졌다, 2026-10-20 피드백 #20)
                    small_box = getattr(canvas, "hud_small", {})
                    pw, ph = small_box.get((w, h), (0, 0))
                    bw, bh = max(pw, hb[2] - hb[0]), max(ph, hb[3] - hb[1])
                    small_box[(w, h)] = (bw, bh)
                    canvas.hud_small = small_box
                    bh = max(hb[3] - hb[1], min(bh, int(h * BOX_MAX_BOTTOM) - hb[1]))  # 짧은 상자도 아래 끝 한도 안에
                    x0 = hb[0] if anchor == "nw" else hb[2] - bw
                else:
                    x0 = hb[0] if anchor == "nw" else hb[2] - bw
                    tall = getattr(canvas, "hud_tall", {})
                    tall[(w, h)] = max(tall.get((w, h), 0), hb[3] - hb[1])
                    canvas.hud_tall = tall
                    # 기억한 높이는 위쪽(0.08)에서 시작한 상자 높이일 수 있다 → 지금 시작 위치에서 한도까지만 (죽은 채 상점: 0.30 에서 시작해
                    # 배경이 0.80 까지 내려와 채팅을 가렸다, 2026-10-23 점검)
                    bh = max(hb[3] - hb[1], min(tall[(w, h)], int(h * BOX_MAX_BOTTOM) - hb[1]))
                canvas.create_rectangle(x0 - 10, hb[1] - 8, x0 + bw + 10, hb[1] + bh + 8, fill="#111820", outline="#c8aa6e")
                box_bottom = left_bottom = hb[1] + bh + 8
            for t, _ in texts:
                canvas.tag_raise(t)
        elif kind == "swap":
            sy = (box_bottom if box_bottom is not None else int(h * BOX_Y)) + 6
            sy = min(sy, int(h * BOX_MAX_BOTTOM) - round(timer_size(h) * 1.25) - 4)  # 바꾸기 아이콘도 아래 끝 한도 안에
            left_bottom = draw_swap(canvas, c, x, sy, h, icon_dir, (font, small))


def swap_image(sell_path, buy_path, size):
    """바꾸기 표시: [팔 아이템: 어둡게 + 빨간 ✕] → [살 아이템: 초록 테두리]. Pillow 그림(RGB)"""
    from PIL import Image, ImageDraw
    gap = size // 2
    out = Image.new("RGB", (size * 2 + gap, size), (17, 24, 32))
    for i, path in enumerate((sell_path, buy_path)):
        try:
            icon = Image.open(path).convert("RGB").resize((size, size))
        except (OSError, ValueError):
            icon = Image.new("RGB", (size, size), (40, 48, 56))
        if i == 0:
            icon = Image.blend(icon, Image.new("RGB", (size, size), (0, 0, 0)), 0.45)
        out.paste(icon, (i * (size + gap), 0))
    d = ImageDraw.Draw(out)
    lw = max(2, size // 12)
    d.line([(3, 3), (size - 4, size - 4)], fill=(229, 57, 53), width=lw)
    d.line([(3, size - 4), (size - 4, 3)], fill=(229, 57, 53), width=lw)
    bx = size + gap
    d.rectangle([bx, 0, bx + size - 1, size - 1], outline=(76, 175, 80), width=lw)
    ax, ay = size + gap // 2, size // 2  # 화살표
    d.polygon([(ax - gap // 3, ay - size // 5), (ax + gap // 3, ay), (ax - gap // 3, ay + size // 5)], fill=(200, 170, 110))
    return out


def draw_swap(canvas, ids, x, y, h, icon_dir, font):
    """아이템 칸이 다 찼을 때: 팔 것 ✕ → 살 것 (글 대신 아이콘. 2026-10-15 요청)"""
    import os
    sell, buy = ids
    size = round(timer_size(h) * 1.25)
    item_dir = os.path.join(os.path.dirname(icon_dir), "item") if icon_dir else ""
    path = lambda i: os.path.join(item_dir, f"{i}.webp") if item_dir else ""
    t = canvas.create_text(x + 10, y + size // 2, text="🔁", font=font, fill="#e6e9ec", anchor="w")
    tb = canvas.bbox(t)
    x0 = (tb[2] if tb else x + 30) + 6
    try:
        from PIL import ImageTk
        img = ImageTk.PhotoImage(swap_image(path(sell), path(buy), size), master=canvas)
        canvas.images.append(img)
        canvas.create_image(x0, y, image=img, anchor="nw")
    except Exception:
        canvas.create_text(x0, y + size // 2, text="✕ → ✓", font=font, fill="#e6e9ec", anchor="w")
    r = canvas.create_rectangle(x, y - 4, x0 + size * 2 + size // 2 + 8, y + size + 4, fill="#111820", outline="#c8aa6e")
    canvas.tag_lower(r)
    return y + size + 4


TIMER_SOON = 3  # 이 초 이하로 남으면 숫자를 노랗게 (곧 발동: 미리 자리 잡게)


def timer_text(secs, font):
    """남은 초 글자·글꼴·색: 60초 넘으면 1:05 (칸이 좁아 세 자리부터 글자를 줄인다), 곧 발동이면 노랑"""
    text = str(secs) if secs < 60 else f"{secs // 60}:{secs % 60:02d}"
    if len(text) > 2:
        font = (font[0], -max(10, abs(font[1]) * 3 // 4), font[2])
    return text, font, "#ffd54f" if secs <= TIMER_SOON else "#ffffff"


def draw_timers(canvas, states, x, y, h, icon_dir, tag="timers"):
    """쿨타임 아이콘 한 줄: 아이콘 + 덮개 + 가운데 남은 초. 준비되면 초록 테두리, 돌고 있으면 점선 테두리(예상값)"""
    import os
    size = timer_size(h)
    gap = max(4, size // 6)
    font = ("Malgun Gothic" if IS_WINDOWS else "Apple SD Gothic Neo", -max(12, size * 2 // 5), "bold")  # 픽셀
    try:
        from PIL import ImageTk
    except ImportError:
        ImageTk = None
    canvas.timer_images = []  # 쿨타임 그림은 따로 붙잡는다 (쿨타임만 다시 그릴 때 예전 그림이 쌓이지 않게)
    for i, (aid, name, secs, step, ready) in enumerate(states):
        x0 = x + i * (size + gap)
        path = os.path.join(icon_dir, f"{aid}.webp") if icon_dir and aid else ""
        if path and not os.path.exists(path):
            path = os.path.join(icon_dir, f"{aid}.png")
        if ImageTk:
            try:
                img = ImageTk.PhotoImage(timer_image(path, size, step), master=canvas)
                canvas.timer_images.append(img)
                canvas.create_image(x0, y, image=img, anchor="nw", tags=tag)
            except Exception:
                canvas.create_rectangle(x0, y, x0 + size, y + size, fill="#111820", outline="", tags=tag)
        else:
            canvas.create_rectangle(x0, y, x0 + size, y + size, fill="#111820", outline="", tags=tag)
        if ready:
            canvas.create_rectangle(x0, y, x0 + size, y + size, outline="#4caf50", width=2, tags=tag)
        else:
            canvas.create_rectangle(x0, y, x0 + size, y + size, outline="#c8aa6e", width=1, dash=(3, 2), tags=tag)
            cx, cy = x0 + size / 2, y + size / 2
            text, f, color = timer_text(secs, font)
            canvas.create_text(cx + 1, cy + 1, text=text, font=f, fill="#000000", tags=tag)  # 그림자 (밝은 아이콘 위에서도 보이게)
            canvas.create_text(cx, cy, text=text, font=f, fill=color, tags=tag)


KIND_NAME = {"card": "카드", "hud": "상점 상자", "timers": "쿨타임", "swap": "바꾸기"}
RAISE_EVERY = 1.0  # 초. 보이는 동안 표시 창을 맨 위로 다시 올리는 간격
PARK = (-4000, -4000)  # 보여 줄 게 없을 때 표시 창을 치워 두는 자리 (화면 밖)


# ---------------------------------------------------------------- 표시 창 스레드 (윈도우)
class Overlay(threading.Thread):
    def __init__(self):
        super().__init__(daemon=True)
        self.q = queue.Queue()
        self.payload = {}
        self.enabled = True
        self.preview = False  # 위치 맞추기: 게임이 맨 앞이 아니어도 보이게
        self.status = "대기"
        self.mode = None  # 롤 화면 모드 (game.cfg)
        self.cfg_path = None
        self._running = False
        self.beat = None  # 표시 창이 마지막으로 확인한 시각 (멈춤 진단용, 돌기 시작하면 채운다)
        self._mode_checked = False  # 이번 게임 창에서 화면 모드를 읽어 봤는지 (없으면 0.2초마다 다시 찾지 않게)
        self.icon_dir = None  # 증강 아이콘 폴더 (쿨타임 표시)
        self._perf = {}  # 그리기 처리 시간(ms): 전체 다시 그리기 · 쿨타임만 (한 판 기록에 요약)
        self.live_fn = None  # 지금 상점 열림·죽음 {"shop", "dead"} (desktop 이 연결). 그릴 때마다 묻는다 (with_live)
        self.on_drawn = None  # 실제로 그린 것이 바뀌면 {"kinds", "where"} 로 알린다 (한 판 기록 drawn: 상자가 몇 초 만에 사라졌나)
        self._warmed = set()  # 글꼴을 미리 만든 게임 창 높이
        self.warm_text = ""  # 화면에 나오는 한글 글자들 (desktop 이 화면 파일·데이터에서 모아 넣는다)
        self.warm_heights = []  # 켤 때 미리 잴 게임 창 높이 (desktop 이 지난번 높이를 넣는다)
        self.on_game_size = None  # 새 게임 창 높이를 보면 알린다 (desktop 이 설정에 기억)
        self._drawn = None

    def _perf_add(self, kind, t0):
        v = self._perf.setdefault(kind, [])
        if len(v) < 5000:
            v.append((time.time() - t0) * 1000)

    def perf_summary(self):
        """한 판 동안 표시 창 그리기 시간 {종류: {n, avg, p95, max}} (ms). 부르면 비운다"""
        out = {}
        for k, v in list(self._perf.items()):
            if v:
                v = sorted(v)
                out[k] = {"n": len(v), "avg": round(sum(v) / len(v), 1), "p95": round(v[min(len(v) - 1, int(len(v) * 0.95))], 1),
                          "max": round(v[-1], 1)}
        self._perf = {}
        return out

    # 표시 창이 돌고 있지 않으면(맥, Tk 실패) 큐에 쌓지 않고 값만 바꾼다 (끝없이 쌓이지 않게)
    def _send(self, k, v):
        if self._running:
            self.q.put((k, v))
        elif k == "payload":
            self.payload = v or {}
        else:
            setattr(self, k, v)

    def _report_drawn(self, d):
        # 느린 그리기(SLOW_DRAW_MS)는 걸린 시간과 내용을 받고 기다린 시간을 같이 남긴다 (같은 내용이어도 한 번)
        slow = getattr(self, "_slow", None)
        if slow:
            self._slow = None
            d = {**d, **slow}
            self._drawn = None
        if d != self._drawn:
            self._drawn = d
            if self.on_drawn:
                try:
                    self.on_drawn(d or {"kinds": "", "where": None})
                except Exception:
                    pass

    def update(self, payload):
        self._send("payload", payload)

    def set_enabled(self, on):
        self._send("enabled", bool(on))

    def set_preview(self, on):
        self._send("preview", bool(on))

    def run(self):
        if not IS_WINDOWS:
            self.status = "윈도우에서만 동작"
            return
        import tkinter as tk
        try:
            win = _Win()
            root = tk.Tk()
        except Exception as e:  # 표시 창을 못 만들면 이유를 상태로 보여 준다
            self.status = f"표시 창을 만들 수 없음: {str(e)[:80]}"
            return
        root.title("칼바람 표시")
        root.overrideredirect(True)
        root.attributes("-topmost", True)
        root.attributes("-transparentcolor", KEY)
        root.configure(bg=KEY)
        canvas = tk.Canvas(root, bg=KEY, highlightthickness=0)
        canvas.pack(fill="both", expand=True)
        # 창은 켤 때(게임 전) 한 번만 띄워 두고, 보여 줄 게 없으면 화면 밖 1픽셀로 치운다.
        # 게임 중에 숨겼다 다시 띄우면(deiconify) 창이 활성화돼 게임이 키 입력을 잃을 수 있다
        root.geometry(f"1x1+{PARK[0]}+{PARK[1]}")
        root.update_idletasks()
        win.click_through(root)
        root.update()
        t0 = time.time()
        try:
            # 게임 전에(CPU 상한 전): 지난번 게임 창 높이(없으면 주 모니터 높이)로. 게임 창이 주 모니터와 크기가 다를 수 있다
            # (2026-10-25 아크샨 판: 모니터 1440 · 게임 창 1575 → 게임 시작 뒤 상한 중에 다시 쟀다)
            for hh in dict.fromkeys([h for h in self.warm_heights if h] or [root.winfo_screenheight()]):
                warm_glyphs(canvas, hh, self.warm_text)
                self._warmed.add(hh)
            root.update_idletasks()
        except Exception:
            pass  # 미리 그리기는 빠르게 하려는 것뿐 (실패해도 표시는 그대로)
        self._perf_add("이모지 준비", t0)
        shown, last, placed = False, None, None
        last_main, last_tim = None, None
        raised = 0.0
        self._running = True

        def tick():
            nonlocal shown, last, placed, last_main, last_tim, raised
            self.beat = time.time()
            rect = None
            try:
                rect = step()
            except Exception as e:  # 한 번 오류가 나도 표시 창이 멈추지 않게 (다음 tick 은 그대로 예약)
                self.status = f"표시 오류: {str(e)[:80]}"
            finally:
                # 게임 창이 있으면 0.2초마다(창 이동·전환 따라가기), 없으면 1초마다만 확인
                root.after(200 if rect else 1000, tick)

        def step():
            nonlocal shown, last, placed, last_main, last_tim, raised
            while not self.q.empty():
                k, v = self.q.get_nowait()
                if k == "payload":
                    self.payload = v or {}
                    if getattr(self, "_pay_at", None) is None:
                        self._pay_at = time.time()  # 그리기 전까지 받은 첫 내용 시각 (느린 그리기 기록용)
                elif k == "enabled":
                    self.enabled = v
                elif k == "preview":
                    self.preview = v
                # 같은 내용을 다시 받으면 다시 그리지 않는다 (아래 key 로 비교)
            rect, front = win.game_rect()
            if rect and rect[3] not in self._warmed:
                # 게임 창 크기를 처음 알게 되면(로딩 화면, 카드보다 먼저) 그 크기에서 쓸 글꼴을 미리 만든다
                t0 = time.time()
                try:
                    warm_glyphs(canvas, rect[3], self.warm_text)
                except Exception:
                    pass
                self._warmed.add(rect[3])
                self._perf_add("글꼴 준비", t0)
                if self.on_game_size:
                    self.on_game_size(rect[3])  # 다음에 켤 때 이 높이로 미리 재게 기억
            # 게임 창이 새로 잡히면 화면 모드를 한 번 읽는다 (게임 중 설정을 바꿔도 다음 게임에 반영)
            if rect and not self._mode_checked:
                self.mode, self.cfg_path = read_window_mode(game_install_dirs())
                self._mode_checked = True
            if not rect:
                self.mode = None
                self._mode_checked = False
            # 실제로 그릴 것(카드 평가·상점 상자)이 있을 때만 띄운다. 예전엔 그릴 게 없어도 게임 크기의 투명 창이
            # 게임 위에 늘 떠 있어서, 화면 합성(DWM)이 게임 프레임마다 그 창까지 섞느라 렉이 생길 수 있었다
            try:
                live = self.live_fn() if self.live_fn else None
            except Exception:
                live = None
            pay = with_live(self.payload, live)
            entries = layout(pay, rect[2], rect[3]) if rect else []
            visible = self.enabled and rect and (front or self.preview) and entries and self.mode != "전체 화면"
            if not visible:
                if shown:
                    canvas.delete("all")
                    # Tk 가 기억하는 크기·위치도 같이 바꾼다 (안 그러면 Tk 가 나중에 예전 자리로 되돌린다)
                    root.geometry(f"1x1+{PARK[0]}+{PARK[1]}")
                    win.place(PARK[0], PARK[1], 1, 1)
                    shown, last, placed = False, None, None
                    last_main, last_tim = None, None
                if rect and self.mode == "전체 화면":
                    self.status = "전체 화면이라 표시할 수 없어요 → 롤 설정 > 비디오 > 창 모드를 '테두리 없음'으로"
                else:
                    self.status = "게임 창 없음" if not rect else ("게임 창이 뒤에 있음" if not front else "표시할 내용 없음")
                # 안 그린 이유도 기록 (한 판 기록 판정: 게임 창이 뒤에 있어 안 그린 것을 '상자 없음'으로 보지 않게)
                why = ("표시 꺼짐" if not self.enabled else "게임 창 없음" if not rect else "전체 화면" if self.mode == "전체 화면"
                       else "게임 창이 뒤에 있음" if not (front or self.preview) else "표시할 내용 없음")
                self._report_drawn({"kinds": "", "where": None, "why": why})
            else:
                x, y, w, h = rect
                key = (w, h, repr(entries))
                main = [e for e in entries if e[0] != "timers"]
                tim = [e for e in entries if e[0] == "timers"]
                if key != last and last is not None and last_main == (w, h, repr(main)) and tim and last_tim == len(tim[0][3]):
                    # 쿨타임 숫자만 바뀜 (1초마다): 카드·상자는 그대로 두고 쿨타임만 다시 그린다. 창 크기·위치도 그대로
                    t0 = time.time()
                    _, tx, ty, states = tim[0]
                    canvas.delete("timers")
                    draw_timers(canvas, states, tx - self._box[0], getattr(canvas, "timer_y", ty) - self._box[1], h, self.icon_dir)
                    self._perf_add("쿨타임만", t0)
                    last = key
                elif key != last:  # 내용·게임 창 크기가 바뀌었을 때만 다시 그린다
                    t0 = time.time()
                    canvas.config(width=w, height=h)
                    draw(canvas, pay, w, h, scale=h / 1080, icon_dir=self.icon_dir)
                    # 창은 그린 것 둘레만큼만 (게임 크기 투명 창 X): 겹치는 영역이 작을수록 게임 화면 합성이 가볍다
                    bb = canvas.bbox("all") or (0, 0, 1, 1)
                    bx0, by0 = max(0, bb[0] - 4), max(0, bb[1] - 4)
                    bw, bh = min(w, bb[2] + 4) - bx0, min(h, bb[3] + 4) - by0
                    canvas.move("all", -bx0, -by0)
                    canvas.config(width=bw, height=bh)
                    self._box = (bx0, by0, bw, bh)
                    last = key
                    last_main, last_tim = (w, h, repr(main)), (len(tim[0][3]) if tim else None)
                    placed = None
                    self._perf_add("그리기", t0)
                    now = time.time()
                    ms, lag = (now - t0) * 1000, (now - self._pay_at) * 1000 if getattr(self, "_pay_at", None) else 0
                    self._pay_at = None
                    # 첫 증강 카드가 계산 뒤 3초 넘게 늦게 그려졌다 (2026-10-24 베이가 판) → 그리기 자체인지 기다림인지 남긴다
                    if ms >= SLOW_DRAW_MS or lag >= SLOW_DRAW_LAG_MS:
                        self._slow = {"ms": round(ms), "lag": round(lag)}
                bx0, by0, bw, bh = self._box
                where = (x + bx0, y + by0, bw, bh)
                if where != placed:  # 게임 창이 움직이면 위치만 옮긴다 (활성화 없이 맨 위로)
                    root.geometry(f"{bw}x{bh}+{where[0]}+{where[1]}")
                    win.place(*where)
                    placed, raised = where, time.time()
                elif time.time() - raised >= RAISE_EVERY:
                    win.raise_top()
                    raised = time.time()
                shown = True
                # 무엇을 어디에 그렸는지 (게임 창 비율, 0.05 단위): 실제 게임에서 무엇을 가리는지 기록으로 보려고.
                # 0.05 단위라 초가 바뀌어도 상태 글은 그대로 → 진단 기록에 매초 남지 않는다
                kinds = "·".join(sorted({KIND_NAME.get(k, k) for k, *_ in entries}))
                r5 = lambda v: f"{round(v * 20) / 20:.2f}"
                where_txt = f"가로 {r5(bx0 / w)}~{r5((bx0 + bw) / w)} 세로 {r5(by0 / h)}~{r5((by0 + bh) / h)}"
                self.status = f"표시 중 · {self.mode or '화면 모드 확인 못 함'} {w}×{h} · {kinds} ({where_txt})"
                self._report_drawn({"kinds": kinds, "where": [round(bx0 / w, 3), round(by0 / h, 3), round((bx0 + bw) / w, 3), round((by0 + bh) / h, 3)]})
            return rect

        root.after(200, tick)
        root.mainloop()
