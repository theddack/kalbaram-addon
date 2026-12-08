"""증강 선택 화면 읽기 (윈도우 전용): 게임 창의 카드 이름 줄을 윈도우 기본 글자 인식(Windows.Media.Ocr)으로 읽는다.

- 라이엇 게임 중 데이터(Live Client Data)에는 증강이 없다 (2026-10-14 실제 기록 307초, 증강 고른 뒤에도 없음).
- 화면을 읽기만 한다 (게임 메모리·입력에 손대지 않음). 블리츠 같은 프로그램과 같은 방식.
- 고른 증강: 선택 화면이 떠 있는 동안 처음 클릭한 카드 (마우스 위치·왼쪽 버튼 상태만 읽는다, 게임에 입력을 보내지 않음).
  카드 테두리 색은 등급(실버·골드·프리즘)이라 고른 표시로 쓸 수 없다 (2026-10-14 실제 화면: 세 장 모두 금색인 판).
  클릭을 못 봤으면 None → 화면(app.js)이 '이걸로 선택'을 눌러 달라고 안내한다.

화면 비율 (실제 화면 2026-10-14): 카드 위 테두리 ≈ 0.20, 이름 줄 ≈ 0.46, 새로고침 버튼 ≈ 0.70 (게임 창 높이 비율)
"""
import difflib
import os
import re
import sys
import collections
import threading
import time

IS_WINDOWS = sys.platform == "win32"
NAME_BAND = (0.38, 0.55)  # 이 안의 글자만 카드 이름으로 본다 (게임 창 높이 비율)
SHOP_BAND = (0.06, 0.45)  # 상점 창 위쪽 탭('추천 · 모든 아이템 · 아이템 세트')을 찾는 범위 (실제 기록: 탭 줄 0.10~0.29.
# 2026-10-15 16:10 창(2520x1575)에선 상점 창 윗테두리가 0.31 → 탭이 0.32 밖이라 한 번도 못 찾음)
SHOP_PROBE_AREA = (0.25, 0.04, 0.85, 0.84)  # 못 알아봤을 때 남기는 그림 범위 (가로·세로 비율). 채팅(왼쪽 아래)은 빼고 가운데 상점 자리
# 상점 창 아래쪽 버튼 줄 '판매 · 되돌리기' (영어 Sell · Undo). 2026-10-15 베인 판 증강 칸 그림에 상점이 열린 채 찍혔다:
# 2520x1575 창에서 버튼 줄 y ≈ 0.81, x ≈ 0.35~0.63. 위쪽 탭보다 글자가 또렷하고 띠가 작아 가볍다 → 먼저 본다
SHOP_BOTTOM = ((0.25, 0.75), (0.70, 0.90))
# 상점을 못 알아봤을 때 남기는 그림: 아래 버튼 줄(판매·되돌리기) 띠만. 못 알아본 때는 대개 상점이 닫힌 게임 화면이라
# 넓게(SHOP_PROBE_AREA) 찍으면 챔피언 머리 위 이름표·넓힌 채팅이 들어갔다 (규칙 6, 2026-10-23 점검). 채팅이 넓어도 안 닿게 왼쪽 30% 는 뺀다
SHOP_MISS_AREA = (0.30, 0.70, 0.75, 0.90)
SHOP_FIND_MAX = 4  # 상점에서 자리를 찾아볼 아이템 수 (다음 구매 3 + 바꿀 것 1)
# 상점 안 아이템 자리 찾기 (시험) 끔: 실제 판 4번 모두 확실한 결과 0개이고 한 번에 7.5초(사미라 판)라 게임을 무겁게 한다.
# 찾는 방식을 바꾸기 전까진 상점 그림만 남긴다
SHOP_FIND = False
SHOP_IMGS, SHOP_IMG_GAP = 2, 300.0  # 상점을 알아봤을 때 상점 창 그림: 한 판 최대 장수, 다음 장까지 최소 간격(초)  # (가로 범위, 세로 범위)
OCR_HEIGHT = 900  # 글자 인식은 게임 창 높이가 이보다 크면 줄여서 읽는다 (글자가 커서 지장 없고 훨씬 가볍다. 렉 지적 2026-10-14)
SHOP_SEEN_FOR = 15  # 초. 산 직후 확인 때 이 안에 상점을 알아봤으면 알아본 것 (사고 바로 닫은 경우)
SHOP_PROBES = 3  # 한 판에 상점을 못 알아본 그림을 남기는 최대 횟수 (2026-10-15 실제 판: 상점을 한 번도 못 알아봄)
SHOP_EVERY = 2  # 상점 탭은 이 횟수마다 한 번만 읽는다 (1초마다 → 2초마다)
HUD_EVERY = 30.0  # 초. 증강 칸 찾기 기본 간격 (증강을 고른 직후엔 바로)
SLOW_MS = 250  # 글자 읽기 한 바퀴가 최근 평균 이만큼 넘으면 '느림' → 진단용 그림·덜 중요한 읽기부터 줄인다 (자동 보호)
SLOW_N = 20  # 최근 몇 바퀴로 보는지
SLOW_GRAB_MS = 150  # 화면 잡기 한 번이 이보다 오래 걸리면 그 시각을 기록 (게임 화면이 멈춘 때와 맞춰 보려고. 평소 20ms 안팎)
HUD_SETTLED = 60.0  # 초. 고른 증강을 증강 칸에서 다 찾았으면 다음 고르기 전까지는 이만큼에 한 번만 (확인용)
MAX_AUGMENTS = 4  # 한 판에 고르는 증강 수. 다 찾으면 증강 칸은 다시 안 읽는다 (새로 고르면 그때만)
HUD_EVERY_MISSING = 60.0  # 초. 그 판 선택 화면을 하나도 못 봤으면(증강 215개 전부와 비교해 무겁다) 더 드물게
# 증강 칸을 이만큼 읽고도 아이콘을 하나도 못 찾았으면 주기 읽기를 멈춘다 (고른 직후 확인만 한다).
# 게임 화면 그 자리가 평소엔 능력치 창이라 거의 못 찾는다: 2026-10-18 세나 판 44번 평균 2.9초·최대 8.4초 읽고 0개.
# 고른 증강 정답은 경기 결과(eog)로 맞춰 본다 (세나·그레이브즈·트리스타나 클릭으로 고른 것 4/4)
HUD_GIVE_UP = 6
CARD_Y = (0.18, 0.66)  # 카드 몸통 (이 안을 클릭해야 고른 것. 그 밑 새로고침 버튼은 제외)
CARD_HALF_W = 0.09  # 카드 반폭 (게임 창 너비 비율)
MIN_RATIO = 0.72  # 이름 비슷한 정도 (OCR 이 한두 글자 틀려도 잡게)
INTERVAL = 1.0  # 초 (글자 읽기: 증강 선택 화면이 떠 있거나 막 닫혔을 때)
CALM_EVERY = 3  # 레벨이 그대로인 전투 중엔 증강 이름 줄을 이만큼에 한 번만 (2초 x 3 = 6초). 글자 인식이 CPU 를 가장 많이 쓴다
FAST_AFTER_LEVEL = 20  # 초. 레벨이 오르면 이만큼은 매번 (증강은 레벨에 맞춰 생긴다. 미뤘다 여는 화면은 6초 안에)
# 첫 증강(시작) 다음 증강이 생기는 레벨. 2026-10-15~18 기록 6판 모두 2·3·4번째 고르기가 7·11·15레벨에 오른 뒤였다.
# 선택 화면은 미뤘다 열 수 있어서(사미라 판: 7레벨 뒤 100초) 레벨이 오르고 20초가 지나면 6초에 한 번만 읽어 늦게 떴다 (2026-10-19 지적)
AUG_LEVELS = (7, 11, 15)
PENDING_FOR = 240.0  # 초. 증강 레벨에 오른 뒤 아직 안 골랐으면 이만큼은 1초마다 읽는다 (고르면 바로 그친다)
IDLE_INTERVAL = 2.0  # 초 (선택 화면이 아닐 때. 뜨면 2초 안에 알아채고 그때부터 1초마다)
CLICK_POLL = 0.03  # 초 (선택 화면이 떠 있을 때만 마우스 버튼 확인)
# 카드를 확실히 누른 뒤에는 다음 읽기까지 이만큼만 쉰다 (v0.1.96 P5).
# 선택 화면이 닫혔다고 보려면 여전히 연속 CLOSE_AFTER(2)번 못 읽어야 한다 — 판정 기준은 그대로고
# '한 번 못 읽는 데 걸리는 시간'만 1.0초에서 이 값으로 줄인다. 그래서 정확도는 안 내려가고
# 증강 선택 → 아이템 추천까지가 짧아진다 (기록 기준 가운데 2.5초 → 1초대). 누른 뒤 몇 초뿐이라 CPU 부담도 잠깐이다
CLICK_FAST = 0.35
# 상점 여닫기 키·클릭을 보면 2초를 기다리지 않고 곧바로 상점 창을 읽는다 (2026-10-17 지적: 상점을 열고 닫을 때 상자가 뜨다 말다.
# 우르곳 판: 6:40 에 상점에서 두 번 샀는데 2초 간격 읽기 사이에 열고 닫아서 한 번도 못 알아봄). 키 상태만 읽고 게임에 입력은 안 보낸다
# 이름 줄에 잡힌 상점 글자 (제작할 아이템 선택·가격·능력치 줄). 증강 설명에도 '아이템'·'공격력이 20%'가 있어 좁게 잡는다
SHOP_TEXT = re.compile(r"작할 아이템|아이템 선|^\d{3,5}$|^(공격력|공격 속도|치명타|확률|활률) ?\d")
SHOP_KEYS = (0x50, 0x1B)  # P(상점 기본 키) · ESC(닫기)
SHOP_KEY_DELAY = 0.25  # 초. 키를 누른 뒤 상점 창이 그려질 때까지
# Tab(점수판)을 누르고 있으면 점수판에서 적이 고른 증강 아이콘을 읽는다 (hudicons.BoardReader). 키 상태만 읽는다
BOARD_KEY = 0x09  # VK_TAB
BOARD_DELAY = 0.2  # 초. Tab 을 누른 뒤 점수판이 그려질 때까지 (그때도 누르고 있어야 읽는다)
BOARD_GAP = 6.0  # 초. 점수판 읽기 최소 간격 (Tab 을 자주 눌러도)
BOARD_MAX = 6  # 한 사람 증강 칸 수 (전적 playerAugment1~6. 2026-10-18 전적 39판에 5개 고른 사람이 있었다)
SHOP_CLICK_GAP = 2.0  # 초. 상점이 열려 있을 때 왼쪽 클릭(닫기 ✕)으로 바로 읽기는 이 간격에 한 번만


def norm(s):
    return re.sub(r"[\s\W_]+", "", str(s))


SET_ID = re.compile(r"^(.+)_[QWER]$")  # 스킬 강화 묶음 증강 id (GoH_PentakillAug_Q 등)


class Matcher:
    """증강 이름 목록과 OCR 글자를 맞춘다"""

    def __init__(self, names):
        """names: 증강 이름 목록. (이름, 다른 이름…) 묶음도 받는다 → 다른 이름(영어)으로 읽혀도 이름으로 돌려준다"""
        self.names = {}
        for n in names:
            main, *alts = n if isinstance(n, (tuple, list)) else (n,)
            for a in (main, *alts):
                if a and norm(a) and norm(a) not in self.names:
                    self.names[norm(a)] = main

    def partial(self, text):
        """이름의 일부(2글자 이상)가 보이는지: '포로'·'난사 발동' 처럼 잘려 읽힌 이름. 설명 문장은 길어서 걸러진다"""
        t = norm(text)
        return 2 <= len(t) <= 10 and any(t in k for k in self.names if len(k) > len(t))

    def match(self, text):
        t = norm(text)
        if len(t) == 1 and t in self.names:  # 한 글자 이름 (펜타킬 '둠'): 정확히 같을 때만
            return self.names[t], 1.0
        if len(t) < 2:
            return None, 0.0
        if t in self.names:
            return self.names[t], 1.0
        # 이름이 다른 글자와 붙어 읽힌 경우 ('포로 쇄도 저항'): 3글자 이상 이름이 통째로 들어 있으면 그 이름 (가장 긴 것)
        inside = [k for k in self.names if len(k) >= 3 and k in t and len(t) <= len(k) + 8]
        if inside:
            k = max(inside, key=len)
            return self.names[k], 0.9
        # 잘린 이름이 여러 증강 이름의 앞부분이면 정하지 않는다 (2026-10-17 사미라 판: 설명 창이 가려 '지옥불'만 읽혀
        # 지옥불 영혼으로 짐작 → 실제는 지옥불 난사 발동. 그 짐작 상태에서 카드를 눌러 고른 증강이 틀렸다)
        heads = {n for k, n in self.names.items() if len(k) > len(t) and k.startswith(t)}
        if len(heads) > 1:
            return None, 0.0
        # 짧은 이름(3~5글자)은 한 글자만 틀려도 비율이 확 떨어진다 → 한 글자 차이까지 같은 이름 ('양파상' → 앙파상, 2026-10-14 실제)
        # 두 글자 이름(흡수·공포 등 19개)은 여기에 넣지 않는다: '공격' 같은 흔한 두 글자가 '공포'로 둔갑한다.
        # 2026-12-04 v0.1.96 P1 베이가 판 '흡수'는 글자 인식이 그 칸에서 아무 글자도 못 뽑은 경우라 맞추기를 고쳐도 소용없었다
        if 3 <= len(t) <= 5:
            near = [k for k in self.names if len(k) == len(t) and sum(a != b for a, b in zip(k, t)) == 1]
            if len(near) == 1:
                return self.names[near[0]], 0.8
        best, score = None, 0.0
        for k, n in self.names.items():
            if abs(len(k) - len(t)) > 3:
                continue
            r = difflib.SequenceMatcher(None, t, k).ratio()
            if r > score:
                best, score = n, r
        return (best, score) if score >= MIN_RATIO else (None, score)


def rows_of(words):
    """같은 줄 = 세로 가운데가 가까운 단어끼리 (글자 높이로 나누면 'Heavy'·'Hitter'·'to' 처럼 높이가 다른 단어가
    서로 다른 줄로 갈라졌다: 2026-10-14 윈도우 가상 PC 실측)"""
    rows = []
    for wd in sorted(words, key=lambda r: r[2] + r[4] / 2):
        cy = wd[2] + wd[4] / 2
        row = next((r for r in rows if abs(r["cy"] - cy) <= 0.6 * max(r["h"], wd[4])), None)
        if row:
            row["words"].append(wd)
            row["h"] = max(row["h"], wd[4])
        else:
            rows.append({"cy": cy, "h": wd[4], "words": [wd]})
    return [r["words"] for r in rows]


def shop_bottom_key(width, height):
    return (int(width), int(height))


def find_shop(words, width, height):
    """상점 창이 열려 있으면 위쪽 탭 줄의 위치 {left, right, top} (게임 창 비율), 아니면 None.
    탭 글자 '모든 아이템' 과 '아이템 세트'(또는 '추천')가 한 줄에 있으면 상점 (영어: All Items · Item Sets · Recommended)"""
    for row in rows_of(words):
        text = norm("".join(w[0] for w in sorted(row, key=lambda r: r[1]))).lower()
        ko = "모든아이템" in text and ("아이템세트" in text or "추천" in text)
        en = "allitems" in text and ("itemsets" in text or "recommended" in text)  # 영어 클라이언트·검증용 가상 PC
        # 아래쪽 버튼 줄 (판매 · 되돌리기). 판매는 아이템을 안 골랐으면 흐려서 못 읽는다 → 되돌리기만으로도.
        # 오른쪽 칸 제목 '상위 아이템' 은 탭 글자('모든'→'보든')보다 잘 읽힌다 (2026-10-17 카이사 판 놓친 3번 모두 읽힘)
        ko = ko or "되돌리기" in text or "상위아이템" in text
        en = en or ("sell" in text and "undo" in text)
        if ko or en:
            x0 = min(w[1] for w in row)
            x1 = max(w[1] + w[3] for w in row)
            y0 = min(w[2] for w in row)
            return {"left": round(x0 / width, 4), "right": round(x1 / width, 4), "top": round(y0 / height, 4)}
    return None


def segments(words, gap):
    """OCR 단어들 [(글자, x, y, w, h)] → 같은 줄에서 간격이 gap 보다 크면 나눈 덩어리 [(글자, 가운데 x, y)]
    세 카드 이름이 한 줄로 합쳐져 나와도 카드별로 나눈다"""
    out = []
    for row in rows_of(words):
        row.sort(key=lambda r: r[1])
        cur = [row[0]]
        for r in row[1:]:
            prev = cur[-1]
            if r[1] - (prev[1] + prev[3]) > gap:
                out.append(cur)
                cur = [r]
            else:
                cur.append(r)
        out.append(cur)
    res = []
    for seg in out:
        x0, x1 = seg[0][1], seg[-1][1] + seg[-1][3]
        res.append((" ".join(s[0] for s in seg), (x0 + x1) / 2, min(s[2] for s in seg)))
    return res


OWN_BOX_RIGHT = 0.22  # 애드온 상자(게임 창 왼쪽 위 고정) 오른쪽 끝 (너비 비율). 이 안의 글자는 우리 상자라 증강 이름으로 보지 않는다


def find_offers(words, width, height, matcher, scores=None, min_count=2):
    """카드 이름 덩어리 → [(증강 이름, 가운데 x, 이름 y)] 왼쪽부터. min_count 개 이상 맞아야 선택 화면으로 본다.
    scores: 넘기면 {이름: 맞춘 점수} 를 채운다 (1.0 = 글자가 정확히 같음)"""
    found = {}
    for text, cx, y in segments(words, gap=width * 0.04):
        if not (NAME_BAND[0] * height <= y <= NAME_BAND[1] * height):
            continue
        if cx < width * OWN_BOX_RIGHT:  # 우리 상자 글자 ('허리케인 > 몰락한 왕의 검' 을 읽었다, 2026-10-14 실제 기록)
            continue
        name, score = matcher.match(text)
        if name and (name not in found or found[name][2] < score):
            found[name] = (cx, y, score)
    offers = sorted(((n, v[0], v[1]) for n, v in found.items()), key=lambda o: o[1])
    if scores is not None:
        scores.update({n: v[2] for n, v in found.items()})
    return offers if len(offers) >= min_count else []


def slots(offers, width):
    """[(이름, x, y)] → 왼쪽·가운데·오른쪽 3칸. 3개면 순서대로, 2개면 화면 위치(3등분)로"""
    return [o[0] if o else None for o in _slot_items(offers, width)]


def _slot_items(offers, width):
    if len(offers) == 3:
        return list(offers)
    out = [None, None, None]
    # 카드는 높이 기준으로 가운데에 모여 놓인다 (16:9 약 0.3·0.5·0.7, 32:9 약 0.41·0.5·0.59) → 화면 3등분으로 나누면
    # 아주 넓은 화면에서 두 장이 같은 칸이 되어 하나가 덮어써졌다 (2026-10-23 점검). 가운데와의 거리·두 장 사이 간격으로 정한다
    mid = width / 2
    if len(offers) == 2:
        a, b = sorted(offers, key=lambda o: o[1])
        gap, center = b[1] - a[1], (a[1] + b[1]) / 2
        if abs(center - mid) < gap / 4:  # 가운데를 사이에 두고 양쪽 = 왼쪽·오른쪽
            out[0], out[2] = a, b
        elif center < mid:
            out[0], out[1] = a, b
        else:
            out[1], out[2] = a, b
        return out
    for o in offers:
        out[1 if abs(o[1] - mid) < width * 0.05 else (0 if o[1] < mid else 2)] = o
    return out


def card_pos(offers, width, height):
    """게임 화면 표시가 카드에 정확히 붙도록: 칸별 카드 가운데 x, 이름 줄 y (게임 창 비율). 못 읽은 칸은 옆 칸 간격으로 추정"""
    items = _slot_items(offers, width)
    xs = [o[1] / width if o else None for o in items]
    known = [(i, x) for i, x in enumerate(xs) if x is not None]
    if len(known) >= 2:
        (i0, x0), (i1, x1) = known[0], known[-1]
        step = (x1 - x0) / (i1 - i0)
        xs = [x if x is not None else x0 + (i - i0) * step for i, x in enumerate(xs)]
    ys = [o[2] / height for o in offers]
    return {"xs": [round(x, 4) for x in xs], "nameY": round(sum(ys) / len(ys), 4)}


CARD_REL_X = (-0.3344, 0.0059, 0.3467)  # 카드 가운데: (가로 - 창 가운데) / 창 높이 (16:10 기록 0.291·0.504·0.717 에서)
CARD_NAME_Y = 0.4019  # 카드 이름 줄 (창 높이 비율)
REREAD_TRIES = 3  # 선택 화면이 떠 있는 동안 다시 읽기 최대 횟수 (한 칸 0.05~0.1초)


def default_card_pos(width, height):
    """카드 위치를 아직 못 봤을 때 (이번 창 크기에서 3장을 다 읽은 적이 없을 때) 쓰는 기본 위치"""
    return {"xs": [round(0.5 + r * height / width, 4) for r in CARD_REL_X], "nameY": CARD_NAME_Y}


# 새로고침 버튼: 카드 밑 (이름 줄 기준). 16:10 실제 화면(2026-10-20 영상, 1440×900): 이름 0.41 · 카드 아래 끝 0.66 · 버튼 0.71,
# 16:9 기록: 이름 0.46 · 버튼 0.70 → 이름 + 0.22 ~ 이름 + 0.36 (카드 몸통 CARD_Y 와 겹치는 부분은 카드로 본다)
REROLL_BELOW = (0.22, 0.36)


def reroll_at(pos, x, y):
    """클릭 위치 (게임 창 비율) → 새로고침 버튼을 누른 카드 칸 번호, 아니면 None"""
    if not pos or pos.get("nameY") is None:
        return None
    y0, y1 = max(CARD_Y[1], pos["nameY"] + REROLL_BELOW[0]), pos["nameY"] + REROLL_BELOW[1]
    if not (y0 < y <= y1):
        return None
    for i, cx in enumerate(pos.get("xs") or []):
        if cx is not None and abs(x - cx) <= CARD_HALF_W:
            return i
    return None


# 아래 골드(상점) 버튼: 게임 창 비율 (2026-10-20 영상 1440×900: 가로 0.62 · 세로 0.98). 능력치 창 옆이라 넉넉히
SHOP_BUTTON = ((0.56, 0.68), (0.93, 1.0))


def shop_button_at(rect, hit):
    """화면 클릭 좌표 → 아래 골드(상점 여는) 버튼을 누른 것인가"""
    if not rect or not hit:
        return False
    gx, gy, gw, gh = rect
    rx, ry = (hit[0] - gx) / gw, (hit[1] - gy) / gh
    (x0, x1), (y0, y1) = SHOP_BUTTON
    return x0 <= rx <= x1 and y0 <= ry <= y1


def card_at(pos, x, y):
    """클릭 위치 (게임 창 비율) → 카드 칸 번호. 카드 밖(새로고침 버튼 등)이면 None"""
    if not pos or not (CARD_Y[0] <= y <= CARD_Y[1]):
        return None
    for i, cx in enumerate(pos.get("xs") or []):
        if cx is not None and abs(x - cx) <= CARD_HALF_W:
            return i
    return None


def click_target(pos, now_xy, tap_xy, rerolled):
    """클릭 한 번 → (확실한 카드 칸, 새로고침한 칸, 짐작한 카드 칸, 짐작이 약한가). 앞 셋은 다 None 일 수 있다.

    now_xy: 확인한 순간 마우스 자리, tap_xy: 이미 뗀 클릭이면 직전 확인 때 자리(= 누른 자리에 더 가깝다), 없으면 None.
    이미 뗀 클릭은 '누른 자리'가 고른 카드다. 지금 자리는 뗀 뒤 옮긴 자리라 카드 위여도 짐작으로만
    (2026-11-08 아지르 판: 왼쪽 보석 건틀릿을 고르고 가운데로 옮긴 위치로 '궁극의 각성' 기록 ·
     퀸 판: 직전 위치 짐작(부식)이 카드가 닫힌 뒤 누른 가운데 클릭에 졌다)"""
    rx, ry = now_xy
    if tap_xy is None:
        slot = card_at(pos, rx, ry)
        return slot, (None if slot is not None else reroll_at(pos, rx, ry)), None, False
    px, py = tap_xy
    slot = card_at(pos, px, py)
    rr = None if slot is not None else reroll_at(pos, px, py)
    # 누른 자리가 선택 화면 판(카드 줄 ~ 새로고침 줄) 안인가. 안인데 카드가 아니면 '카드를 누른 것이 아니다'
    below_slot = rr if slot is None else None
    below = slot is None and pos is not None and pos.get("nameY") is not None         and CARD_Y[0] <= py <= pos["nameY"] + REROLL_BELOW[1]
    used = rerolled or [False] * 3
    if rr is not None and used[rr]:
        # 칸마다 새로고침은 한 번뿐: 이미 쓴 버튼 자리는 새로고침을 누른 게 아니라 거기서 카드로 옮겨 누른 것
        # (2026-11-10 퀸 판: 새로 뜬 '불을 밝혀'를 눌렀는데 새로고침으로 보고 이름을 지워 고른 증강을 못 정함)
        rr = None
    # 누른 자리가 카드 아래 새로고침 줄이었으면 '지금 자리'로 하는 짐작은 가장 약한 근거다 — 누른 곳은 카드가 아니었다.
    # (2026-11-29 자헨 판: 이미 쓴 새로고침 자리를 누르고 손을 3번 카드 쪽으로 옮겼는데, 그 옮긴 자리를 3번 카드 클릭으로 보고
    #  1.5초 뒤 실제로 누른 2번 카드(화염 낙인)가 '처음 온 클릭'에 졌다. 새로고침 줄과 카드 줄은 서로 다른 자리다, v0.1.96 P1)
    if slot is None and rr is None:
        guess = card_at(pos, rx, ry)
        # 누른 자리가 선택 화면 판 안이었다면, 그 자리의 칸과 지금 자리의 칸이 같을 때만 짐작한다
        # (손을 옆 칸으로 옮긴 것은 근거가 아니다). 두 칸 사이 틈을 눌렀는데 지금 자리가 옆 칸이면 아무것도 고르지 않는다
        # → 그 선택 화면은 미확정으로 남고, 뒤에 진짜 카드 클릭이 오면 그것이 쓰인다 (2026-11-29 자헨 판, v0.1.96 P1)
        weak = below and guess is not None and below_slot != guess
        if weak:
            guess = None
        return None, (None if guess is not None else reroll_at(pos, rx, ry)), guess, weak
    return slot, rr, None, False


SURE_SCORE = 0.93  # 선택 화면을 못 본 경우(게임 중간에 켬) 증강 칸만으로 인정할 점수
RECOVER_TRIES = 3  # 넓혀 찾기 횟수 (2초 간격)
VERIFY_TRIES = 3  # 클릭으로 잡은 고르기는 증강 칸을 이만큼만 본다 (2초 간격)
VERIFY_FOR = 25  # 초. 고른 뒤 이만큼 증강 칸에서 그 증강을 찾는다 (선택 화면이 사라지는 연출·상점 창에 가려질 때)


def resolve_groups(groups, id_names, offered, scores=None, picked=()):
    """증강 칸에서 읽은 그림 묶음들 → (정한 증강 id 목록, 못 정한 묶음 [이름 목록]).
    - 그림이 같은 증강이 여럿이면(돌진=앙파상) 이번 게임 선택 화면에 떴던 이름으로 가린다
    - 그래도 여럿이면 클릭으로 고른 것으로 (글자를 덜 읽어 '조준경 부착'·'상급 조준경 부착'이 둘 다 떴던 걸로 남은 경우)
    - 선택 화면을 본 게임이면 거기 떴던 증강만 인정한다 (안 뜬 증강을 골랐을 리 없다. 엉뚱한 판정 막기)
    - 선택 화면을 못 봤으면(게임 중간에 켬) 점수가 SURE_SCORE 이상일 때만"""
    ids, unsure = [], []
    for i, g in enumerate(groups):
        g = list(g)
        sc = scores[i] if scores and i < len(scores) else 1.0
        seen = [a for a in g if id_names.get(a) in offered]
        if offered:
            if len(seen) > 1 and len([a for a in seen if id_names.get(a) in picked]) == 1:
                seen = [a for a in seen if id_names.get(a) in picked]
            if len(seen) == 1:
                ids.append(seen[0])
            elif len(seen) > 1:
                unsure.append([id_names.get(a, a) for a in seen])
            continue  # 선택 화면에 없던 그림은 무시
        if sc < SURE_SCORE:
            continue
        if len(g) == 1:
            ids.append(g[0])
        else:
            unsure.append([id_names.get(a, a) for a in g])
    return ids, unsure


class Tracker:
    """한 번 읽을 때마다 결과를 넣으면, 선택지·고른 증강을 정리해 state 로 내보낸다"""

    CLOSE_AFTER = 2  # 연속으로 이만큼 못 읽으면 선택 화면이 닫힌 걸로
    TIP_BACK = 2.0   # 초. 눌렀는데도 선택 화면이 이만큼 그대로면 카드 팁을 도로 보여 준다 (v0.1.96 P5)
    PARTIAL_HOLD = 25  # 초. 잘린 이름만 보여도 열린 걸로 보는 최대 시간 (게임 중 비슷한 글자로 안 닫히는 일 없게)
    # 초. 카드를 안 누르고 닫혔으면 이만큼 기다렸다가 '못 정함'으로 (선택 화면을 잠깐 내렸다 다시 띄우는 경우.
    # 2026-10-17 우르곳 판: 첫 선택 화면이 8초 만에 사라졌다가 2초 뒤 같은 선택지로 다시 떠서 '못 정함'을 먼저 알렸다)
    REOPEN_WAIT = 20

    def __init__(self):
        # clicked: 이번 선택 화면에서 카드를 확실히 눌렀다. 게임 화면의 카드 팁을 바로 지우는 데만 쓴다 —
        # '무엇을 골랐나'는 기존대로 선택 화면이 닫힌 뒤에 정한다 (클릭만으로 고른 것을 확정하지 않는다, v0.1.96 P5)
        self.state = {"offers": None, "picked": None, "seq": 0, "pickSeq": 0, "rerolled": [False] * 3, "clicked": False}
        self._miss = 0
        self._reroll_wait = set()  # 새로고침 버튼을 누른 칸: 새 이름을 읽기 전엔 옛 이름(평가)을 남기지 않는다
        self._reroll_old = {}  # 칸 → (새로고침 전 이름, 누른 시각)
        self._click = None  # 이번 선택 화면에서 처음 클릭한 카드 칸
        self._clicked_at = None  # 그 클릭 시각 (카드 팁을 도로 보여 줄지 재는 데만 쓴다)
        self._guess = None  # 위치를 짐작한 클릭의 칸 (확실한 클릭이 없을 때만 씀)
        self._weak = None  # 가장 약한 근거: 누른 자리가 카드 아래 새로고침 줄이고 손만 카드 쪽으로 옮긴 클릭
        #                    (이번 선택 화면에 다른 클릭이 하나도 없을 때만 쓴다)
        self._last = None
        self._full_at = 0.0  # 이름을 2개 이상 읽은 마지막 시각
        self._pending = None  # 클릭 없이 닫힌 선택지 {"from": 선택지, "at": 시각} (REOPEN_WAIT 안에 다시 뜨면 이어서)

    def new_game(self):
        """새 판: 지난 판 선택 화면에 걸린 것(클릭 없이 닫힌 선택지·새로고침 대기)을 버린다. seq 는 이어서 (화면이 새 선택지로 알게)
        (예전엔 판이 끝나는 순간 남은 _pending 이 다음 판에 '못 정함'을 한 번 알릴 수 있었다, 2026-10-23 점검)"""
        self._miss, self._click, self._guess, self._last, self._pending = 0, None, None, None, None
        self._weak = None
        self._reroll_wait, self._reroll_old = set(), {}

    @property
    def showing(self):
        return self._last is not None

    def click(self, slot, sure=True, weak=False):
        # 카드는 누르는 순간 골라진다 → 이번 선택 화면에서 **처음 온 클릭**이 고른 카드.
        # 그 뒤 클릭은 사라지는 카드 위나 게임 화면을 누른 것
        # (2026-10-17 카이사: 광휘의 검을 누르고 0.6초 뒤 옆 카드를 또 눌러 '빵과 치즈'로 잘못 알림. 예전 기록 3판도 첫 클릭이 맞았다)
        # sure=False: 위치가 짐작인 클릭 (이미 뗀 클릭의 '지금 위치'. 확실 = 직전 확인 때 위치).
        # 2026-11-17 v0.1.94: 예전엔 확실을 짐작보다 늘 먼저 썼는데, 2026-11-08 에 확실·짐작의 뜻이 서로 뒤집히면서
        # (그 전엔 짐작 = 직전 위치) 우선순위만 옛날 그대로 남아 '나중에 온 클릭'이 이기고 있었다.
        # 파이크 253초 · 케이틀린 431초: 먼저 온 짐작이 정답인데 0.6~1.9초 뒤 들어온 클릭에 졌다 (tools/aug_replay.py)
        # weak=True: 누른 자리가 새로고침 줄이라 '카드를 눌렀다'는 근거가 가장 약한 클릭. 먼저 와도 자리를 차지하지 않고,
        # 이번 선택 화면에 다른 클릭이 하나도 없을 때만 쓴다 (2026-11-29 자헨 판: 이미 쓴 새로고침 자리를 누르고 손을
        # 3번 카드 쪽으로 옮긴 것이 1.5초 뒤 실제로 누른 2번 카드를 이겼다. 아예 버리면 판테온 판처럼 맞던 것을 잃는다, v0.1.96 P1)
        if self._last is None or slot is None:
            return
        if weak:
            if self._weak is None:
                self._weak = slot
            return
        if self._click is not None or self._guess is not None:
            return
        if sure:
            self._click = slot
            self._clicked_at = time.time()
            # 카드를 누른 그 순간 게임 화면 카드 팁을 지우라고 알린다. 실제 플레이 15판에서 누른 뒤 팁이 사라지기까지
            # 평균 2.3초, 최대 10.1초 걸렸는데 그 시간의 대부분(평균 1.7~2.0초)이 '선택 화면이 닫혔나'를 다시 보는
            # 주기를 기다린 것이었다 (화면 잡기 느림 0.2~0.3초 · 추천 다시 계산 0.1~0.4초). 고른 것을 정하는 길은 그대로다
            self.state = {**self.state, "clicked": True}
        else:
            self._guess = slot

    def _chosen(self):
        """이번 선택 화면에서 고른 칸: 확실한 클릭, 없으면 짐작한 클릭"""
        if self._click is not None:
            return self._click
        return self._guess if self._guess is not None else self._weak

    REROLL_ANIM = 2.5  # 초. 새로고침 연출 중엔 옛 카드가 잠깐 보여 옛 이름이 다시 읽힌다 → 이 안에 읽힌 옛 이름은 무시

    def reroll(self, slot):
        """새로고침 버튼 클릭 (2026-10-20 피드백 #9: 써 버린 새로고침을 또 권했다). 그 칸은 이번 선택 화면에서 '새로고침 씀'.
        그 칸 이름은 바로 비운다: 새 이름을 못 읽은 채 그 칸을 누르면 옛 이름으로 골랐다 (2026-10-20 v0.1.55 신드라 판:
        세 칸을 다 새로고침한 뒤 '처형 시간'을 골랐는데 옛 이름 '마법 명사수'로 기록, 한 판 내내 틀린 증강으로 계산)"""
        if self._last is None or slot is None:
            return
        # 그 칸을 새로고침했다 = 그 칸은 안 골랐다. 카드를 고르면 선택 화면이 바로 닫히므로, 고른 칸을 새로고침할 수는 없다.
        # 그 칸을 가리킨 앞선 클릭(빗나감·눌렀지만 안 골라짐)은 근거가 아니다 → 지운다. 다른 칸을 가리킨 클릭은 그대로 둔다
        # (2026-12-06 스몰더 판 26.0초: 0번 칸(광휘의 검 업그레이드)을 눌렀지만 안 골라져 0.9초 뒤 그 칸을 새로고침했는데,
        #  그 클릭이 남아 있다가 화면이 닫힐 때 0번 칸의 **새 이름** 축소 엔진을 고른 증강으로 기록했다. 정답은 전부 다 무너뜨려였다, v0.1.96 P0)
        if self._click == slot:
            self._click = None
        if self._guess == slot:
            self._guess = None
        if self._weak == slot:
            self._weak = None
        self._reroll_wait.add(slot)
        rr = list(self.state.get("rerolled") or [False] * 3)
        rr[slot] = True
        if self.state.get("clicked"):
            self.state = {**self.state, "clicked": False}  # 새로고침 = 아직 고르는 중 → 카드 팁을 바로 되돌린다
        if self._last[slot] is not None:
            self._reroll_old[slot] = (self._last[slot], time.time())
            self._last = [None if i == slot else n for i, n in enumerate(self._last)]
            self.state = {**self.state, "offers": list(self._last), "seq": self.state["seq"] + 1, "rerolled": rr}
        else:
            self.state = {**self.state, "rerolled": rr}

    def update_slot(self, slot, name):
        """선택 화면이 떠 있는데 이름이 하나만 읽혔을 때: 그 자리가 비어 있는 칸(새로고침·못 읽음)이면 채운다. 채웠으면 True"""
        if self._last is None or slot is None or self._last[slot] is not None or name in self._last:
            return False
        old = self._reroll_old.get(slot)
        if old and old[0] == name and time.time() - old[1] < self.REROLL_ANIM:
            return False
        self._last = [name if i == slot else n for i, n in enumerate(self._last)]
        self._reroll_wait.discard(slot)
        self._reroll_old.pop(slot, None)
        self.state = {**self.state, "offers": list(self._last), "seq": self.state["seq"] + 1}
        return True

    def feed(self, offers3, pos=None, partial=False):
        """partial: 이름이 하나라도 보이면 True → 아직 선택 화면 (마우스를 올려 카드가 바뀌는 동안 닫혔다고 착각하지 않게.
        v0.1.13 실제 PC: 마우스를 올리자 이름이 '포로'·'난사 발동'으로 잘려 읽혀 닫힘으로 판단, 클릭을 못 잡음)"""
        now = time.time()
        if not offers3 and partial and self._last is not None and now - self._full_at < self.PARTIAL_HOLD:
            self._miss = 0
            return
        if self._pending and (offers3 or now - self._pending["at"] >= self.REOPEN_WAIT):
            frm, self._pending = self._pending["from"], None
            # 안 돌아왔거나 다른 선택지(다음 선택 화면)가 떴다 → 그때 못 정함으로. 다시 뜬 화면을 한 칸 못 읽은 것(빈칸)은 같은 선택지
            # (빈칸 하나를 다른 선택지로 보고 '못 정함'을 먼저 알린 뒤, 이어서 고르면 고른 것이 하나 더 생겼다)
            if not offers3 or not all(n is None or n == f for n, f in zip(offers3, frm)):
                self.state = {**self.state, "picked": None, "pickedFrom": frm, "pickedSlot": None, "replaces": None, "by": "click",
                              "pickSeq": self.state["pickSeq"] + 1}
        if offers3 and self._reroll_old:
            # 새로고침 연출 중 다시 읽힌 옛 이름은 빈칸으로 (REROLL_ANIM 초 안)
            offers3 = [None if (i in self._reroll_old and n == self._reroll_old[i][0] and now - self._reroll_old[i][1] < self.REROLL_ANIM) else n
                       for i, n in enumerate(offers3)]
            if not any(offers3):
                self._miss = 0  # 옛 카드만 보였다 = 아직 선택 화면 (닫힘으로 세지 않는다)
                return
        if (offers3 and self._last is not None and None in offers3
                and any(n and n in self._last and self._last.index(n) != i for i, n in enumerate(offers3))):
            # 아는 이름이 다른 칸 자리에서 읽혔다 = 카드 위에 뜬 설명 창(툴팁) 제목. 선택지·카드 위치를 바꾸지 않는다
            # (2026-10-24 빅토르 판: 왕관의 무게 설명 창 제목을 가운데 칸으로 읽어 위치가 틀어지고, 왕관의 무게 클릭이 빈칸으로 기록 →
            #  한 판 내내 첫 증강이 계산에서 빠짐)
            self._full_at = now
            self._miss = 0
            return
        if offers3:
            self._full_at = now
            self._miss = 0
            # 눌렀는데도 선택 화면이 이만큼 지나도록 그대로 읽히면 = 그 클릭으로는 안 골라졌다 (새로고침·빗나간 클릭·인식 실패).
            # 카드 팁을 도로 보여 준다. 팁을 지우는 것만 되돌리고 '무엇을 눌렀나'(_click)는 그대로 둔다 — 선택 확정 쪽은 안 건드린다
            if self.state.get("clicked") and now - (self._clicked_at or 0) >= self.TIP_BACK:
                self.state = {**self.state, "clicked": False}
            if pos and pos != self.state.get("pos"):
                self.state = {**self.state, "pos": pos}
            rerolling = any(offers3[i] is None for i in self._reroll_wait)
            if (self._last is not None and offers3 != self._last and None in offers3 and not rerolling
                    and all(n is None or n == old for n, old in zip(offers3, self._last))):
                return  # 일부 칸만 못 읽음(설명 창·마우스가 가림) → 같은 선택지 그대로 (클릭도 그대로)
            # 새 화면 이름을 다 못 읽었어도(한 칸 빈칸) 아는 이름이 하나도 없고 두 칸 이상 다르면 다음 선택 화면이다
            # (2026-10-28 바드 판: 죽지 않아를 누르자 바로 뜬 다음 화면을 '최첨단 발명가 / ? / 광휘의 검'으로 읽어 고른 것을 잃었다)
            # 새로고침 대기 칸이 있어도 본다: 새로고침 연출 중엔 나머지 칸이 옛 이름 그대로라 아래 조건에 걸리지 않는다.
            # 새로고침한 칸 새 이름을 읽기 전에 다른 카드를 누르고 다음 화면이 뜨면, 그 칸 빈칸을 '새로고침 중'으로 보고 고른 것을 잃었다
            if (self._last is not None and self._chosen() is not None
                    and sum(1 for a, b in zip(offers3, self._last) if a and b and a != b) >= 2
                    and not any(a and a in self._last for a in offers3)):
                # 카드를 누른 뒤 닫히지 않고 바로 세 칸이 다 다른 선택 화면이 떴다 = 누른 카드를 고르고 다음 선택 화면 (2026-10-22 하이머딩거 판:
                # 유레카를 누르고 3초 뒤 다른 선택 화면이 바로 떠서 유레카를 '고른 증강'으로 못 셌다)
                self.state = {**self.state, "picked": self._last[self._chosen()], "pickedFrom": self._last,
                              "pickedSlot": self._chosen(),
                              "replaces": None, "by": "click", "pickSeq": self.state["pickSeq"] + 1}
                self._last, self._click, self._guess, self._weak = None, None, None, None
                self._reroll_wait, self._reroll_old = set(), {}
                self.state = {**self.state, "rerolled": [False] * 3}
            # 새로고침으로 비워 둔 칸의 새 이름만 읽혔다 = 같은 선택 화면 → 그 전 클릭을 그대로 둔다.
            # (2026-11-17 v0.1.93 파이크 판 9:36: 불여우(1번 칸)를 누른 0.3초 뒤에 새로고침한 3번 칸 이름이 읽혀
            #  클릭이 지워졌고, 카드가 닫힌 뒤의 화면 클릭을 고른 것으로 봐서 '대지의 영혼'으로 기록됐다.
            #  경기 결과 정답은 불여우였다). 새로 채워진 칸 말고 다른 칸이 하나라도 바뀌면 다음 선택 화면이라 아래로 간다
            if (self._last is not None and offers3 != self._last
                    and all(a == b or (b is None and i in self._reroll_wait) for i, (a, b) in enumerate(zip(offers3, self._last)))):
                self._reroll_wait = {i for i in self._reroll_wait if offers3[i] is None}
                for i, n in enumerate(offers3):
                    if n is not None:
                        self._reroll_old.pop(i, None)
                self._last = list(offers3)
                self.state = {**self.state, "offers": list(offers3), "seq": self.state["seq"] + 1}
                return
            if offers3 != self._last:  # 새 선택지 (새로고침 포함): 그 전 클릭은 무효
                # 새로고침한 칸을 아직 못 읽었으면 그 칸은 비운다 (예전엔 바뀌기 전 카드 평가가 새 카드 위에 남았다, 피드백 #7)
                self._reroll_wait = {i for i in self._reroll_wait if offers3[i] is None}
                rr = self.state.get("rerolled") or [False] * 3
                if self._last is not None and not rerolling and sum(1 for a, b in zip(offers3, self._last) if a and b and a != b) == 3:
                    rr = [False] * 3  # 세 칸이 다 바뀐 다른 선택 화면 (다음 증강 레벨)
                self._last, self._click, self._guess, self._weak = offers3, None, None, None
                self.state = {**self.state, "offers": offers3, "seq": self.state["seq"] + 1, "rerolled": list(rr),
                              "clicked": False}  # 새 선택 화면: 카드 팁을 다시 보여 준다
            return
        if self._last is None:
            return
        self._miss += 1
        if self._miss >= self.CLOSE_AFTER:
            if self._chosen() is None:
                # 카드를 안 눌렀다: 화면만 내렸을 수 있다 → 카드 표시는 지우고, 고른 것은 REOPEN_WAIT 뒤에 정한다
                self._pending = {"from": self._last, "at": now}
                self.state = {**self.state, "offers": None, "pos": None}
            else:
                # 누른 칸은 아는데 그 칸 이름을 못 읽었으면(새로고침 직후 클릭) picked 는 None 이다 →
                # 어느 칸을 눌렀는지(pickedSlot)를 같이 남겨 화면이 '그 칸 이름을 못 읽었다'고 알릴 수 있게 한다.
                # 2026-11-15 그레이브즈 판: 0번 칸을 새로고침하고 1.6초 만에 눌러 '검을 뽑아라'를 이름 없이 잃었다 (v0.1.94)
                self.state = {**self.state, "offers": None, "pos": None, "picked": self._last[self._chosen()], "pickedFrom": self._last,
                              "pickedSlot": self._chosen(),
                              "replaces": None, "by": "click", "pickSeq": self.state["pickSeq"] + 1}
            self._last, self._click, self._guess, self._weak, self._miss = None, None, None, None, 0
            self._reroll_wait = set()
            self._reroll_old = {}
            self.state = {**self.state, "rerolled": [False] * 3}


# ---------------------------------------------------------------- 윈도우: 화면 잡기 + 글자 인식
def lower_thread(level=-2):
    """지금 스레드의 우선순위를 낮춘다. -2 = 가장 낮게 (무거운 아이콘 비교가 게임·애드온 창보다 뒤에 돌게),
    -1 = 조금 낮게 (글자 읽기: 게임보다는 뒤에, 너무 낮으면 클릭을 놓친다)"""
    try:
        import ctypes
        k = ctypes.windll.kernel32
        k.GetCurrentThread.restype = ctypes.c_void_p
        k.SetThreadPriority.argtypes = [ctypes.c_void_p, ctypes.c_int]
        k.SetThreadPriority(k.GetCurrentThread(), level)  # -2 LOWEST, -1 BELOW_NORMAL
    except Exception:
        pass


class _Capture:
    def __init__(self):
        import ctypes
        from ctypes import wintypes
        self.ct, self.wt = ctypes, wintypes
        self.u, self.g = ctypes.windll.user32, ctypes.windll.gdi32
        self.u.GetDC.restype = wintypes.HDC
        self.u.GetDC.argtypes = [wintypes.HWND]
        self.u.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
        self.g.CreateCompatibleDC.restype = wintypes.HDC
        self.g.CreateCompatibleDC.argtypes = [wintypes.HDC]
        self.g.CreateCompatibleBitmap.restype = wintypes.HBITMAP
        self.g.CreateCompatibleBitmap.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
        self.g.SelectObject.restype = wintypes.HGDIOBJ
        self.g.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
        self.g.BitBlt.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                  wintypes.HDC, ctypes.c_int, ctypes.c_int, wintypes.DWORD]
        self.g.GetDIBits.argtypes = [wintypes.HDC, wintypes.HBITMAP, wintypes.UINT, wintypes.UINT,
                                     ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT]
        self.g.DeleteObject.argtypes = [wintypes.HGDIOBJ]
        self.g.StretchBlt.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                      wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.DWORD]
        self.g.SetStretchBltMode.argtypes = [wintypes.HDC, ctypes.c_int]
        self.g.DeleteDC.argtypes = [wintypes.HDC]
        self.on_slow = None  # (ms, 너비, 높이) → 느린 화면 잡기를 기록하는 곳

    def grab(self, x, y, w, h, tw=None, th=None):
        """화면 (x, y, w, h) → BGRA 바이트 (위에서 아래로). tw·th 를 주면 그 크기로 줄여서 (StretchBlt, 부드럽게)"""
        tw, th = tw or w, th or h
        ct = self.ct

        class BIH(ct.Structure):
            _fields_ = [("biSize", ct.c_uint32), ("biWidth", ct.c_int32), ("biHeight", ct.c_int32),
                        ("biPlanes", ct.c_uint16), ("biBitCount", ct.c_uint16), ("biCompression", ct.c_uint32),
                        ("biSizeImage", ct.c_uint32), ("biXPelsPerMeter", ct.c_int32), ("biYPelsPerMeter", ct.c_int32),
                        ("biClrUsed", ct.c_uint32), ("biClrImportant", ct.c_uint32)]
        sdc = self.u.GetDC(None)
        mdc = self.g.CreateCompatibleDC(sdc)
        bmp = self.g.CreateCompatibleBitmap(sdc, tw, th)
        old = self.g.SelectObject(mdc, bmp)
        t0 = time.time()
        try:
            if (tw, th) == (w, h):
                self.g.BitBlt(mdc, 0, 0, w, h, sdc, x, y, 0x00CC0020)  # SRCCOPY
            else:
                self.g.SetStretchBltMode(mdc, 4)  # HALFTONE (줄여도 글자가 덜 뭉개지게)
                self.g.StretchBlt(mdc, 0, 0, tw, th, sdc, x, y, w, h, 0x00CC0020)
            bih = BIH(ct.sizeof(BIH), tw, -th, 1, 32, 0, 0, 0, 0, 0, 0)
            buf = ct.create_string_buffer(tw * th * 4)
            self.g.GetDIBits(mdc, bmp, 0, th, buf, ct.byref(bih), 0)
            ms = (time.time() - t0) * 1000
            if ms > SLOW_GRAB_MS and getattr(self, "on_slow", None):
                self.on_slow(round(ms), w, h)
            return buf.raw
        finally:
            self.g.SelectObject(mdc, old)
            self.g.DeleteObject(bmp)
            self.g.DeleteDC(mdc)
            self.u.ReleaseDC(None, sdc)


class _Ocr:
    def __init__(self):
        from winrt.windows.globalization import Language
        from winrt.windows.media.ocr import OcrEngine
        eng = None
        for tag in ("ko", "ko-KR"):
            lang = Language(tag)
            if OcrEngine.is_language_supported(lang):
                eng = OcrEngine.try_create_from_language(lang)
                break
        self.lang = "ko"
        if eng is None:
            # 한국어 글자 인식이 없으면 윈도우 언어로 (영어 이름으로 맞춘다. 검증용 윈도우 가상 PC도 이 경우)
            eng = OcrEngine.try_create_from_user_profile_languages()
            self.lang = "윈도우 언어"
        if eng is None:
            raise RuntimeError("윈도우 글자 인식이 없어요 (설정 > 시간 및 언어 > 언어 > 한국어 > 언어 옵션 > 광학 문자 인식)")
        self.engine = eng
        self._make = None  # 이미지 만들기에 성공한 방법 (한 번 찾으면 계속 쓴다)

    def bitmap(self, bgra, w, h):
        """BGRA 바이트 → SoftwareBitmap. pywinrt 버전마다 받는 인자가 달라서 되는 방법을 찾는다
        (v0.1.12 실제 PC: 'Invalid parameter count' 로 모두 실패했음)"""
        from winrt.windows.graphics.imaging import BitmapAlphaMode, BitmapPixelFormat, SoftwareBitmap
        from winrt.windows.storage.streams import DataWriter
        fmt, alpha = BitmapPixelFormat.BGRA8, BitmapAlphaMode.PREMULTIPLIED

        def buffer():
            dw = DataWriter()
            dw.write_bytes(bgra)
            return dw.detach_buffer()

        ways = [
            ("버퍼 4인자", lambda: SoftwareBitmap.create_copy_from_buffer(buffer(), fmt, w, h)),
            ("버퍼 5인자", lambda: SoftwareBitmap.create_copy_from_buffer(buffer(), fmt, w, h, alpha)),
            ("빈 이미지에 복사", lambda: _copy_into(SoftwareBitmap(fmt, w, h, alpha), buffer())),
            ("바이트 바로", lambda: SoftwareBitmap.create_copy_from_buffer(bgra, fmt, w, h)),
        ]
        if self._make:
            ways = [x for x in ways if x[0] == self._make] + [x for x in ways if x[0] != self._make]
        errors = []
        for name, make in ways:
            try:
                bmp = make()
                self._make = name
                return bmp
            except Exception as e:
                errors.append(f"{name}: {str(e)[:60]}")
        raise RuntimeError("이미지 만들기 실패 — " + " / ".join(errors))

    def words(self, bgra, w, h):
        import asyncio
        bmp = self.bitmap(bgra, w, h)
        try:
            res = asyncio.run(self._recognize(bmp))
        except Exception as e:
            raise RuntimeError(f"글자 인식 실패 ({self._make}): {str(e)[:100]}") from None
        out = []
        for line in res.lines:
            for wd in line.words:
                r = wd.bounding_rect
                out.append((wd.text, r.x, r.y, r.width, r.height))
        return out

    async def _recognize(self, bmp):
        return await self.engine.recognize_async(bmp)


def _copy_into(bmp, buf):
    bmp.copy_from_buffer(buf)
    return bmp


class _Mouse:
    """왼쪽 버튼을 새로 누른 순간의 화면 좌표 (GetAsyncKeyState·GetCursorPos 로 읽기만 한다)"""

    def __init__(self):
        import ctypes
        from ctypes import wintypes
        self.ct, self.wt = ctypes, wintypes
        self.u = ctypes.windll.user32
        self.u.GetAsyncKeyState.restype = ctypes.c_short
        self.down = False

    def pressed(self, vk):
        """키를 새로 누른 순간만 True (누르고 있는 동안은 한 번만)"""
        downs = self.__dict__.setdefault("keys", {})
        down = bool(self.u.GetAsyncKeyState(vk) & 0x8000)
        hit = down and not downs.get(vk, False)
        downs[vk] = down
        return hit

    def held(self, vk):
        """지금 누르고 있나"""
        return bool(self.u.GetAsyncKeyState(vk) & 0x8000)

    def clicked(self):
        st = self.u.GetAsyncKeyState(0x01)  # VK_LBUTTON
        down = bool(st & 0x8000)
        # 맨 아래 비트 = 지난 확인 뒤에 눌렸던 적 있음: 두 번 확인 사이에 눌렀다 뗀 짧은 클릭도 잡는다.
        # 게임 중 CPU 상한으로 이 스레드가 잠깐 못 돌면 '지금 눌림'만으로는 카드 클릭을 놓쳤다
        # (2026-10-25 알리스타 판: 새로고침 2초 뒤 빛의 인도자 결의를 고른 클릭이 기록에 없어 한 판 내내 빠짐)
        tapped = bool(st & 0x0001) and not down
        pt = self.wt.POINT()
        self.u.GetCursorPos(self.ct.byref(pt))
        cur, prev = (pt.x, pt.y), getattr(self, "at", None)
        hit = None
        if (down or tapped) and not self.down:
            hit = cur
            if tapped and prev and prev != cur:
                # 이미 뗀 클릭은 지금 위치가 누른 자리가 아닐 수 있다 → 직전 확인 때 위치도 붙인다 (x, y, 직전 x, 직전 y).
                # 2026-10-28 바루스 판: 한 발에 두 놈을 누르고 바로 마우스를 아래로 내려 클릭이 화면 맨 아래(0.999)로 기록, 고른 것을 잃었다
                hit = cur + prev
        self.at = cur
        self.down = down
        return hit


class _ClickWatch(threading.Thread):
    """선택 화면이 떠 있는 동안만 왼쪽 클릭을 따로 지켜본다 (읽기 스레드는 글자 읽기 0.1~1.5초 동안 클릭을 못 봤다).
    2026-10-18 아우렐리온 솔 판: 가운데 카드(환영 무기)를 누른 클릭이 읽는 중에 빠지고, 닫히는 중 누른 오른쪽 카드가 고른 것으로 잡혔다"""

    def __init__(self, armed):
        super().__init__(daemon=True, name="클릭 지켜보기")
        self.armed = armed  # 선택 화면이 떠 있나 (함수)
        self.clicks = collections.deque(maxlen=20)  # (화면 x, y)

    def run(self):
        mouse = _Mouse()
        while True:
            if self.armed():
                hit = mouse.clicked()
                if hit:
                    self.clicks.append(hit)
                time.sleep(CLICK_POLL)
            else:
                mouse.down = True  # 화면이 뜨기 전부터 누르고 있던 버튼은 새 클릭으로 세지 않는다
                mouse.u.GetAsyncKeyState(0x01)  # '지난 확인 뒤 눌림' 표시도 비운다 (화면 뜨기 전 클릭이 첫 확인에 잡히지 않게)
                mouse.at = None  # 직전 위치는 화면이 떠 있는 동안 것만
                time.sleep(0.2)


class Reader(threading.Thread):
    """게임 창이 맨 앞일 때 1초마다 카드 이름 줄을 읽는다. game_rect() → ((x, y, w, h) | None, 맨 앞 여부)"""

    def __init__(self, game_rect, names_fn):
        super().__init__(daemon=True, name="증강 인식")
        self.game_rect = game_rect
        self.names_fn = names_fn  # 증강 이름 목록 (데이터 갱신 후 바뀔 수 있어서 함수)
        self.tracker = Tracker()
        self.enabled = True
        self.status = "대기"
        self.beat = None
        self.last_ms = None
        self.near = None  # 반쯤 읽은 글자 (진단 기록용)
        self.shop = None  # 상점 창 위치 (열려 있을 때만)
        self.hud = None  # 증강 칸 아이콘 읽기 (hudicons.HudReader). numpy·Pillow 가 없으면 None
        self.hud_ids = []  # 증강 칸에서 읽은 고른 증강 id (칸 순서)
        self.icon_dir = None
        self.offered = set()  # 이번 게임 선택 화면에서 본 증강 이름 (같은 그림 묶음을 가릴 때)
        self.rec = None  # 한 판 기록 (gamelog.GameRecorder)
        self.on_change = None  # 선택지·고른 증강·상점 열림이 바뀌면 부른다 (애드온 화면을 바로 깨워 카드 평가를 늦지 않게)
        self.hud_unsure = []  # 증강 칸에 있지만 묶음 중 어느 것인지 못 정한 것 [이름 목록]
        # 증강 칸은 그 판 선택 화면에 떴던 증강하고만 비교한다 (215개 전부와 비교하던 전체 모드보다 훨씬 가볍다.
        # 안 뜬 증강은 어차피 인정하지 않았다). 선택 화면을 하나도 못 봤으면(게임 중간에 켬) 전부와 · 60초마다.
        # numpy·Pillow 는 게임에서 처음 읽을 때 불러온다
        self.on_heavy = None  # 한 번 크게 쓰고 끝난 작업 뒤에 부른다 (메모리 반납)
        self.live_fn = None  # 게임 데이터 (레벨·죽음)를 돌려주는 함수
        self._level = None
        self._fast_until = 0.0
        self._pending_until = 0.0  # 증강 레벨에 올랐고 아직 안 고른 동안 (이 시각까지)
        self.size_hint = None  # 게임 창 높이 → 지난 게임에서 찾은 증강 칸 아이콘 크기 (함수)
        self.size_save = None  # (게임 창 높이, 크기) 를 저장하는 함수
        self._perf = {}  # 종류별 처리 시간(ms) 목록: 이름 줄·상점·증강 칸·넓혀 찾기 (한 판 기록에 요약)
        self._lock = threading.Lock()  # 증강 칸 스레드의 결과 반영 ↔ 새 게임 시작
        self._recover = None  # 넓혀 찾기 (선택지를 잘못 읽었을 때) {"from", "click", "tries", "known"}
        self._picked_names = set()  # 이번 게임에서 고른 증강 이름 (넓혀 찾기에서 빼려고)
        # 그중 '선택 화면에서 고른 것'만 (증강 칸 읽기가 스스로를 되먹이지 않게 — v0.1.96 P1 보완).
        # 증강 칸으로 알아낸 이름을 다시 증강 칸 다툼의 기준으로 쓰면, 한 번 잘못 읽은 것이 그대로 굳는다
        self._clicked_names = set()
        self._verify = None  # 확인 중인 고르기 {"from": [이름 3개], "click": 클릭으로 짐작한 이름, "until": 시각}
        self._fix = None  # 증강 칸으로 고친 결과 (증강 칸 스레드 → 읽기 스레드로 넘긴다)
        # 확인 시간 안에 증강 칸에서 못 찾은 클릭 짐작 [{"from", "click"}]. 나중에 증강 칸에 그 선택지 중 다른 것이
        # 나타나면 그걸로 고친다 (2026-10-15 케일 판: 확인은 2초 차이로 끝났고, 틀린 짐작 '극악무도'가 끝까지 남아
        # 고른 증강이 4개로 차서 마지막 선택 화면 카드가 안 떴다)
        self._unverified = []
        # 증강 칸 자리 → 그 자리에서 정해진 증강 id. 고른 증강은 칸 순서대로 들어가고 바뀌지 않는다.
        # 그림이 같은(색만 다른) 증강 쌍이 있어 넓혀 찾기가 이미 정한 칸을 다른 증강으로 읽었다
        # (2026-10-15 베인 판: 시작부터 끝까지 칸 → 포로 쇄도, 취약 칸 → 궁극의 히드라. 실제로 고른 부메랑 투척을 포로 쇄도로 '고침')
        self._slot_ids = {}
        self._shop_probe = 0.0  # 아이템을 산 직후(상점이 열려 있었을 것) 상점을 못 알아봤으면 이 시각까지 한 번 그림을 남긴다
        self._shop_probes = 0
        self._shop_imgs, self._shop_img_at = 0, 0.0
        self._inv = None
        self.shop_targets = []  # 상점에서 자리를 찾아볼 아이템 id (화면이 보낸 추천·바꿀 아이템)
        self._shop_icon = None  # 찾은 상점 아이콘 크기 (게임 창 높이 비율)
        self._last_rect = None
        self.protect = False  # 자동 보호 중 (느릴 때 덜 중요한 일부터 줄임)
        self._load = []  # 최근 글자 읽기 한 바퀴 시간(ms)
        self._counts = {}  # 한 판 동안 센 것: 상점 읽기·알아봄, 보호 켬 등 (기록 요약)
        self._bottom_ok = set()  # 상점 아래 버튼 줄로 상점을 알아본 적이 있는 게임 창 크기 (그러면 위쪽 띠는 안 읽는다)
        self.board = None  # Tab 점수판 읽기 (hudicons.BoardReader)
        self._card_hint = {}  # 게임 창 크기 → 3장 다 읽었을 때 카드 위치 (못 읽은 칸 다시 읽을 자리)
        self._reread_n = 0  # 이번 선택 화면에서 다시 읽은 횟수
        self._verified = set()  # 비슷하게만 맞은 칸을 이미 다시 확인한 선택지
        self.board_on = False  # 설정 '점수판 적 증강 읽기 (시험)' (기본 꺼짐: 안정화 기획서)
        self.board_reads = 0  # 이번 판 점수판 읽은 횟수 (판 끝 대조 줄에)
        self.enemy_augs = {}  # 점수판에서 읽은 적 증강 {챔피언 id: [증강 id]}
        self.board_unsure = {}  # 그림이 같은 증강이라 못 정한 것 {챔피언 id: [[이름 목록]]}
        self._board_now = False
        self._board_busy = False
        self._board_at = 0.0

    @property
    def state(self):
        return {**self.tracker.state, "status": self.status, "ms": self.last_ms, "near": self.near, "shop": self.shop,
                "hudPicked": list(self.hud_ids), "hudUnsure": [list(g) for g in self.hud_unsure],
                "enemyAugs": {c: list(v) for c, v in self.enemy_augs.items()},
                "boardUnsure": {c: [list(g) for g in v] for c, v in self.board_unsure.items()}}

    # 카드 아이콘 자리 (카드 가운데 xs 기준 좌우 폭, 이름 줄 위). 2026-12-04: 지금까지 저장한 그림은 이름 줄(NAME_BAND)뿐이라
    # '카드 아이콘으로 이름 되찾기'를 저장된 자료로는 재 볼 수 없었다 → 한 판에 한 장만 받아 둔다 (다음 판에서 확인용).
    # 카드 안쪽만 잘라서 소환사 이름·채팅이 들어가지 않게 한다
    ICON_BOX = (0.035, 0.235, 0.385)  # 카드 가운데에서 좌우 비율 · 위 · 아래 (게임 창 비율)

    def _save_card_icons(self, cap, rect, pos):
        """선택 카드 세 장의 아이콘 자리를 한 판에 한 번만 저장한다 (인식에는 안 쓴다)"""
        if not self.rec or self.protect or getattr(self, "_icons_saved", False):
            return
        xs = (pos or {}).get("xs") or []
        if len(xs) != 3:
            return
        gx, gy, gw, gh = rect
        dx, t, b = self.ICON_BOX
        y0, y1 = int(gh * t), int(gh * b)
        shots = []
        for cx in xs:
            x0, x1 = int(gw * (cx - dx)), int(gw * (cx + dx))
            if x0 < 0 or x1 > gw or x1 - x0 < 10 or y1 - y0 < 10:
                return
            shots.append(self.rec.image("cardicon", cap.grab(gx + x0, gy + y0, x1 - x0, y1 - y0), x1 - x0, y1 - y0))
        self.rec.event("cardicon", {"images": shots, "xs": xs, "box": list(self.ICON_BOX), "window": [gw, gh]})
        self._icons_saved = True

    def scan_hud(self, cap, rect, game_n=None):
        import numpy as np
        import hudicons
        gx, gy, gw, gh = rect
        l, t, r, b = hudicons.REGION
        x0, y0, x1, y1 = int(gw * l), int(gh * t), int(gw * r), int(gh * b)
        raw = cap.grab(gx + x0, gy + y0, x1 - x0, y1 - y0)
        rgb = np.frombuffer(raw, dtype=np.uint8).reshape(y1 - y0, x1 - x0, 4)[..., [2, 1, 0]]
        if self.rec and self.offered and not getattr(self, "_area_saved", False) and not self.protect:
            # 증강 칸이 화면 어디 있는지 보려고 한 판에 한 장: 아래 가운데만 (채팅·이름이 들어가지 않게 좌우 30% 는 뺀다)
            # 해상도에 따라 HUD 가 왼쪽으로 치우친다 (2520x1575: 초상화가 너비 33%) → 12~70%, 아래 20% 띠
            ax0, ax1, ay0 = int(gw * 0.12), int(gw * 0.70), int(gh * 0.80)
            self.rec.event("hudarea", {"image": self.rec.image("hudarea", cap.grab(gx + ax0, gy + ay0, ax1 - ax0, gh - ay0), ax1 - ax0, gh - ay0),
                                       "box": [0.12, 0.80, 0.70, 1.0], "window": [gw, gh]})
            self._area_saved = True
        by_name = {n: i for i, n in self.id_names().items()}
        # 다툼을 가릴 때 쓰는 '아는 것'은 선택 화면에서 고른 것만. 증강 칸이 스스로 알아낸 이름은 넣지 않는다
        prefer = {by_name[n] for n in self._clicked_names if n in by_name}
        groups = self.hud.scan(rgb, gh, (x0, y0), prefer)
        if game_n is not None and game_n != getattr(self, "_game_n", 0):
            return  # 읽는 동안 새 게임이 시작됐다 → 지난 게임 결과는 기록에도 남기지 않고 버린다
        best = {g: sc for g, sc, _, _ in self.hud.last}
        ids, unsure = resolve_groups(groups, self.id_names(), self.offered, [best.get(g, 0.0) for g in groups], self._picked_names)
        if (ids, unsure) != (self.hud_ids, self.hud_unsure) or not getattr(self, "_hud_logged", False):
            names = self.id_names()
            data = {"picked": [names.get(i, i) for i in ids], "unsure": unsure, "size": self.hud.size,
                    "seen": [{"group": [names.get(a, a) for a in g], "score": round(sc, 3), "x": round(x / gw, 3), "y": round(y / gh, 3),
                              **({"alts": [[names.get(b[0], b[0]) for b in a[0]] + [a[1]] for a in self.hud.alts.get(g, [])]}
                                 if self.hud.alts.get(g) else {})}
                             for g, sc, x, y in self.hud.last]}
            if self.hud.last and self.rec:
                # 증강 칸 부분만 잘라서 (찾은 아이콘들 둘레)
                sz = (self.hud.size or 0.04) * gh
                xs = [x for _, _, x, _ in self.hud.last]
                ys = [y for _, _, _, y in self.hud.last]
                bx0, by0 = max(0, int(min(xs) - sz)), max(0, int(min(ys) - sz))
                bx1, by1 = min(gw, int(max(xs) + 3 * sz)), min(gh, int(max(ys) + 3 * sz))
                data["image"] = self.rec.image("hud", cap.grab(gx + bx0, gy + by0, bx1 - bx0, by1 - by0), bx1 - bx0, by1 - by0)
            if ids or unsure or self.hud.last:
                self._rec("hud", data)
                self._hud_logged = True
        if self.hud.no_grid:
            # 증강 칸 자리에 능력치 창이 떠 있어 찾기를 건너뛴 회차 (v0.1.96 P2). 같은 내용은 한 번만 남는다
            self._rec("hudskip", {"line": round(self.hud.line or 0, 1), "need": hudicons.GRID_LINE,
                                  "window": [gw, gh]}, dedupe=True)
        elif getattr(self.hud, "capped", False):
            # 크기 훑기가 시간 상한에 걸려 중간에 그친 회차 (v0.1.96 P3)
            self._rec("hudcap", {"size": self.hud.size, "budget": hudicons.BUDGET_MS, "window": [gw, gh]}, dedupe=True)
        elif not self.hud.last:
            # 아무것도 못 찾았을 때도 '왜'를 남긴다 (v0.1.96 P1). 예전엔 아무 기록이 없어서, 14판에서 증강 칸 확인이
            # 한 번도 안 된 까닭을 기록만으로는 가릴 수 없었다. 같은 내용은 한 번만 남는다
            names = self.id_names()
            self._rec("hudmiss", {"near": [[names.get(a[0][0], a[0][0]) if isinstance(a[0], tuple) else a[0], a[1], a[2]]
                                           for a in (self.hud.near or [])],
                                  "size": self.hud.near_size, "fixed": self.hud.size,
                                  "need": hudicons.MIN_SCORE, "line": round(self.hud.line or 0, 1),
                                  "window": [gw, gh]}, dedupe=True)
        with self._lock:  # 결과 반영 중에 새 게임이 시작되지 않게 (new_game 과 같은 잠금)
            if game_n is not None and game_n != getattr(self, "_game_n", 0):
                return
            sz = (self.hud.size or 0.04) * rect[3]
            # 칸 자리는 아이콘 크기 단위 실수 좌표 (반올림한 정수 칸이면 위치 흔들기·크기 병합으로 경계에서 칸 번호가 바뀌었다, 2026-10-23 점검)
            pos = {g: (y / sz, x / sz) for g, _, x, y in self.hud.last}
            self._apply_hud(groups, best, ids, unsure, pos)

    def _apply_hud(self, groups, best, ids, unsure, pos=None):
        pos = pos or {}
        names = self.id_names()

        def slot_of(p):
            """이미 정한 칸 중 반 칸 안에 있는 것 (가장 가까운 것)"""
            if p is None:
                return None
            near = [(max(abs(k[0] - p[0]), abs(k[1] - p[1])), k) for k in self._slot_ids]
            near = [x for x in near if x[0] < 0.5]
            return min(near)[1] if near else None
        # 이미 정해진 칸은 그 증강으로 (쌍둥이 그림으로 바뀌지 않게). 나머지는 새 칸
        fixed = {g: self._slot_ids[slot_of(pos.get(g))] for g in groups if slot_of(pos.get(g)) is not None}
        fresh = [g for g in groups if g not in fixed]
        rc = self._recover
        if rc and fixed:
            # 넓혀 찾기는 새 칸만 본다. 새 칸 그림 묶음에 클릭 짐작이 들어 있으면 짐작이 맞은 것
            by_name = {n: i for i, n in names.items()}
            hit = [g for g in fresh if by_name.get(rc["click"]) in g]
            if hit:
                self._recover = None
                self._rec("recover", {"from": rc["from"], "result": rc["click"], "slot": True})
                self._picked_names.add(rc["click"])
                rc = None
        if rc:
            rc["tries"] -= 1
            sure, _ = resolve_groups(fresh, names, set(), [best.get(g, 0.0) for g in fresh])  # 아주 확실한 것만 (SURE_SCORE)
            # 실패해도 왜인지 남기게: 아는 것 말고 가장 닮았던 점수·비교한 그림 수
            other = [sc for g, sc in best.items() if not any(a in rc["known"] for a in g)]
            rc["best"] = round(max([rc.get("best", 0.0)] + other), 3)
            rc["groups"] = len(self.hud.tpl.groups)
            new = [i for i in sure if i not in rc["known"] and names.get(i) not in self._picked_names]
            if len(new) == 1:
                self._recover = None
                self._rec("recover", {"from": rc["from"], "result": names.get(new[0])})
                self.offered.add(names.get(new[0]))
                self._picked_names.add(names.get(new[0]))
                if names.get(new[0]) != rc["click"]:
                    self._fix = (names.get(new[0]), rc["from"], rc["click"])
            ids, unsure = resolve_groups(groups, names, self.offered, [best.get(g, 0.0) for g in groups], self._picked_names)
        if pos:
            # 칸 순서(위 줄 왼쪽부터)대로: 정해진 칸은 그 증강, 새 칸에서 하나로 정해지면 그 칸에 기록
            order = sorted(groups, key=lambda g: pos.get(g, (99, 99)))
            out, unsure2 = [], []  # out: (칸 자리, 증강)
            for g in order:
                if g in fixed:
                    out.append((slot_of(pos[g]), fixed[g]))
                    continue
                r, u = resolve_groups([g], names, self.offered, [best.get(g, 0.0)], self._picked_names)
                if r and r[0] not in [i for _, i in out] and r[0] not in self._slot_ids.values():
                    out.append((pos.get(g, (99, 99)), r[0]))
                    if not self._recover and g in pos:
                        self._slot_ids[pos[g]] = r[0]
                unsure2 += u
            # 이번에 안 보인 칸(상점·죽음 화면이 가림, 점수가 문턱을 잠깐 못 넘음)도 한 번 정한 증강은 남긴다.
            # 예전엔 빠져서 고른 증강이 줄었고, 다음 선택 화면에서 맞게 고른 증강을 '확인 안 됨'으로 지웠다 (2026-10-23 점검)
            out += [(k, i) for k, i in self._slot_ids.items() if i not in [x for _, x in out]]
            ids, unsure = [i for _, i in sorted(out, key=lambda x: x[0])], unsure2
        v = self._verify
        if v:
            found = [names.get(i) for i in ids if names.get(i) in v["from"]]
            if len(found) == 1:
                self._verify = None
                self._rec("verify", {"from": v["from"], "click": v["click"], "result": found[0]})
                self._picked_names.add(found[0])
                if found[0] != v["click"]:
                    # 틀린 클릭 이름은 고른 것에서 뺀다 (_settle_unverified 와 같게). 남으면 고른 수가 하나 많게 세졌다
                    self._picked_names.discard(v["click"])
                    self._clicked_names.discard(v["click"])  # 틀린 클릭은 다툼 기준에서도 뺀다
                    self._fix = (found[0], v["from"], v["click"])
        self._settle_unverified(ids)
        changed = ids != self.hud_ids
        self.hud_ids, self.hud_unsure = ids, unsure
        if changed:
            self._changed()

    def _settle_unverified(self, ids):
        """확인 못 한 클릭 짐작: 증강 칸에 짐작한 것이 나타나면 맞은 것, 그 선택지 중 다른 것이 새로 나타나면 그걸로 고친다"""
        if not self._unverified or self._fix:
            return
        names = self.id_names()
        hud = [names.get(i) for i in ids]
        for u in list(self._unverified):
            if u["click"] in hud:
                self._unverified.remove(u)
                continue
            others = self._picked_names - {u["click"]}
            new = [n for n in hud if n in u["from"] and n not in others]
            if len(new) == 1:
                self._unverified.remove(u)
                self._rec("verify", {"from": u["from"], "click": u["click"], "result": new[0], "late": True})
                self._picked_names.discard(u["click"])
                self._clicked_names.discard(u["click"])  # 틀린 클릭은 다툼 기준에서도 뺀다
                self._picked_names.add(new[0])
                self._fix = (new[0], u["from"], u["click"])
                return

    def run(self):
        if not IS_WINDOWS:
            self.status = "윈도우에서만 동작"
            return
        lower_thread(-1)  # 화면 잡기·글자 읽기가 게임 스레드를 밀어내지 않게
        try:
            cap, ocr, mouse = _Capture(), _Ocr(), _Mouse()
            cap.on_slow = self._slow_grab
        except Exception as e:
            self.status = f"글자 인식을 쓸 수 없음: {str(e)[:120]}"
            return
        self.lang = ocr.lang
        self._clickw = _ClickWatch(lambda: self.tracker.showing)
        self._clickw.start()
        matcher, names = None, None
        while True:
            self.beat = time.time()
            rect = None
            try:
                rect, front = self.game_rect()
                if self.spectating():
                    self.status = "관전·리플레이: 쉬는 중"
                    self.tracker.feed(None)
                    self.shop = None
                    time.sleep(INTERVAL)
                    continue
                if not (self.enabled and rect and front):
                    self.status = "게임 창 기다리는 중" if self.enabled else "꺼짐"
                    if rect is None:
                        self.tracker.feed(None)
                        self.shop = None
                    time.sleep(INTERVAL)
                    continue
                cur = self.names_fn()
                if cur is not names:
                    names, matcher = cur, Matcher(cur)
                self._drain_clicks(rect)  # 읽기 전에: 화면이 닫힌 걸 보기 전에 그 전 클릭부터 넣는다
                t0 = time.time()
                self.scan(cap, ocr, matcher, rect)
                self.last_ms = int((time.time() - t0) * 1000)
                self._watch_load(self.last_ms)
            except Exception as e:
                self.status = f"읽기 오류: {str(e)[:120]}"
                self._rec("error", {"error": str(e)[:200]}, dedupe=True)
            try:  # 여기서 예외가 나면 '증강 인식' 스레드가 조용히 죽었다 (점수판 준비·클릭 기록이 안에서 불린다, 2026-10-23 점검)
                self.wait_clicks(mouse, rect)
            except Exception as e:
                self._rec("error", {"error": "클릭 기다리기: " + str(e)[:200]}, dedupe=True)
                time.sleep(INTERVAL)

    def _time(self, kind, t0):
        self._perf.setdefault(kind, []).append((time.time() - t0) * 1000)

    def perf_summary(self):
        """한 판 동안의 처리 시간 요약 {종류: {n, avg, p95, max}} (ms). 부르면 비운다"""
        out = {}
        for k, v in self._perf.items():
            if v:
                v = sorted(v)
                out[k] = {"n": len(v), "avg": round(sum(v) / len(v)), "p95": round(v[min(len(v) - 1, int(len(v) * 0.95))]),
                          "max": round(v[-1])}
        self._perf = {}
        if self._counts:
            out["횟수"] = dict(self._counts)
            self._counts = {}
        return out

    def _changed(self):
        if self.on_change:
            try:
                self.on_change()
            except Exception:
                pass

    def _slow_grab(self, ms, w, h):
        self._rec("slow", {"what": "화면 잡기", "ms": ms, "size": [w, h]})

    def _rec(self, kind, data, dedupe=False):
        if self.rec:
            self.rec.event(kind, data, dedupe=dedupe)

    def new_game(self):
        """새 게임: 증강 칸에서 읽은 것을 비운다 (게임 창을 내렸다 올린 것만으로는 비우지 않는다)"""
        with self._lock:
            self._new_game()

    def _new_game(self):
        self._hud_logged = False
        self._area_saved = False
        self._icons_saved = False
        # 게임 시작 직후엔 첫 선택 화면을 기다린다 (그 전에 읽으면 증강 215개 전부와 비교해야 해서 무겁다)
        self._hud_at = time.time() + HUD_EVERY_MISSING
        self._game_n = getattr(self, "_game_n", 0) + 1
        self._level = None
        self._pending_until = 0.0
        self._verify = None
        self._fix = None
        self._recover = None
        self._hud_runs = 0
        self._picked_names = set()
        self._clicked_names = set()
        self._unverified = []
        self._shop_probes = 0
        self._shop_probe = 0.0
        self._slot_ids = {}
        self.tracker.new_game()
        self._shop_imgs, self._shop_img_at = 0, 0.0
        self._inv = None
        if self.hud:
            self.hud.reset()
        self.hud_ids = []
        self.hud_unsure = []
        self.offered = set()
        if self.board:
            self.board.reset()
        self.enemy_augs, self.board_unsure = {}, {}
        self._board_at = 0.0
        self.board_reads = 0

    def id_names(self):
        """{증강 id: 이름} (아이콘 파일 이름이 id)"""
        return getattr(self, "_id_names", {}) or {}

    def wait_clicks(self, mouse, rect):
        """다음 읽기까지 쉬는 동안, 선택 화면이 떠 있으면 클릭한 카드를 기록한다"""
        # 확실한 클릭이 들어왔으면 짧게 쉰다: 닫힘 판정(CLOSE_AFTER 2회 연속 못 읽기)은 그대로 두고
        # 그 2회가 걸리는 시간만 줄인다 (2.0초+ → 0.7초+). 추천 정확도에 쓰는 기준은 아무것도 안 바꾼다
        end = time.time() + (CLICK_FAST if self.tracker.state.get("clicked") else INTERVAL)
        if not (rect and self.tracker.showing):
            # 선택 화면이 아니면 2초마다 (글자 인식이 CPU 를 가장 많이 쓴다). 직전 10초 안에 떴었으면 1초 (새로고침·다음 화면)
            # 게임 시작 직후(90초 안)에 그 판 선택 화면을 아직 못 봤으면 첫 증강을 기다리는 중 → 1초마다
            # (예전엔 2초마다라 첫 증강 카드 평가가 늦게 뜬다는 지적, 2026-10-24)
            t = self._live().get("gameTime")
            first = not self.offered and t is not None and t < 90
            recent = time.time() - getattr(self.tracker, "_full_at", 0) < 10 or self.picking_time() or first
            self.wait_shop_keys(mouse, time.time() + (INTERVAL if recent else IDLE_INTERVAL), bool(rect))
            return
        while time.time() < end:
            if getattr(self, "_clickw", None) is None:  # 클릭 지켜보기 스레드가 없으면 (시험) 여기서 직접
                hit = mouse.clicked()
                if hit:
                    self._click_at(rect, hit)
            self._drain_clicks(rect)
            time.sleep(CLICK_POLL)

    def _drain_clicks(self, rect):
        """클릭 지켜보기 스레드가 모은 클릭을 누른 차례대로 넣는다"""
        cw = getattr(self, "_clickw", None)
        while cw is not None and cw.clicks and rect:
            self._click_at(rect, cw.clicks.popleft())

    def _click_at(self, rect, hit):
        gx, gy, gw, gh = rect
        rx, ry = (hit[0] - gx) / gw, (hit[1] - gy) / gh
        pos = self.tracker.state.get("pos")
        tap_xy = ((hit[2] - gx) / gw, (hit[3] - gy) / gh) if len(hit) > 2 else None
        slot, rr, guess, weak = click_target(pos, (rx, ry), tap_xy, self.tracker.state.get("rerolled"))
        # 새로고침 전 카드 상태 (v0.1.96 P1 로그: 새로고침이 실제로 됐는지 / 잔상인지를 뒤에 가리려면 전·후가 다 있어야 한다)
        before_cards = list(self.tracker.state.get("offers") or [])
        self.tracker.click(slot)
        self.tracker.click(guess, sure=False, weak=weak)
        if rr is not None:
            self.tracker.reroll(rr)
            self._reread_n = self._frag_n = 0  # 새로고침한 칸 이름을 다시 읽을 수 있게 (조각 글자 횟수도 새로)
            self._changed()
        # 이미 뗀 클릭은 직전 확인 때 위치도 남긴다: 지금 위치가 카드 위여도 누른 카드가 아닐 수 있다
        # (2026-11-01 라이즈 판: 보석 건틀릿을 골랐는데 클릭이 가운데 카드 위쪽 끝으로 잡혔다. 그 판은 원인을 가를 기록이 없었다)
        tap = {"tap": [round((hit[2] - gx) / gw, 3), round((hit[3] - gy) / gh, 3)]} if len(hit) > 2 else {}
        # 선택 확정 근거: 이 클릭이 '고른 카드'로 쓰였는지 (처음 온 클릭만 쓰인다), 그리고 그때 카드가 어땠는지
        took = ("확실" if slot is not None and self.tracker._click == slot
                else "짐작" if guess is not None and not weak and self.tracker._guess == guess
                else "약한 짐작" if guess is not None and weak and self.tracker._weak == guess else None)
        self._rec("click", {"x": round(rx, 3), "y": round(ry, 3), "slot": slot, **({"reroll": rr} if rr is not None else {}),
                            **({"guess": guess} if guess is not None else {}), **({"weak": True} if weak else {}), **tap,
                            **({"took": took} if took else {}),
                            **({"was": before_cards[rr] if rr is not None and rr < len(before_cards) else None,
                                "cards": before_cards} if rr is not None else {})})

    def wait_shop_keys(self, mouse, end, active=True):
        """end 까지 쉬되, 상점 여닫기(P·ESC·왼쪽 클릭)를 보면 SHOP_KEY_DELAY 뒤 바로 돌아가 상점 창을 읽게 한다"""
        while time.time() < end:
            if active and mouse is not None and self._board_ready() and mouse.pressed(BOARD_KEY):
                time.sleep(BOARD_DELAY)
                if getattr(mouse, "held", lambda vk: True)(BOARD_KEY):  # 잠깐 누른 건 점수판이 안 그려졌을 수 있다
                    self._board_now = True
                    return
            if active and mouse is not None:
                key = any(mouse.pressed(vk) for vk in SHOP_KEYS)
                # 클릭은 상점이 열려 있을 때만 (✕·바깥 클릭으로 닫기). 닫혀 있을 때 클릭마다 읽었더니 한 판 215번 (사미라 판, 싸울 때 클릭).
                # 닫혀 있어도 아래 골드(상점) 버튼을 누른 건 상점을 연 것 → 바로 읽는다 (처음 연 상점에 상자가 안 떴다, 2026-10-20 피드백 #10)
                hit = mouse.clicked()
                at_gold = hit is not None and not self.shop and shop_button_at(getattr(self, "_last_rect", None), hit)
                click = (hit is not None and (bool(self.shop) or at_gold)
                         and time.time() - getattr(self, "_shop_click_at", 0.0) >= SHOP_CLICK_GAP)
                if key or click:
                    if click:
                        self._shop_click_at = time.time()
                    self._shop_now = True
                    self._count("상점 키" if key else "상점 클릭")
                    time.sleep(SHOP_KEY_DELAY)
                    return
            time.sleep(CLICK_POLL)

    def read_band(self, cap, ocr, rect, band, xr=(0.0, 1.0)):
        """게임 창의 가로 띠를 (크면 줄여서) 읽는다 → (게임 창 좌표 단어들, 이미지 바이트, 이미지 너비, 높이). xr = 가로 범위"""
        gx, gy, gw, gh = rect
        y0, y1 = int(gh * band[0]), int(gh * band[1])
        x0, x1 = int(gw * xr[0]), int(gw * xr[1])
        k = min(1.0, OCR_HEIGHT / gh)
        tw, th = max(1, int((x1 - x0) * k)), max(1, int((y1 - y0) * k))
        t0 = time.time()
        img = cap.grab(gx + x0, gy + y0, x1 - x0, y1 - y0, tw, th)
        self._time("화면 잡기", t0)  # 게임이 끊기면 화면 잡기(화면 합성에서 읽어 오기)가 느려졌는지 기록으로 본다
        words = [(t, x / k + x0, y / k + y0, w / k, h / k) for t, x, y, w, h in ocr.words(img, tw, th)]
        return words, img, tw, th

    def reread_cards(self, cap, ocr, rect, offers, matcher, scores, words=()):
        """카드 이름을 다 못 읽었거나 비슷하게만 맞았으면 그 카드 이름 자리만 2배로 키워 한 번 더 읽는다.
        - 2개 읽음 → 나머지 1칸 (2026-10-19 퀸 판: '주문 분산'이 또렷한데 이름 줄 글자가 통째로 빠짐)
        - 1개 읽음 → 나머지 2칸 · 0개인데 선택 화면처럼 보임(이름 조각이 보임) → 3칸 (외부 의견: 2개 읽었을 때만이면 부족)
        - 비슷하게만 맞은 칸(점수 1.0 미만) → 같은 선택지마다 한 번 확인, 더 확실하면 바꾼다
        카드 위치: 3장 다 읽은 적이 있으면 그 자리, 없으면 기록에서 본 기본 자리. 선택 화면이 떠 있는 동안 REREAD_TRIES 번까지"""
        if self.protect or self._reread_n >= REREAD_TRIES:
            return offers
        gx, gy, gw, gh = rect
        if len(offers) < 2 and not self.selection_likely():
            # 이름을 0~1개만 읽었으면: 선택 화면이 떠 있었거나 곧 뜰 때만 (평소 게임 중에도 '소나'·'공포' 같은 조각 글자,
            # 증강 이름과 우연히 같은 글자가 보인다 → 매번 칸을 다시 읽으면 무겁다)
            return offers
        if not offers:
            segs = [t for t, cx, y in segments(list(words), gap=gw * 0.04)
                    if NAME_BAND[0] * gh <= y <= NAME_BAND[1] * gh and cx >= gw * OWN_BOX_RIGHT]
            looks = (not self.shop or self.picking_time()) and not any(SHOP_TEXT.search(t) for t in segs) and any(matcher.partial(t) for t in segs)
            if not looks:
                return offers
        pos = card_pos(offers, gw, gh) if len(offers) >= 2 else (self._card_hint.get((gw, gh)) or default_card_pos(gw, gh))
        items = _slot_items(offers, gw) if len(offers) >= 2 else [None, None, None]
        if len(offers) == 1:  # 읽은 1개는 가장 가까운 칸에
            near = min(range(3), key=lambda i: abs(pos["xs"][i] * gw - offers[0][1]))
            items[near] = offers[0]
        key = tuple(o[0] for o in offers)
        check = [i for i, it in enumerate(items) if it is None
                 or (scores.get(it[0], 1.0) < 1.0 and key not in self._verified)]
        if not check:
            return offers
        # 선택 화면이 뜨기 전 조각 글자(0~1개)로 다시 읽은 것은 횟수를 쓰지 않는다: 증강 레벨을 찍고 고르기 전까지(최대 240초)
        # 횟수가 안 돌아와서, 정작 선택 화면이 떴을 때 다시 읽기를 건너뛰었다 (2026-10-20 피드백 #7: 5번 중 4번 한 장 빠짐)
        if len(offers) >= 2:
            self._reread_n += 1
        else:
            self._frag_n = getattr(self, "_frag_n", 0) + 1
            if self._frag_n > REREAD_TRIES:
                return offers
        self._verified.add(key)
        have = {o[0] for o in offers}
        tried = []  # 칸마다 '무엇을 읽었고 무엇에 얼마나 맞았나' (v0.1.96 P1 로그: 빈칸이 남은 까닭을 가리려면 이게 있어야 한다)
        for i in check:
            cx, cy = pos["xs"][i] * gw, pos["nameY"] * gh
            w, h = int(min(gw * 0.16, gh * 0.285)), int(gh * 0.05)  # 카드 폭은 높이 기준 (아주 넓은 화면에서 옆 카드 이름까지 들어갔다)
            x0, y0 = max(0, int(cx - w / 2)), max(0, int(cy - h / 2))
            t0 = time.time()
            img = cap.grab(gx + x0, gy + y0, w, h, w * 2, h * 2)
            got = ocr.words(img, w * 2, h * 2)
            self._time("이름 다시 읽기", t0)
            self._count("이름 다시 읽기")
            # 이름 밑 꼬리표('피해량'·'보조')가 같이 읽히면 안 맞는다 → 위쪽 줄 단어부터, 앞에서부터 늘려 가며 가장 잘 맞는 것
            toks = [t for t, *_ in sorted(got, key=lambda w_: (round(w_[2] / max(1, h // 2)), w_[1]))]
            name, best = None, 0.0
            for k in range(len(toks), 0, -1):
                n, sc = matcher.match(" ".join(toks[:k]))
                if n and sc > best:
                    name, best = n, sc
            tried.append({"slot": i, "read": toks[:4], "name": name, "score": round(best, 3)})
            if not name:
                continue
            old = items[i]
            if old is None and name not in have:
                self._count("이름 다시 읽어 찾음")
                items[i] = (name, x0 + w / 2, cy)
                have.add(name)
            elif old is not None and name != old[0] and best > scores.get(old[0], 1.0) and name not in have:
                self._count("이름 다시 읽어 고침")
                self._rec("near", {"reread": [old[0], name], "score": [round(scores.get(old[0], 0), 2), round(best, 2)]})
                have.discard(old[0])
                items[i] = (name, old[1], old[2])
                have.add(name)
        if tried:
            # 같은 내용은 한 번만 (선택 화면이 떠 있는 동안 같은 칸을 여러 번 읽어도 기록은 한 줄)
            self._rec("reread", {"tries": tried, "had": [it and it[0] for it in items]}, dedupe=True)
        return [it for it in items if it is not None]

    def set_fill(self, offers3):
        """한 칸만 못 읽었고 나머지 두 장이 같은 스킬 강화 묶음(펜타킬 헤비·파워·스래시·둠 = 같은 id 에 _Q/_W/_E/_R)이면,
        묶음에서 보인 두 장과 이번 판 이미 고른 것을 빼고 하나만 남을 때 그 이름으로 채운다.
        (2026-11-08 쉬바나·사미라 판: 마지막 펜타킬 선택 '파워 / 스래시 / ?' — 한 글자 이름 '둠'은 윈도우 글자 인식이
        잘라 내도·키워도 못 읽어서 고른 증강을 못 정했다)"""
        if not offers3 or sum(1 for n in offers3 if n is None) != 1:
            return offers3
        blank = offers3.index(None)
        if blank in getattr(self.tracker, "_reroll_wait", ()):
            return offers3
        groups = {}
        for aid, name in (getattr(self, "_id_names", None) or {}).items():
            m = SET_ID.match(aid or "")
            if m:
                groups.setdefault(m.group(1), set()).add(name)
        shown = {n for n in offers3 if n}
        for members in groups.values():
            if len(members) >= 3 and shown <= members:
                left = members - shown - set(getattr(self, "_picked_names", ()) or ())
                if len(left) == 1:
                    return [left.pop() if n is None else n for n in offers3]
        return offers3

    def apply_fix(self):
        """증강 칸이 고른 증강을 알려 주면 클릭으로 짐작한 것을 고친다 (못 정했으면 채운다)"""
        fix, self._fix = self._fix, None
        if not fix:
            return
        name, frm, click = fix
        st = self.tracker.state
        self.tracker.state = {**st, "picked": name, "pickedFrom": frm, "pickedSlot": None, "replaces": click, "by": "hud",
                              "pickSeq": st["pickSeq"] + 1}
        self._rec("picked", {"picked": name, "from": frm, "by": "hud", "replaces": click})
        self._changed()

    def scan(self, cap, ocr, matcher, rect):
        gx, gy, gw, gh = rect
        if self._board_now:
            self._board_grab(cap, rect)
        self.apply_fix()
        # 상점이 열려 있으면 증강 선택 화면은 아니다 → 이름 줄은 3번에 한 번만 (상점 아이템 이름을 증강 일부로 읽고 CPU 도 아끼게)
        self._name_n = getattr(self, "_name_n", 0) + 1
        picking = self.picking_time()
        if self.shop and not self.tracker.showing and not picking and self._name_n % 3:
            self.scan_shop_only(cap, ocr, rect)
            return
        if getattr(self, "_shop_now", False) and not self.tracker.showing:
            self.scan_shop_only(cap, ocr, rect)  # 상점 키를 봤다: 상점부터 (빨리 띄우게)
            if not picking:
                return  # 고를 수 있는 때면 이름 줄도 이어서 읽는다
        if not self.urgent() and self._name_n % CALM_EVERY:
            self._hud_tick(rect)
            self.scan_shop_only(cap, ocr, rect)
            return
        n0, n1 = int(gh * NAME_BAND[0]), int(gh * NAME_BAND[1])
        t0 = time.time()
        words, img, iw, ih = self.read_band(cap, ocr, rect, NAME_BAND)  # 이름 줄만 (빠르고 설명 글자와 덜 섞인다)
        self._time("이름 줄", t0)
        scores = {}
        offers = find_offers(words, gw, gh, matcher, scores, min_count=1)
        if len(offers) == 3:
            self._card_hint[(gw, gh)] = card_pos(offers, gw, gh)  # 다음에 못 읽은 칸을 다시 읽을 자리
        if not offers and not self.selection_likely():
            self._reread_n = 0  # 선택 화면도 아니고 곧 뜰 때도 아니면 횟수를 새로
            self._frag_n = 0
        offers = self.reread_cards(cap, ocr, rect, offers, matcher, scores, words)
        if len(offers) == 1 and self.tracker.showing:
            # 선택 화면이 떠 있는데 이름이 하나만 읽힘: 그 자리가 빈 칸(새로고침·못 읽음)이면 채운다
            pos = self.tracker.state.get("pos") or self._card_hint.get((gw, gh))
            xs = (pos or {}).get("xs") or []
            near_ = [i for i, cx in enumerate(xs) if cx is not None and abs(offers[0][1] / gw - cx) <= CARD_HALF_W]
            if near_ and self.tracker.update_slot(near_[0], offers[0][0]):
                self._changed()
        if len(offers) < 2:
            offers = []  # 다시 읽고도 1개뿐이면 선택 화면으로 보지 않는다 (예전처럼 2개 이상)
        self.offered.update(n for n, _, _ in offers)
        partial = False
        segs = [t for t, cx, y in segments(words, gap=gw * 0.04)
                if NAME_BAND[0] * gh <= y <= NAME_BAND[1] * gh and cx >= gw * OWN_BOX_RIGHT]
        if not offers:
            # 이름이 하나라도 (일부라도) 맞으면 선택 화면이 아직 떠 있는 것 → 읽은 글자를 기록에 남긴다
            # 상점 글자(징수의 총·무한의 대검 같은 아이템 이름이 업그레이드 증강 이름과 겹친다)는 빼고 본다
            # (2026-10-17 트리스타나 판: '제작할 아이템 선택 | 무한의 대검 | 징수의 | 2650' 이 못 맞춘 증강 글자로 남았다)
            shopish = self.shop or any(SHOP_TEXT.search(t) for t in segs)
            partial = not shopish and any(matcher.match(t)[0] or matcher.partial(t) for t in segs)
            if partial:
                self.near = " | ".join(segs)[:160]
                self._rec("near", {"read": segs}, dedupe=True)
        before = dict(self.tracker.state)
        self.tracker.feed(self.set_fill(slots(offers, gw)) if offers else None, card_pos(offers, gw, gh) if offers else None, partial)
        after = self.tracker.state
        if (after.get("seq"), after.get("pickSeq"), bool(after.get("offers"))) != (before.get("seq"), before.get("pickSeq"), bool(before.get("offers"))):
            self._changed()
        if after.get("seq") != before.get("seq"):
            self._reread_n = 0  # 새 선택지마다 빈 칸 다시 읽기 횟수를 새로 (한 장이 빠진 채 남지 않게, 피드백 #7)
        if after.get("rerolled") != before.get("rerolled") and after.get("seq") == before.get("seq"):
            self._changed()
        if after.get("seq") != before.get("seq"):  # 새 선택지 (새로고침 포함): 읽은 글자 원문과 카드 이름 줄 그림
            self._rec("offers", {"read": segs, "offers": after.get("offers"), "pos": after.get("pos"),
                                 "image": self.rec.image("card", img, iw, ih) if self.rec else None})
            self._save_card_icons(cap, rect, after.get("pos"))
        self._after_pick(before, after)
        self.status = ("증강 선택 화면 읽는 중" if offers else "증강 선택 화면 아님") + f" ({ocr.lang} · {ocr._make})"
        if offers:
            return
        if partial:
            # 이름 조각만 보일 때(선택 화면 유지, 최대 PARTIAL_HOLD 초)도 상점은 읽는다: 상점이 열려 있으면 선택 화면이 아니다
            # (예전엔 상점을 아예 안 읽어 상점 위에 카드 평가가 남았다, 2026-10-20 피드백 #16)
            self.scan_shop_only(cap, ocr, rect)
            return
        self._hud_tick(rect)
        self.scan_shop_only(cap, ocr, rect)

    def _after_pick(self, before, after):
        """고른 것이 정해졌을 때: 기록하고, 증강 칸 그림으로 맞는지 확인을 건다"""
        if after.get("pickSeq") == before.get("pickSeq"):
            return
        self._rec("picked", {"picked": after.get("picked"), "from": after.get("pickedFrom"), "by": "click",
                             **({"slot": after["pickedSlot"]} if after.get("picked") is None and after.get("pickedSlot") is not None else {})})
        if not self.hud_blind():
            self._hud_at = time.time() + 2  # 고른 직후엔 증강 칸을 바로 확인
            self._hud_soon = True  # 지금 읽는 중이면 끝나고 바로 한 번 더
        if after.get("picked") and after["picked"] in getattr(self, "no_icon", ()):
            # 공용 아이콘 증강(믿음직한 무기 등)은 증강 칸에 다른 그림이 떠서 찾을 수 없다 → 확인·넓혀 찾기를 돌리지 않는다
            # (2026-10-17 사미라 판: 25초 확인 + 넓혀 찾기가 헛돌았다)
            self._rec("verify", {"from": [n for n in after["pickedFrom"] if n], "click": after["picked"], "result": "공용 아이콘이라 확인 안 함"})
        elif self.icon_dir and after.get("pickedFrom") and self.hud_blind():
            # 이번 판 증강 칸이 안 보이는 화면: 확인·넓혀 찾기를 돌리지 않는다 (고른 증강은 판 끝 경기 결과로 맞춘다).
            # 2026-10-19 아크샨 판(2520x1575): 증강 칸 19번 평균 3.0초 · 넓혀 찾기 3번 평균 8.1초를 돌리고 하나도 못 찾음
            self._rec("verify", {"from": [n for n in after["pickedFrom"] if n], "click": after.get("picked"), "result": "증강 칸이 안 보여 확인 안 함"})
            self._count("확인 건너뜀")
        elif self.icon_dir and after.get("pickedFrom"):
            # 클릭으로 잡았으면 몇 번만 맞는지 보고, 못 잡았으면 VERIFY_FOR 초까지 (확인이 CPU 를 쓴다: 25초 내내면 평균 5→9%)
            self._verify = {"from": [n for n in after["pickedFrom"] if n], "click": after.get("picked"),
                            "until": time.time() + VERIFY_FOR, "tries": VERIFY_TRIES if after.get("picked") else 99,
                            # 이름을 다 못 읽었거나 클릭을 못 잡았으면, 못 찾을 때 증강 전체로 넓혀 찾는다
                            "unsure": not after.get("picked") or None in after["pickedFrom"]}
        if after.get("picked"):
            self._picked_names.add(after["picked"])
            self._clicked_names.add(after["picked"])

    def _hud_tick(self, rect):
        """증강 칸 아이콘 (고른 증강): 고른 직후와 HUD_EVERY 초마다만 (무거워서).
        따로 낮은 우선순위로 돈다: 같이 돌면 그동안 선택 화면 읽기·클릭 기록이 멈췄다 (2026-10-15 가상 PC 10초)"""
        now = time.time()
        if self._verify and (now > self._verify["until"] or self._verify.get("tries", 1) <= 0):
            self._rec("verify", {"from": self._verify["from"], "click": self._verify["click"], "result": "증강 칸에서 못 찾음"})
            if self._verify["click"]:
                self._unverified.append({"from": self._verify["from"], "click": self._verify["click"]})
            if self._verify.get("unsure"):
                # 선택지를 잘못(덜) 읽어 고른 증강이 비교 대상에 없었을 수 있다 → 증강 전체와 몇 번 (아주 확실한 그림만)
                self._recover = {"from": self._verify["from"], "click": self._verify["click"], "tries": RECOVER_TRIES,
                                 "known": set(self.hud_ids)}
                self._hud_at = 0
            self._verify = None
        if self._recover and self._recover["tries"] <= 0:
            self._rec("recover", {"from": self._recover["from"], "result": "못 찾음", "best": self._recover.get("best"),
                                  "groups": self._recover.get("groups"), "need": SURE_SCORE})
            self._recover = None
        # 증강 선택 화면이 떠 있는 동안엔 시작하지 않는다: 증강 칸이 가려져 읽어도 소용없고, 한 번에 1~5초를 써서
        # 같은 0.5코어를 나눠 쓰는 카드 평가 그리기가 밀렸다 (2026-10-24 벨코즈 판: 선택지 읽고 1.7초 뒤에 카드)
        if self.tracker.showing:
            return
        if self.icon_dir and not getattr(self, "hud_error", None) and now >= getattr(self, "_hud_at", 0) \
                and not getattr(self, "_hud_busy", False):
            self._hud_busy = True
            threading.Thread(target=self._hud_job, args=(rect, getattr(self, "_game_n", 0)), daemon=True, name="증강 칸 읽기").start()

    def _hud_job(self, rect, game_n):
        try:
            lower_thread()
            if getattr(self, "_hud_cap", None) is None:
                self._hud_cap = _Capture()  # 화면 캡처 도구는 스레드마다 따로
                self._hud_cap.on_slow = self._slow_grab
            import hudicons
            offered = set(self.offered)
            # 넓혀 찾기 중이면 증강 전체와, 아니면 그 판 선택 화면에 뜬 증강하고만
            names = {i: n for i, n in self.id_names().items() if not offered or n in offered or self._recover}
            key = tuple(sorted(names))
            if getattr(self, "_tpl_key", None) != key:  # 새 선택지를 봤으면 비교 대상을 다시 만든다 (몇 개 안 돼 금방)
                tpl = hudicons.Templates(self.icon_dir, names)
                if self.hud is None:
                    self.hud = hudicons.HudReader(tpl)
                else:
                    self.hud.tpl, self.hud._seen = tpl, {}
                self._tpl_key = key
                if self.on_heavy:
                    self.on_heavy()  # 아이콘을 읽느라 한 번 크게 쓴 메모리를 돌려준다 (게임 중 주기적 반납은 안 한다)
            v = self._verify
            kind = "넓혀 찾기" if self._recover else "증강 칸"
            t0 = time.time()
            gh = rect[3]
            if self.hud.size is None and self.size_hint and not getattr(self.hud, "hint_bad", False):
                self.hud.hint = self.size_hint(gh)
            self.scan_hud(self._hud_cap, rect, game_n)
            # 확인된 증강이 있을 때만 크기를 기억한다 (엇나간 크기가 다음 판 hint 로 이어지지 않게)
            if self.hud.size and getattr(self.hud, "picked", True) and self.size_save and self.hud.size != self.hud.hint:
                self.size_save(gh, self.hud.size)
                self.hud.hint = self.hud.size
            if v is not None and "tries" in v:
                v["tries"] -= 1
            self._hud_runs = getattr(self, "_hud_runs", 0) + 1
            self._time(kind, t0)
        except ImportError as e:  # numpy·Pillow 가 없으면 이 기능만 끈다
            self.hud_error = str(e)[:120]
        except Exception as e:
            self._rec("error", {"error": "증강 칸: " + str(e)[:200]}, dedupe=True)
        finally:
            with self._lock:
                if game_n != getattr(self, "_game_n", 0):
                    # 읽는 동안 새 게임이 시작됐다: 지난 게임에서 본 아이콘을 지우고, 새 게임의 다음 읽기 시각은 건드리지 않는다
                    if self.hud:
                        self.hud.reset()
                else:
                    soon, self._hud_soon = getattr(self, "_hud_soon", False), False
                    # 확인 중이면 2초 뒤 한 번 더 (연속 2번 보여야 인정)
                    self._hud_at = time.time() + self._hud_wait(soon)
                self._hud_busy = False

    def _board_ready(self):
        """Tab 점수판을 읽을 때인가: 게임 중이고 적을 알고, 직전 읽기에서 BOARD_GAP 이 지났고, 적 증강을 아직 다 못 찾았을 때"""
        if not self.board_on or not self.icon_dir or self._board_busy or getattr(self, "board_error", None) or self.protect:
            return False
        if self.tracker.showing:
            # 증강 선택 화면 중엔 읽지 않는다: 한 번에 3~13초를 써서 같은 0.5코어의 카드 평가·그리기가 밀렸다
            # (2026-10-24 빅토르 판: 게임 시작 직후 Tab → 첫 상자 그리기 3.6초, 카드 4.7초 뒤)
            return False
        if time.time() - self._board_at < BOARD_GAP:
            return False
        live = (self.live_fn() or {}) if self.live_fn else {}
        enemies = live.get("enemies") or []
        if not live.get("inGame") or not enemies:
            return False
        return any(len(self.enemy_augs.get(c, [])) < BOARD_MAX for c in enemies)

    def _board_grab(self, cap, rect):
        """Tab 을 누르고 있는 동안 점수판 부분을 잡아 두고, 아이콘 비교는 따로 낮은 우선순위로"""
        self._board_now = False
        try:
            import numpy as np
            import hudicons
        except ImportError as e:
            self.board_error = str(e)[:120]
            return
        live = (self.live_fn() or {}) if self.live_fn else {}
        gx, gy, gw, gh = rect
        bands = []
        for side, (x0, y0, x1, y1) in hudicons.board_bands(gw, gh):
            raw = cap.grab(gx + x0, gy + y0, x1 - x0, y1 - y0)
            rgb = np.frombuffer(raw, dtype=np.uint8).reshape(y1 - y0, x1 - x0, 4)[..., [2, 1, 0]].copy()
            bands.append((side, rgb, (x0, y0)))
        self._board_busy, self._board_at = True, time.time()
        # 점수판은 내 팀과 상관없이 블루팀(ORDER)이 왼쪽: 레드팀이면 적이 왼쪽 패널 (2026-10-25 아크샨 판: 왼쪽 적 증강을 아군으로 버렸다)
        args = (bands, rect, list(live.get("enemies") or []), list(live.get("allies") or []), getattr(self, "_game_n", 0),
                live.get("team") != "CHAOS")
        threading.Thread(target=self._board_job, args=args, daemon=True, name="점수판 읽기").start()

    def _board_job(self, bands, rect, enemies, allies, game_n, mine_left=True):
        try:
            lower_thread()
            import hudicons
            names = self.id_names()
            key = tuple(sorted(names))
            if self.board is None or getattr(self, "_board_key", None) != key:
                self.board = hudicons.BoardReader(hudicons.Templates(self.icon_dir, names))
                self._board_key = key
            t0 = time.time()
            picked = self.board.scan(bands, rect[3], enemies, allies, mine_left)
            self._time("점수판", t0)
            self._count("점수판")
            self.board_reads += 1
            # 그림이 같은 증강(돌진=앙파상)은 적이 무엇을 골랐는지 모르니 하나로 정하지 않는다
            ids = {c: [g[0] for g in gs if len(g) == 1] for c, gs in picked.items()}
            unsure = {c: [[names.get(a, a) for a in g] for g in gs if len(g) > 1] for c, gs in picked.items()}
            with self._lock:
                if game_n != getattr(self, "_game_n", 0):
                    # 읽는 동안 새 게임: 반영을 건너뛸 뿐 아니라 방금 채운 지난 판 결과도 비운다
                    # (new_game 의 reset 뒤에 이 scan 이 picked·_seen 을 다시 채워, 다음 판 같은 챔피언에 지난 판 증강이 붙었다, 2026-10-23 점검)
                    self.board.reset()
                    return
                changed = ids != self.enemy_augs
                self.enemy_augs, self.board_unsure = ids, unsure
            gw, gh = rect[2], rect[3]
            last = self.board.last
            # 본 아이콘: [팀, 줄, 그림 묶음(이름 3개까지), 점수, 가로, 세로] (게임 창 비율). 아군 것도 남겨 배치 확인에 쓴다
            self._rec("board", {"enemies": {c: [names.get(i, i) for i in v] for c, v in ids.items()}, "unsure": unsure,
                                "size": last.get("size"), "window": [gw, gh],
                                "seen": [[side, row, [names.get(a, a) for a in list(g)[:3]], round(sc, 3), round(x / gw, 3), round(y / gh, 3)]
                                         for side, row, g, sc, x, y in last["augs"]]},
                      dedupe=True)
            if changed:
                self._changed()
        except ImportError as e:
            self.board_error = str(e)[:120]
        except Exception as e:
            self._rec("error", {"error": "점수판: " + str(e)[:200]}, dedupe=True)
        finally:
            self._board_busy = False

    def _watch_load(self, ms):
        """자동 보호: 최근 SLOW_N 바퀴 평균이 SLOW_MS 를 넘으면 protect 를 켠다 (진단용 그림·상점 위쪽 띠를 건너뛴다).
        증강 선택 화면 읽기·고른 증강 확인·게임 정보는 그대로 둔다 (정확도는 줄이지 않는다). 평균이 절반 아래로 내려가면 끈다"""
        w = self._load
        w.append(ms)
        if len(w) > SLOW_N:
            del w[0]
        if len(w) < SLOW_N:
            return
        avg = sum(w) / len(w)
        on = avg > SLOW_MS if not self.protect else avg > SLOW_MS / 2
        if on != self.protect:
            self.protect = on
            self._count("보호 켬" if on else "보호 끔")
            self._rec("protect", {"on": on, "avgMs": round(avg)})

    def _count(self, kind, n=1):
        self._counts[kind] = self._counts.get(kind, 0) + n

    def hud_blind(self):
        """이번 판 증강 칸 아이콘을 HUD_GIVE_UP 번 넘게 찾고도 하나도 못 찾았다 (그 화면에선 증강 칸 읽기가 헛돈다)"""
        return not self.hud_ids and not (self.hud and self.hud.last) and getattr(self, "_hud_runs", 0) >= HUD_GIVE_UP

    def _hud_wait(self, soon=False):
        """다음 증강 칸 읽기까지 몇 초. 증강 칸 읽기가 이 프로그램에서 가장 무거운 일이라(평균 0.6초, 길면 4초)
        이미 찾을 걸 다 찾았으면 드물게만 (2026-10-16 베인 판: 한 판 67번 중 대부분이 이미 아는 증강 다시 확인)"""
        if soon or self._verify or self._recover:
            return 2  # 확인 중: 연속 2번 보여야 인정
        if len(self.hud_ids) >= MAX_AUGMENTS:
            return float("inf")  # 다 골랐다. 새로 고르면(클릭) 그때 다시 읽는다
        if not self.hud_ids and getattr(self, "_hud_runs", 0) >= HUD_GIVE_UP:
            return float("inf")  # 증강 칸이 안 보이는 화면: 새로 고르면 그때 몇 번만 확인
        if self.hud_ids and len(self.hud_ids) >= len(self._picked_names):
            return HUD_SETTLED
        return HUD_EVERY if self.offered else HUD_EVERY_MISSING

    def _live(self):
        try:
            return (self.live_fn() or {}) if self.live_fn else {}
        except Exception:
            return {}

    def picking_time(self):
        """증강을 고를 수 있는 때: 증강 레벨에 올라 아직 안 고름 · 죽어 있음 (칼바람에선 죽어 있을 때 고르는 일이 많다).
        이때는 상점이 열려 있어도 이름 줄을 매번 읽는다 (예전엔 3번에 1번이라 죽어 있을 때 뜬 선택 화면을 약 5초 늦게 알아봤다, 피드백 #8)"""
        return bool(self.aug_pending() or self._live().get("dead"))

    def spectating(self):
        """관전·리플레이 중이면 True: 고를 증강이 없다 (증강 칸 읽기가 한 번에 5초씩 헛돌았다, 2026-11-09)"""
        try:
            return bool(self.live_fn and (self.live_fn() or {}).get("spectator"))
        except Exception:
            return False

    def selection_likely(self):
        """선택 화면이 떠 있었거나 곧 뜰 때: 떠 있음 · 증강 레벨에 올라 아직 안 고름 · 죽어 있음 · 게임 시작 90초 안 (첫 증강)"""
        if self.tracker.showing or self.picking_time():
            return True
        t = self._live().get("gameTime")
        return t is not None and t < 90

    def aug_pending(self, now=None):
        """증강 레벨에 올랐는데 그 레벨 증강을 아직 안 골랐다 (선택 화면이 언제든 뜰 수 있다)"""
        now = now or time.time()
        if now >= self._pending_until or self._level is None:
            return False
        want = 1 + sum(1 for L in AUG_LEVELS if L <= self._level)
        return max(len(self._picked_names), len(self.hud_ids or [])) < want

    def urgent(self, now=None):
        """증강 선택 화면이 곧 뜨거나 떠 있을 때: 선택 화면이 보임·고른 뒤 확인 중·레벨이 막 오름·죽어 있음"""
        now = now or time.time()
        live = None
        if self.live_fn:
            try:
                live = self.live_fn() or {}
            except Exception:
                live = {}
        if live:
            lv = live.get("level")
            if lv is not None and lv != self._level:
                # 게임 시작(첫 증강)은 60초, 레벨이 오르면 FAST_AFTER_LEVEL 초
                self._fast_until = now + (FAST_AFTER_LEVEL if self._level is not None else 60)
                if self._level is not None and any(self._level < L <= lv for L in AUG_LEVELS):
                    self._pending_until = now + PENDING_FOR
                self._level = lv
        return bool(self.tracker.showing or self._verify or now < self._fast_until or self.aug_pending(now)
                    or (live and live.get("dead")) or not self.live_fn or not live or not live.get("inGame"))

    def _watch_inventory(self):
        """내 아이템이 바뀌면(샀거나 팔았음 = 상점이 열려 있었을 것) 다음 상점 읽기에서 못 알아봤을 때 그림을 남기게 한다"""
        if self._shop_probes >= SHOP_PROBES or self.shop:
            return
        try:
            live = (self.live_fn() or {}) if self.live_fn else {}
        except Exception:
            live = {}
        inv, gold = live.get("items"), live.get("gold")
        if inv is None:
            return
        inv = tuple(inv)
        # 산 것만 (골드가 줄었음). 물약을 마셔 아이템이 사라진 건 상점과 무관 (2026-10-15 기록: 3번 중 1번이 물약)
        prev_inv, prev_gold = self._inv if self._inv else (None, None)
        if prev_inv is not None and inv != prev_inv and gold is not None and prev_gold is not None and gold < prev_gold:
            self._shop_probe = time.time()
        self._inv = (inv, gold)

    def _find_shop_items(self, img, iw, ih, gh, image_name):
        """시험: 찍은 상점 그림에서 추천·바꿀 아이템 아이콘 자리를 찾아 기록만 한다 (화면 표시는 실제 그림으로 맞춘 뒤).
        가장 낮은 우선순위로 따로 돈다. 찾을 아이템이 몇 개뿐이라 가볍다 (합성 시험 9가지 크기 2.5초 → 크기를 알면 1가지)"""
        ids = [str(i) for i in (self.shop_targets or [])][:SHOP_FIND_MAX]
        if not ids or not self.icon_dir or getattr(self, "_shop_find_busy", False):
            return
        import os
        item_dir = os.path.join(os.path.dirname(self.icon_dir), "item")
        paths = {i: os.path.join(item_dir, f"{i}.webp") for i in ids if os.path.exists(os.path.join(item_dir, f"{i}.webp"))}
        if not paths:
            return
        k = iw / max(1, int(self.rect_w_for_area(iw)))  # 그림이 게임 창보다 줄어든 비율
        self._shop_find_busy = True
        game_n = getattr(self, "_game_n", 0)

        def job():
            try:
                lower_thread()
                import numpy as np
                import hudicons
                rgb = np.frombuffer(img, dtype=np.uint8).reshape(ih, iw, 4)[..., [2, 1, 0]]
                sizes = [self._shop_icon] if self._shop_icon else list(hudicons.SHOP_SIZES)
                t0 = time.time()
                found = hudicons.locate_items(paths, rgb, [s * gh * k for s in sizes])
                self._time("상점 아이템 찾기", t0)
                if game_n != getattr(self, "_game_n", 0):
                    return  # 찾는 동안 새 게임이 시작됐다: 지난 게임 그림의 결과를 새 게임 기록에 남기지 않는다
                sure = {i: f for i, f in found.items() if f["score"] >= hudicons.SHOP_SURE}
                if sure and not self._shop_icon:
                    # 찾은 크기를 기억한다 (다음엔 그 크기로만: 9배 가볍다)
                    self._shop_icon = round(sorted(f["size"] for f in sure.values())[len(sure) // 2] / (gh * k), 4)
                self._count("상점 아이템 찾기")
                self._count("상점 아이템 찾음", len(sure))
                self._rec("shopfind", {"image": image_name, "want": list(paths), "found": found, "sure": list(sure),
                                       "iconRatio": self._shop_icon, "scale": round(k, 4)})
            except ImportError:
                pass
            except Exception as e:
                self._rec("error", {"error": "상점 아이템 찾기: " + str(e)[:200]}, dedupe=True)
            finally:
                self._shop_find_busy = False
        threading.Thread(target=job, daemon=True, name="상점 아이템 찾기").start()

    def rect_w_for_area(self, iw):
        """상점 그림 영역의 원래 너비 (게임 창 기준 픽셀)"""
        rect = self._last_rect
        return rect[2] * (SHOP_PROBE_AREA[2] - SHOP_PROBE_AREA[0]) if rect else iw

    def _grab_area(self, cap, rect, area, max_w):
        """게임 창의 (x0, y0, x1, y1) 비율 영역을 너비 max_w 이하로 줄여 찍는다 → (이미지, 너비, 높이)"""
        gx, gy, gw, gh = rect
        ax0, ay0, ax1, ay1 = area
        aw, ah = int(gw * (ax1 - ax0)), int(gh * (ay1 - ay0))
        k = min(1.0, max_w / max(1, aw))
        tw, th = max(1, int(aw * k)), max(1, int(ah * k))
        return cap.grab(gx + int(gw * ax0), gy + int(gh * ay0), aw, ah, tw, th), tw, th

    def scan_shop_only(self, cap, ocr, rect):
        """상점 창: 열려 있을 때만 게임 화면 상자를 띄운다 (평소엔 게임을 가리지 않게. 2026-10-14 지적). SHOP_EVERY 번에 한 번만"""
        gx, gy, gw, gh = rect
        self._last_rect = rect
        self._watch_inventory()
        self._shop_n = getattr(self, "_shop_n", 0) + 1
        now_due, self._shop_now = getattr(self, "_shop_now", False), False
        if self._shop_n % SHOP_EVERY and not self._shop_probe and not now_due:
            return
        t0 = time.time()
        # 아래 버튼 줄(작은 띠) 먼저, 못 찾으면 위쪽 탭 줄은 두 번에 한 번 (또는 막 샀을 때)
        (bx0, bx1), bb = SHOP_BOTTOM
        sw, _, _, _ = self.read_band(cap, ocr, rect, bb, (bx0, bx1))
        shop = find_shop(sw, gw, gh)
        self._top_n = getattr(self, "_top_n", 0) + 1
        if shop and shop_bottom_key(gw, gh) not in self._bottom_ok:
            self._bottom_ok.add(shop_bottom_key(gw, gh))
        # 이 창 크기에서 아래 버튼 줄로 알아본 적이 있으면 위쪽 탭 줄(큰 띠)은 막 샀을 때만 읽는다 (화면 잡기·글자 읽기를 줄인다)
        top_due = self._top_n % 2 == 0 and shop_bottom_key(gw, gh) not in self._bottom_ok and not self.protect
        # 막 샀을 때(_shop_probe·now_due)는 보호 중이어도 위쪽 탭 줄까지 읽는다: 첫 쇼핑이 게임 시작 직후 보호 켬과 겹쳐 못 알아봤다 (2026-10-22)
        if not shop and (self._shop_probe or top_due or now_due):
            tw_, _, _, _ = self.read_band(cap, ocr, rect, SHOP_BAND)
            sw = sw + tw_
            shop = find_shop(tw_, gw, gh)
        self._time("상점", t0)
        self._count("상점 읽기")
        if shop:
            self._count("상점 알아봄")
        if shop:
            self._shop_seen_at = time.time()
        # 산 직후 읽기는 사고 바로 닫으면 상점이 이미 닫힌 뒤다 → 직전 SHOP_SEEN_FOR 초 안에 알아봤으면 알아본 것
        # (2026-10-17 사미라 판: '산 직후 알아봄' 5번 중 1번이었지만 4번은 열려 있는 동안 이미 알아봤다)
        seen = bool(shop) or time.time() - getattr(self, "_shop_seen_at", 0.0) <= SHOP_SEEN_FOR
        if self._shop_probe:
            self._count("산 직후 읽기")
            if seen:
                self._count("산 직후 알아봄")  # 상점 인식 성공률 = 산 직후 알아봄 / 산 직후 읽기
        if self._shop_probe and not seen and self.rec and not self.protect:
            # 아이템을 막 샀는데 상점 창을 못 알아봤다 → 읽은 글자와 가운데 넓은 그림을 남긴다 (상점이 어디 어떻게 보이는지)
            self._shop_probes += 1
            wide, ww, wh = self._grab_area(cap, rect, SHOP_MISS_AREA, 1280)
            self._rec("shopmiss", {"read": [t for t, _, _ in segments(sw, gap=gw * 0.02)][:40],
                                   "image": self.rec.image("shopmiss", wide, ww, wh)})
        self._shop_probe = 0.0
        # 죽어 있는 동안(상점을 열어 두고 사는 때)은 한 번 못 읽었다고 닫지 않는다: 열림↔닫힘이 오가며 상자가
        # 큰 상자↔짧은 상자로 5초마다 바뀌었다 (2026-10-20 피드백 #20). 닫는 키(P·ESC)를 봤거나 살아 있으면 바로 닫는다
        dead = False
        try:
            dead = bool((self.live_fn() or {}).get("dead")) if getattr(self, "live_fn", None) else False
        except Exception:
            dead = False
        if not shop and self.shop and dead and not now_due and getattr(self, "_shop_miss", 0) < 1:
            self._shop_miss = getattr(self, "_shop_miss", 0) + 1
            shop = self.shop
        elif shop or not self.shop:
            self._shop_miss = 0
        if bool(shop) != bool(self.shop):
            data = {"open": bool(shop), "pos": shop}
            now = time.time()
            if shop and self.rec and self._shop_imgs < SHOP_IMGS and now >= self._shop_img_at and not self.protect:
                # 상점 창 안 아이템 아이콘에 표시하려면 상점이 실제로 어떻게 생겼는지 봐야 한다 → 가운데 넓게 (채팅 제외)
                # 처음 열었을 때 + SHOP_IMG_GAP 초 뒤 한 번 더 (아이템이 바뀐 모습)
                img, iw, ih = self._grab_area(cap, rect, SHOP_PROBE_AREA, 1600)
                data["image"] = self.rec.image("shop", img, iw, ih)
                data["area"], data["window"] = list(SHOP_PROBE_AREA), [gw, gh]
                self._shop_imgs += 1
                self._shop_img_at = now + SHOP_IMG_GAP
                if SHOP_FIND:
                    self._find_shop_items(img, iw, ih, gh, data["image"])
            self._rec("shop", data)
            self.shop = shop
            self._changed()
        self.shop = shop
