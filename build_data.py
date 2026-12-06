#!/usr/bin/env python3
"""칼바람 증강 모드(KIWI) 데이터 수집기.

Data Dragon(챔피언·아이템)과 CommunityDragon(증강·모드 아이템 목록·문자열)을 받아
web/data.json 과 web/icons/ 를 만든다. 원본 응답은 .cache/ 에 저장해 재실행 시 재사용한다.

  python3 build_data.py            # 캐시 있으면 재사용
  python3 build_data.py --refresh  # 패치 후 전부 다시 받기
"""
import hashlib
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from champion_data import (FEATURES, augment_effects, effect_target, game_as_ratio, item_spell, mode_cooldown, parse_lua_table, passive_spell,
                           process_champion, spell_cc_seconds, text_effects, wiki_extras, wiki_growth_fix)
from lol_calc import Calc, Expr, Node, expr_json, fmt_expr_ranks
from patch_check import check_augment, check_champion

ROOT = Path(__file__).resolve().parent
CACHE = ROOT / ".cache"
WEB = ROOT / "web"
ICONS = WEB / "icons"

DDRAGON = "https://ddragon.leagueoflegends.com"
CDRAGON = "https://raw.communitydragon.org/latest"
CDRAGON_PBE = "https://raw.communitydragon.org/pbe"
PREVIEW = "--no-preview" not in sys.argv  # 게임이 새 패치인데 커뮤니티 드래곤이 아직이면 새 증강을 PBE 에서 미리 가져온다


def patch_behind(game_version, data_version):
    """게임(Data Dragon '16.21.1')이 데이터(커뮤니티 드래곤 '16.20.8248524+…')보다 새 패치인가"""
    def mm(v):
        m = re.match(r"(\d+)\.(\d+)", v or "")
        return (int(m.group(1)), int(m.group(2))) if m else (0, 0)
    return mm(game_version) > mm(data_version)


def preview_name_ok(ko):
    """PBE 미리 보기로 가져올 만한 한국어 이름인가: 한 글자 이름(펜타킬 '둠')은 글자 인식 오인이 잦고,
    영문 id 같은 이름은 번역 전일 수 있다. 공식 이름이 영어인 증강(16.22 'RISE')도 있지만 미리 보기에선 가려낼 수 없어 빼고,
    커뮤니티 드래곤이 새 패치가 되면 정식 데이터로 들어온다"""
    ko = (ko or "").strip()
    return len(ko) >= 2 and not re.fullmatch(r"[A-Za-z_]+", ko)
WIKI = "https://wiki.leagueoflegends.com/en-us"
MODE = "KIWI"  # 칼바람 증강 모드 내부 이름
MODE_PATH = "Maps/Shipping/Map12/Modes/KIWI"

REFRESH = "--refresh" in sys.argv


DATA_FORMAT = 2  # data.json 형식 번호: 화면이 기대하는 칸이 바뀌면 올린다 (프로그램이 옛 형식의 받아 둔 데이터를 교체)
SAFE_ID = re.compile(r"[A-Za-z0-9_]{1,80}")  # 외부 데이터의 id 검사 (HTML 속성·파일 이름에 그대로 쓰인다)
UA = "kalbaram-addon (+https://github.com/theddack/kalbaram-addon)"  # 누가 받는지 밝힌다
FETCHED = {}
STALE = []  # 새로 받기에 실패해 전에 받아 둔 파일을 쓴 캐시 이름 (게임 원본이 섞이면 data.json 을 만들지 않는다)
WIKI_FAILED = []  # 이번에 못 받은 위키 자료 (확인 이슈에 올림)  # 출처 기록: 캐시 이름 → (주소, 받은 시각)


DAMAGE_TYPE = {"kPhysical": "physical", "kMagic": "magic", "kMixed": "mixed"}


def fetch(url, name):
    path = CACHE / name
    FETCHED.setdefault(name, (url, time.strftime("%Y-%m-%d %H:%M", time.localtime(path.stat().st_mtime))
                                   if path.exists() and not REFRESH else time.strftime("%Y-%m-%d %H:%M")))
    if path.exists() and not REFRESH:
        return path.read_bytes()
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            data = r.read()
    except Exception as e:
        if path.exists():  # 받기 실패 → 전에 받아 둔 것으로 (갱신 전체가 멈추지 않게)
            print(f"  [받기 실패 → 이전 파일 사용] {name}: {e}")
            STALE.append(name)
            return path.read_bytes()
        raise
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")  # 받다 끊긴 파일이 캐시에 남지 않게
    tmp.write_bytes(data)
    os.replace(tmp, path)
    return data


def fetch_wiki(url, name, parse=None, empty=None):
    """위키는 보강 자료라, 받기·해석에 실패해도 갱신 전체를 멈추지 않는다 (빈 값 + 경고)"""
    try:
        text = fetch(url, name).decode("utf-8")
        return parse(text) if parse else text
    except Exception as e:
        print(f"  [위키 실패 → 없이 진행] {name}: {e}")
        WIKI_FAILED.append(name)
        return empty


def fetch_json(url, name):
    return json.loads(fetch(url, name))


# ---------------------------------------------------------------- 효과 태그
# 점수 계산에 쓰는 공통 태그. 챔피언 가중치·증강·아이템이 모두 이 이름을 쓴다.
TAGS = ["AD", "AP", "AS", "CRIT", "ONHIT", "LETHAL", "MPEN", "HP", "ARMOR", "MR",
        "HEALSHIELD", "VAMP", "HASTE", "ULT", "MANA", "MS", "CC", "TRUE"]

# 툴팁 마크업 태그 → 효과 태그
MARKUP_TAGS = {
    # 피해 유형(physicalDamage/magicDamage)은 계수가 아니라서 태그로 쓰지 않는다
    "scalead": "AD", "scaleap": "AP",
    "attackspeed": "AS", "onhit": "ONHIT", "scalehealth": "HP", "scalearmor": "ARMOR",
    "scalemr": "MR", "healing": "HEALSHIELD", "shield": "HEALSHIELD", "lifesteal": "VAMP",
    "omnivamp": "VAMP", "speed": "MS", "truedamage": "TRUE", "status": "CC",
    "crit": "CRIT", "scaleabilityhaste": "HASTE", "scalemana": "MANA", "health": "HP",
}

# 본문 키워드 → 효과 태그 (정규식)
KEYWORDS = {
    "AD": r"공격력", "AP": r"주문력", "AS": r"공격 속도", "CRIT": r"치명타",
    "ONHIT": r"적중 시|기본 공격", "LETHAL": r"물리 관통|방어구 관통|물리 관통력",
    "MPEN": r"마법 관통", "HP": r"최대 체력|추가 체력|체력이 (?!회복)",
    "ARMOR": r"방어력", "MR": r"마법 저항력", "HEALSHIELD": r"회복|보호막",
    "VAMP": r"생명력 흡수|모든 피해 흡혈", "HASTE": r"스킬 가속|재사용 대기시간",
    "ULT": r"궁극기", "MANA": r"마나", "MS": r"이동 속도",
    "CC": r"기절|둔화|속박|에어본|공중으로 띄|군중 제어|도발", "TRUE": r"고정 피해",
}

# 아이템 스탯 → (태그, 기준값). 기준값만큼 있으면 강도 1.0
ITEM_STATS = {
    "FlatPhysicalDamageMod": ("AD", 45), "FlatMagicDamageMod": ("AP", 80),
    "PercentAttackSpeedMod": ("AS", 0.35), "FlatCritChanceMod": ("CRIT", 0.25),
    "FlatHPPoolMod": ("HP", 400), "FlatArmorMod": ("ARMOR", 50),
    "FlatSpellBlockMod": ("MR", 50), "PercentLifeStealMod": ("VAMP", 0.1),
    "FlatMPPoolMod": ("MANA", 500), "PercentMovementSpeedMod": ("MS", 0.05),
    "FlatMovementSpeedMod": ("MS", 45),
}
# 아이템 설명 문구에서 뽑아도 되는 효과성 태그 (스탯 태그는 설명에 '체력' 등이 나와도 무시)
ITEM_DESC_TAGS = {"HEALSHIELD", "CC", "ONHIT", "TRUE", "ULT", "VAMP", "LETHAL", "MPEN", "HASTE"}
ITEM_DDRAGON_TAGS = {
    "CooldownReduction": "HASTE", "AbilityHaste": "HASTE", "OnHit": "ONHIT",
    "ArmorPenetration": "LETHAL", "MagicPenetration": "MPEN", "LifeSteal": "VAMP",
    "SpellVamp": "VAMP", "Slow": "CC", "ManaRegen": "MANA",
}


def tag_text(plain, markup_names):
    tags = {}
    for name in markup_names:
        t = MARKUP_TAGS.get(name.lower())
        if t:
            tags[t] = max(tags.get(t, 0), 0.8)
    for t, pat in KEYWORDS.items():
        if re.search(pat, plain):
            tags[t] = max(tags.get(t, 0), 0.6)
    return tags


# ---------------------------------------------------------------- 툴팁 처리
SAFE_SPAN = set(MARKUP_TAGS) | {"keywordmajor", "keyword", "rarityprismatic", "raritylegendary",
                                "raritygeneric", "scalelevel", "spellname", "passive", "active",
                                "attention", "gold", "magicdamage", "physicaldamage", "recast",
                                "spellpassive", "spellactive", "magicpen", "armorpen", "lifesteal"}
BLOCK_TAGS = {"rules", "li", "flavortext", "maintext", "stats"}  # 줄을 바꿔서 표시


class RstStrings(dict):
    """게임 문자열 테이블. 26.21(16.21) 부터 새 키는 이름 대신 해시('{27215d72a6}' = xxh3_64(소문자 키) 하위 38비트, 16진 10자리)로만
    들어 있다 (PBE 16.22 에서 확인: 'Kiwi_Augment_Sound_Barrier_Name' → '{27215d72a6}' = '음속 장벽'). 이름으로 못 찾으면 해시로 찾는다"""
    BITS = 38

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.found = {}  # 해시로 찾은 문자열 {소문자 키: 값} — 증강 원본 대조(tools/aug_audit.js)가 xxhash 없이 읽게 캐시에 남긴다

    def _hash(self, key):
        try:
            import xxhash
        except ImportError as e:
            # 없으면 26.21 이후 새 증강 이름·설명이 모두 비는데도 '완료'로 끝나 망가진 data.json 이 저장됐다
            # (2026-10-23 맥 로컬 빌드). requirements-data.txt · requirements-build.txt 에 있다
            raise RuntimeError("xxhash 패키지가 없어 새 문자열(해시 키)을 못 찾아요 — pip install xxhash") from e
        return "{%010x}" % (xxhash.xxh3_64_intdigest(key.lower().encode("utf-8")) & ((1 << self.BITS) - 1))

    def get(self, key, default=None):
        if key in self:
            return dict.__getitem__(self, key)
        h = self._hash(key) if isinstance(key, str) and key else None
        if h and h in self:
            v = dict.__getitem__(self, h)
            self.found[key.lower()] = v
            return v
        return default


def expand_templates(text, strings, depth=0):
    """{{ 키 }} 를 문자열 테이블 값으로 바꾼다. {{SpellName}} 같은 제목용 키는 지운다."""
    def sub(m):
        key = re.sub(r"@[^@]*@", "", m.group(1)).strip().lower()
        if key in ("spellname", "spellnameonly") or depth > 3:
            return ""
        return expand_templates(strings.get(key, ""), strings, depth + 1)
    return re.sub(r"{{\s*([^}]+?)\s*}}", sub, text)


def desc_fill(spec, spell):
    """rules.json descFill: 이름이 해시라 못 푼 자리표시자에 넣을 값 (게임 데이터 값 이름으로, 패치를 따라간다).
    [{"dv": 값 이름, "pct": 퍼센트로, "plus": [[값 이름, 단위 글]]}] → 문자열 목록 (못 찾으면 None → '?' 그대로)"""
    calc = Calc(spell)
    out = []
    for f in spec or []:
        v = calc.value(f["dv"], 1)
        if v is None:
            out.append(None)
            continue
        # pct: ×100 하고 '%' 붙임, x100: ×100 만 (원문에 '%'가 이미 붙어 있는 자리: 구원 '체력이 @…@% 아래로')
        t = f"{round(v * 100, 2):g}%" if f.get("pct") else f"{round(v * 100, 2):g}" if f.get("x100") else f"{round(v, 3):g}"
        for dv, unit in f.get("plus", []):
            pv = calc.value(dv, 1)
            if pv is not None:
                t += f" + {unit} 1당 {round(pv * 100, 3):g}%"
        out.append(t)
    return out


def resolve_values(text, spell, fill=None):
    """@Name@, @Name*100@ 자리표시자를 DataValues·계산식으로 채운다. 못 채우면 rules descFill 값, 그것도 없으면 ?"""
    unresolved = []
    calc = Calc(spell)
    fill = list(fill or [])

    def sub(m):
        expr = m.group(1)
        if re.fullmatch(r"f\d+(\.\d+)?(\*[\d.]+)?", expr, re.I):
            return "(게임 중 집계)"  # 플레이 중 누적되는 값이라 정적 수치가 없음
        mm = re.fullmatch(r"([A-Za-z_][\w.]*?)(?:\.0)?(?:\*(-?[\d.]+))?", expr)
        if mm:
            name, k = mm.group(1), float(mm.group(2)) if mm.group(2) else 1
            e, pct = calc.resolve(name, 1)
            if e is not None:
                return fmt_expr_ranks([e.scale(k)], pct and k == 1)
        if fill:
            v = fill.pop(0)
            if v is not None:
                return v
        unresolved.append(expr)
        return "?"

    return re.sub(r"@([^@]+)@", sub, text), unresolved


def to_html(text):
    """게임 마크업을 안전한 HTML 로. 알려진 태그만 span 으로 남기고 나머지는 지운다."""
    out, names = [], []
    text = re.sub(r"%i:[^%]+%\??", "", text)  # 게임 내 인라인 아이콘 토큰
    for tok in re.split(r"(<[^>]*>)", text):
        m = re.fullmatch(r"<(/?)([A-Za-z0-9]+)[^>]*>", tok)
        if not m:
            out.append(tok.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))
            continue
        closing, name = m.group(1), m.group(2).lower()
        if name == "br" or (name in BLOCK_TAGS and not closing):
            out.append("<br>")
        elif name in SAFE_SPAN:
            names.append(name)
            out.append("</span>" if closing else f'<span class="t-{name}">')
    html = "".join(out)
    plain = re.sub(r"<[^>]+>", "", html)
    return html, plain, names


# ---------------------------------------------------------------- 아이템 능력치
# 아이템 설명 <stats> 줄의 이름 → 능력치 키. %가 붙은 값은 0~1 비율로 저장한다.
ITEM_STAT_NAMES = {
    "체력": "HP", "공격력": "AD", "주문력": "AP", "방어력": "ARMOR", "마법 저항력": "MR",
    "스킬 가속": "HASTE", "마나": "MANA", "물리 관통력": "LETHALITY", "마법 관통력": "MPEN",
    "이동 속도": "MS", "공격 속도%": "AS", "치명타 확률%": "CRIT", "치명타 피해량%": "CRITDMG",
    "이동 속도%": "MSP", "생명력 흡수%": "LS", "모든 피해 흡혈%": "OMNIVAMP",
    "방어구 관통력%": "ARPEN", "마법 관통력%": "MPENP", "체력 회복 및 보호막%": "HSP",
    "강인함%": "TENACITY", "기본 체력 재생%": "HP5P", "기본 마나 재생%": "MP5P",
}


def item_stats(description):
    stats, unknown = {}, []
    block = re.search(r"<stats>(.*?)</stats>", description)
    if not block:
        return stats, unknown
    for line in re.split(r"<br\s*/?>", block.group(1)):
        line = re.sub(r"<(?!/?attention)[^>]+>", "", line).strip()
        if not line:
            continue
        m = re.match(r"(.+?)\s*<attention>\s*([\d.]+)\s*(%?)\s*</attention>", line) \
            or re.match(r"<attention>\s*([\d.]+)(%?)</attention>\s*(.+)", line)
        if not m:
            m2 = re.match(r"(\D+?)\s*([\d.]+)\s*(%?)$", re.sub(r"</?attention>", "", line))
            if not m2:
                unknown.append(line)
                continue
            m = m2
        g = m.groups()
        if g[0].replace(".", "").isdigit():
            num, pct, name = g
        else:
            name, num, pct = g
        key = ITEM_STAT_NAMES.get(name.strip() + ("%" if pct else ""))
        if not key:
            unknown.append(line)
            continue
        val = float(num) / (100 if pct else 1)
        stats[key] = round(stats.get(key, 0) + val, 4)
    return stats, unknown


# ---------------------------------------------------------------- 챔피언 스킬 특성
TRAIT_TAGS = {"HEALSHIELD", "CC", "ONHIT", "MS", "TRUE", "VAMP", "HASTE", "ULT", "LETHAL", "MPEN", "HP", "AS", "CRIT"}


OFFICIAL_MODES = (("ARAM", 12), ("CLASSIC", 11))  # 공식 추천 아이템: 칼바람(맵 12) 우선, 없으면 일반 게임(맵 11)


def official_items(champ_bin):
    """라이엇 공식 챔피언별 추천 아이템 (챔피언 데이터 ItemRecommendationOverrideSet → mOverrides).
    mRecItemRanges 순서: 핵심 → 신발 → 3·4·5번째 → 상황별. → {"mode": "ARAM"|"CLASSIC", "ranges": [[아이템 id]]} 또는 None"""
    found = {}
    for v in champ_bin.values():
        if not isinstance(v, dict) or v.get("__type") != "ItemRecommendationOverrideSet":
            continue
        for o in v.get("mOverrides") or []:
            for ctx in o.get("mOverrideContexts") or []:
                for mode, map_id in OFFICIAL_MODES:
                    if ctx.get("mMapID") == map_id and ctx.get("mModeNameStringId") == mode:
                        found.setdefault(mode, o)
    for mode, _ in OFFICIAL_MODES:
        o = found.get(mode)
        if not o:
            continue
        ranges = [[str(i).split("/", 1)[1] for i in r.get("items") or [] if str(i).startswith("Items/") and str(i).split("/", 1)[1].isdigit()]
                  for r in o.get("mRecItemRanges") or []]
        ranges = [r for r in ranges if r]
        if ranges:
            return {"mode": mode, "ranges": ranges}
    return None


def _positive(e):
    """효과 수치가 0보다 큰가 (기본값·레벨 비례값(lvl)·계수 중 하나라도)"""
    vals = list(e.get("base") or []) + list(e.get("lvl") or []) + [v for r in (e.get("ratios") or {}).values() for v in (r if isinstance(r, list) else [r])]
    return any(isinstance(v, (int, float)) and v > 0 for v in vals)


ALLY_TARGETS_KINDS = ("ally", "allies", "selfAndAllies", "selfOrAlly")  # 아군이 받을 수 있는 대상 (v0.1.93 P4-A)


def _supports_ally(e):
    """이 효과가 아군에게 가는 몫이 있나 (회복·보호막은 대상, 그 밖에는 아군 강화 종류)"""
    if e.get("kind") in ("shield", "heal"):
        return _positive(e) and e.get("target") in ALLY_TARGETS_KINDS
    return bool(e.get("ally")) or str(e.get("kind", "")).startswith("ally")


def ally_support_sources(c):
    """아군을 돕는 효과가 나오는 곳 (스킬 칸·패시브·규칙 효과). 엔진 계산과 같은 단위로 센다."""
    src = set()
    for sp in c.get("spells") or []:
        if any(_supports_ally(e) for e in sp.get("effects") or []):
            src.add(sp["slot"])
    if any(_supports_ally(e) for e in (c.get("passive") or {}).get("effects") or []):
        src.add("P")
    for e in ((c.get("fightStats") or {}).get("_effects") or []):
        if _supports_ally(e):
            s = str(e.get("src") or "")
            src.add("P" if s.startswith("패시브") else s)
    return src


def ally_healshield_trait(c):
    """아군을 돕는 챔피언의 회복·보호막 특성 = 아군을 돕는 효과가 나오는 스킬·패시브 수 × 0.4 (최대 1).

    다른 특성(champion_traits)과 같은 규칙. 예전엔 '아군' + '회복·보호막' 문장이 하나라도 있으면 1.0 으로 고정해서,
    맨몸 지원 몫이 12%인 럭스와 83%인 소라카가 같은 값을 받았다 (v0.1.93 P3 E2, docs/v0.1.93_P3_분석.md).
    v0.1.93 P4-A 부터는 자기 회복·보호막(대상 self)은 세지 않는다.
    tests/scale.test.js 가 엔진 계산(tools/exp_env.js healShieldTrait)과 같은지 본다."""
    return round(min(1.0, len(ally_support_sources(c)) * 0.4), 2)


def _old_ally_healshield_trait(c):
    support = lambda e: (e.get("kind") in ("shield", "heal") and _positive(e)) or bool(e.get("ally")) or str(e.get("kind", "")).startswith("ally")
    src = set()
    for sp in c.get("spells") or []:
        if any(support(e) for e in sp.get("effects") or []):
            src.add(sp["slot"])
    if any(support(e) for e in (c.get("passive") or {}).get("effects") or []):
        src.add("P")
    for e in ((c.get("fightStats") or {}).get("_effects") or []):
        if support(e):
            s = str(e.get("src") or "")
            src.add("P" if s.startswith("패시브") else s)
    return round(min(1.0, len(src) * 0.4), 2)


def augment_tags(plain, names):
    """증강 설명 → 태그. 자기 회복·보호막만 주는 증강은 '회복·보호막'(HEALSHIELD) 태그를 달지 않는다.
    이 태그는 '아군을 회복·보호막으로 돕는 성향'이라 서포터 아이템(구원·월석 재생기 …) 점수를 끌어올린다.
    아이템 태그에는 이미 같은 규칙이 있었는데 증강에는 빠져 있었다 (2026-11-16 파이크 판: 자기 재생 증강 '바다의 영혼'이
    구원을 1순위로 올렸다). 아군을 돕는 증강(너만을 위해·음속 폭발 …)은 그대로 둔다."""
    tags = tag_text(plain, names)
    if "HEALSHIELD" in tags and "아군" not in plain:
        tags.pop("HEALSHIELD")
    return tags


def champion_traits(detail):
    """패시브 + 스킬 4개 설명에서 특성 태그와 피해 유형 비율을 뽑는다.

    특성 강도 = 그 태그가 나온 스킬 수 × 0.4 (최대 1). 아군 대상 회복·보호막은 1.0으로 본다.
    """
    abilities = [detail["passive"]["description"]] + [sp["tooltip"] for sp in detail["spells"]]
    counts, phys, magic, ally_support, features = {}, 0, 0, False, set()
    for raw in abilities:
        raw = re.sub(r"{{[^}]*}}", "", raw)
        html, plain, names = to_html(raw)
        lower = [n.lower() for n in re.findall(r"<([A-Za-z]+)", raw)]
        phys += lower.count("physicaldamage")
        magic += lower.count("magicdamage")
        for t in tag_text(plain, names):
            if t in TRAIT_TAGS:
                counts[t] = counts.get(t, 0) + 1
        if re.search(r"아군", plain) and re.search(r"회복|보호막", plain):
            ally_support = True
        for f, pat in FEATURES.items():
            if re.search(pat, plain):
                features.add(f)
    traits = {t: round(min(1.0, c * 0.4), 2) for t, c in counts.items()}
    # 아군을 돕는 챔피언의 회복·보호막 특성은 스킬 수치를 읽은 뒤 ally_healshield_trait 로 정한다 (v0.1.93 P3, 예전엔 1.0 고정)
    if not ally_support and "HEALSHIELD" in traits:
        traits["HEALSHIELD"] = min(traits["HEALSHIELD"], 0.4)  # 자기 회복만 있으면 약하게
    if ally_support:
        features.add("allysupport")
    dmg = phys + magic
    return traits, (round(magic / dmg, 2) if dmg else None), sorted(features)


# ---------------------------------------------------------------- 아이템 고유 효과
def purchase_only(item_bin):
    """게임 데이터의 구매 제한 → 'ranged' · 'melee' · None"""
    ids = [str(x).lower() for x in ((item_bin or {}).get("mRequiredPurchaseIdentities") or [])]
    if ids == ["ranged"]:
        return "ranged"
    if ids == ["melee"]:
        return "melee"
    return None


def item_passive(item_bin, strings):
    """아이템 고유 효과 설명을 수치로 채우고 피해·보호막·회복 효과를 뽑는다. (효과, 표시용 html, 적용한 모드)"""
    if not item_bin:
        return [], None, None
    spell, mode_used = item_spell(item_bin)
    keys = (item_bin.get("mItemDataClient") or {}).get("mTooltipData", {}).get("mLocKeys", {})
    raw = strings.get((keys.get("keyTooltip") or "").lower(), "")
    if not raw:
        return [], None, mode_used
    vals = {d["name"]: d["values"][0] for d in spell["DataValues"]}
    ranged_scale = None
    if "{{ Item_Melee_Ranged_Split_Dynamic }}" in raw.replace("{{Item", "{{ Item"):
        # 근접/원거리 값이 다른 효과: 근접 값으로 계산하고 원거리 비율을 따로 저장
        if vals.get("MeleeValue"):
            ranged_scale = vals.get("RangedValue", vals["MeleeValue"]) / vals["MeleeValue"]
        raw = re.sub(r"{{\s*Item_Melee_Ranged_Split_Dynamic\s*}}", "@MeleeValue*100@%", raw)
    raw = expand_templates(raw, strings)
    text, _ = resolve_values(raw, spell)
    html, plain, _ = to_html(text)
    effects = text_effects(raw, spell, plain)
    # 아이템 재사용 대기시간은 그 쿨다운 표시가 있는 고유 효과 구역(<passive>…) 안의 효과에만 건다
    # (몰락한 왕의 검: 쿨은 둔화 효과 것이고 적중 시 피해에는 없다)
    original = strings.get((keys.get("keyTooltip") or "").lower(), "")
    cd_names = set()
    if vals.get("Cooldown"):
        for sec in re.split(r"<passive>|<active>", original):
            if re.search(r"Item_Cooldown", sec):
                cd_names |= {n.split("*")[0].strip().lower() for n in re.findall(r"@([^@]+)@", sec)}
    for e in effects:
        if ranged_scale is not None:
            e["rangedScale"] = round(ranged_scale, 4)
        if e["name"].lower() in cd_names:
            e["cooldown"] = vals["Cooldown"]  # 발동 횟수 상한
        fix_attack_count(e, spell, vals)
    apply_ranged_scale(effects, spell)
    return effects, html, mode_used


def apply_ranged_scale(effects, spell):
    """게임 계산식의 원거리 챔피언 배율(mRangedMultiplier)을 효과의 rangedScale 로 (이미 정한 값은 그대로).
    2026-11-12 통합 점검 N1: 아이템 근접/원거리 문구만 읽어, 붐 앤 베이스·거대한 히드라 적중 피해 등을 원거리도 근접 값으로 셌다"""
    calc = Calc(spell)
    for e in effects:
        if e.get("rangedScale") is not None:
            continue
        rm = calc.ranged_mult(e.get("name", ""), 1)
        if rm is not None and abs(rm - 1) > 1e-9:
            e["rangedScale"] = round(rm, 4)


def fix_attack_count(e, spell, vals):
    """'세 번째 기본 공격마다' 처럼 한글 숫자로 쓴 효과를 '적중 시'(평타마다)로 읽던 것과, 최대값을 평소 값으로 쓰던 것을 고친다.
    게임 데이터에 근거가 있을 때만: AttackCount(몇 번째 공격) · 최대값 계산식(GameCalculationModified × 배수).
    2026-10-19 크라켄 학살자: '최대 350 을 평타마다'로 계산해 평타 초당 피해가 4.95배 → 원딜 추천 1순위가 늘 크라켄이었다
    (게임 데이터: AttackCount 3, DamageAmount 150 + 9레벨부터 레벨당 5, MaximumDamage = DamageAmount × MaxAmpNumber 1.75)"""
    n = vals.get("AttackCount")
    if n and (e.get("trigger") or {}).get("type") == "onhit":
        e["trigger"] = {"type": "attacks", "n": int(n), "from": f"{int(n)}번째 기본 공격마다 (게임 데이터 AttackCount)"}
    c = (spell.get("mSpellCalculations") or {}).get(e["name"]) or {}
    mult = (c.get("mMultiplier") or {}).get("mDataValue")
    k = vals.get(mult) if mult else None
    if e["name"].lower().startswith("maximum") and c.get("mModifiedGameCalculation") and k:
        for key in ("base", "lvl"):
            if isinstance(e.get(key), list):
                e[key] = [round(x / k, 3) for x in e[key]]
        e["name"] = c["mModifiedGameCalculation"]
        e["assume"] = f"최대값(기본 × {k:g})이 아니라 기본 피해로 계산 (대상 체력이 깎일수록 최대 {k:g}배)"


# ---------------------------------------------------------------- 위키 보강 데이터 (CC BY-SA)
MAYHEM_MOD_KEYS = {  # 위키 '증강 모드 전용 보정' 문구 → 우리 키
    "damage dealt": "dmg_dealt", "damage received": "dmg_taken", "healing done": "healing",
    "shielding done": "shielding", "ability haste": "ability_haste", "tenacity": "tenacity",
    "total attack speed": "total_as", "attack speed": "total_as", "energy regen": "energyregen_mod",
}


def patch_notes_url(ddragon_version, lang="ko-kr"):
    """Data Dragon 16.20.1 → 공식 패치 노트 26.20 주소 (2026년부터 연도 기준 번호)"""
    major, minor = ddragon_version.split(".")[:2]
    return (f"https://www.leagueoflegends.com/{lang}/news/game-updates/"
            f"league-of-legends-patch-{int(major) + 10}-{minor}-notes/"), f"{int(major) + 10}.{minor}"


def parse_mayhem_patch(page_html):
    """패치 노트의 '무작위 총력전: 아수라장' 섹션 → {intro, groups: [{title, entries: [{name, lines}]}]}"""
    import html as _html
    a = page_html.find('id="patch-aram:-mayhem"')
    if a < 0:
        return None
    b = page_html.find('<h2 id="patch-', a + 10)
    sec = page_html[a:b if b > 0 else None]
    txt = re.sub(r"<(h[2-4]|li|p|br|div)[^>]*>", "\n", sec)
    lines = [_html.unescape(x).strip() for x in re.sub(r"<[^>]+>", "", txt).split("\n")]
    lines = [x for x in lines if x and not x.startswith('id="')]
    groups, intro, cur, entry = [], [], None, None
    for ln in lines:
        if ln in ("챔피언", "증강", "아이템", "버그 수정", "룬"):
            cur = {"title": ln, "entries": []}
            groups.append(cur)
            entry = None
            continue
        if cur is None:
            intro.append(ln)
        elif cur["title"] == "버그 수정":
            cur["entries"].append({"name": "", "lines": [ln]})
        elif "⇒" in ln or ln.startswith(("삭제", "신규")) or ":" in ln:
            if entry is None:
                entry = {"name": "", "lines": []}
                cur["entries"].append(entry)
            entry["lines"].append(ln)
        else:
            entry = {"name": ln, "lines": []}
            cur["entries"].append(entry)
    return {"intro": intro[1:] if intro and intro[0].startswith("무작위") else intro, "groups": groups}


def norm_name(s):
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def mayhem_global_stats(page_text):
    """위키 ARAM: Mayhem 'Global stat changes' → 모든 챔피언이 받는 모드 능력치.
    {"hp": {"melee": [1레벨, 18레벨], "ranged": [...]}, "asCap": 공속 상한, "critAdaptive": 치명타 100% 초과 1%당 적응형}
    (2026-10-16: 베인·미스 포츈·케일 실제 체력이 원거리 20 + 380/17 × (레벨-1) 만큼 많은 것과 일치)"""
    m = re.search(r"=== Global stat changes ===(.*?)\n===", page_text, re.S)
    if not m:
        return {}
    sec, out = m.group(1), {}
    hp = re.search(r"formula1=(\d+) \+ \(\((\d+) - \d+\) / 17\).*?formula2=(\d+) \+ \(\((\d+) - \d+\) / 17\)", sec)
    if hp and "health" in sec.lower():
        out["hp"] = {"melee": [float(hp.group(1)), float(hp.group(2))], "ranged": [float(hp.group(3)), float(hp.group(4))]}
    cap = re.search(r"Attack speed cap changed to \{\{fd\|([\d.]+)\}\}", sec)
    if cap:
        out["asCap"] = float(cap.group(1))
    crit = re.search(r"in excess of .*?grants \{\{adaptive\|([\d.]+)\}\}", sec)
    if crit:
        out["critAdaptive"] = float(crit.group(1))
    return out


def mayhem_champion_overrides(page_text, wiki_champs):
    """위키 ARAM: Mayhem 페이지의 챔피언 표 → {DDragon id: {키: 값}}. '… changed to X% from Y%' 의 X 를 쓴다."""
    m = re.search(r"Champions=(.*?)(?:\|-\||</tabber>)", page_text, re.S)
    if not m:
        return {}
    api = {k: v.get("apiname") for k, v in wiki_champs.items() if isinstance(v, dict)}
    out = {}
    for row in m.group(1).split("\n|-")[1:]:
        cm = re.search(r"\{\{ci\|([^}|]+)", row)
        if not cm:
            continue
        cid = api.get(cm.group(1).strip())
        mods = {}
        for line in re.findall(r"\*\s*([A-Za-z ]+?) changed to ([+-]?\d+(?:\.\d+)?)(%?)", row):
            key = MAYHEM_MOD_KEYS.get(line[0].strip().lower())
            if not key:
                continue
            v = float(line[1])
            mods[key] = v if key == "ability_haste" or not line[2] else round(1 + v / 100, 4)
        if cid and mods:
            out[cid] = mods
    return out


def _wiki_ranks(text, ranks):
    """'{{ap|18 to 12}}' / '10 seconds at all ranks' / '60' → 랭크별 값 목록"""
    m = re.search(r"\{\{ap\|([\d.]+) to ([\d.]+)\}\}", text)
    if m:
        a, b = float(m.group(1)), float(m.group(2))
        return [round(a + (b - a) * i / max(1, ranks - 1), 2) for i in range(ranks)]
    m = re.search(r"\{\{ap\|([\d.]+(?:\|[\d.]+)+)\}\}", text)
    if m:
        vals = [float(x) for x in m.group(1).split("|")]
        return vals if len(vals) == ranks else None
    m = re.search(r"([\d.]+)\s*seconds?", text)
    return [float(m.group(1))] * ranks if m else None


def mayhem_cooldowns(page_text, wiki_champs):
    """위키 증강 모드 표의 스킬 조정 중 재사용 대기시간 → {DDragon id: {슬롯: '문구'}}
    정적 게임 데이터에는 모드별 쿨다운이 없어서(서버 적용) 위키에서 가져온다."""
    m = re.search(r"Champions=(.*?)(?:\|-\||</tabber>)", page_text, re.S)
    if not m:
        return {}
    api = {k: v.get("apiname") for k, v in wiki_champs.items() if isinstance(v, dict)}
    names = {}  # 위키 스킬 이름 → 슬롯
    for k, v in wiki_champs.items():
        if isinstance(v, dict):
            for slot in "qwer":
                for nm in (v.get(f"skill_{slot}") or {}).values() if isinstance(v.get(f"skill_{slot}"), dict) else (v.get(f"skill_{slot}") or []):
                    names[(k, nm)] = slot.upper()
    out = {}
    for row in m.group(1).split("\n|-")[1:]:
        cm = re.search(r"\{\{ci\|([^}|]+)", row)
        if not cm:
            continue
        champ = cm.group(1).strip()
        cid = api.get(champ)
        cur = None
        for line in row.split("\n"):
            am = re.search(r"\{\{c?ai\|([^|}]+)\|" + re.escape(champ), line)
            if am:
                ab = am.group(1).strip()
                cur = ab if ab in "QWER" else names.get((champ, ab))
                continue
            if cur and cid and re.search(r"^\*\s*Cooldown changed to", line.strip()):
                out.setdefault(cid, {})[cur] = line.strip()
    return out


def wiki_mayhem_augments(module_text, wiki_champs):
    """위키 증강 모듈 → {정규화 영어 이름: {"disabled": bool, "eligible": [DDragon id …]}}"""
    data = parse_lua_table(module_text)
    api = {k: v.get("apiname") for k, v in wiki_champs.items() if isinstance(v, dict)}
    out = {}
    for name, v in data.items():
        if not isinstance(v, dict):
            continue
        notes = v.get("notes", "") or ""
        champs = sorted({api[c] for c in re.findall(r"\{\{c?ai\|[^|}]+\|([^|}]+)", notes) if c in api})
        # 위키는 퀘스트 증강 이름 앞에 'Quest: ' 를 붙인다 (게임 이름에는 없음)
        out[norm_name(re.sub(r"^Quest:\s*", "", name))] = {
            "disabled": "currently disabled" in (v.get("description") or ""),
            "eligible": champs if len(champs) >= 3 else None, "wikiName": name,
            "description": v.get("description") or ""}
    return out


# ---------------------------------------------------------------- 출처 목록 (화면 '데이터 출처' 페이지)
SOURCE_INFO = [  # (캐시 이름 앞부분, 이름, 라이선스·이용 조건, 쓰는 곳)
    ("versions", "Riot Data Dragon", "라이엇 공개 데이터 (팬 제작물 정책)", "패치 버전"),
    ("champion", "Riot Data Dragon 챔피언", "라이엇 공개 데이터", "챔피언 이름·기본 능력치·스킬 설명(한글)"),
    ("item.json", "Riot Data Dragon 아이템", "라이엇 공개 데이터", "아이템 이름·능력치·설명"),
    ("map12", "CommunityDragon map12", "게임 파일 추출 (공개)", "칼바람 증강 모드 상점 아이템 목록"),
    ("kiwi", "CommunityDragon 칼바람 증강 모드", "게임 파일 추출 (공개)", "증강 수치·계산식·비활성 여부"),
    ("augment-lists", "CommunityDragon 증강 목록", "게임 파일 추출 (공개)", "모드별 증강 목록"),
    ("items.cdtb", "CommunityDragon 아이템 데이터", "게임 파일 추출 (공개)", "아이템 고유 효과 수치·모드 전용 수치"),
    ("lol.stringtable.json", "CommunityDragon 한국어 문자열", "게임 파일 추출 (공개)", "증강·패시브 한글 설명"),
    ("lol.stringtable.en", "CommunityDragon 영어 문자열", "게임 파일 추출 (공개)", "위키 증강 이름 짝짓기"),
    ("bins/", "CommunityDragon 챔피언 데이터", "게임 파일 추출 (공개)", "스킬 수치·계산식·모드 전용 수치 (173명)"),
    ("wiki_championdata", "LoL 위키 Module:ChampionData", "CC BY-SA 4.0", "칼바람 보정·공격 속도 계수·레벨당 공격력(Data Dragon 값이 0일 때)"),
    ("wiki_mayhemaugments", "LoL 위키 Module:MayhemAugmentData", "CC BY-SA 4.0", "비활성 증강·적용 스킬 목록"),
    ("wiki_itemdata", "LoL 위키 Module:ItemData", "CC BY-SA 4.0", "아이템 같은 계열"),
    ("wiki_mayhem_page", "LoL 위키 ARAM: Mayhem", "CC BY-SA 4.0", "증강 모드 전용 챔피언 보정·재사용 대기시간"),
    ("patchnotes", "라이엇 공식 패치 노트 (한국어)", "라이엇 공개 게시물 (요약·링크)", "이번 패치 아수라장 변경"),
]


def build_sources(fetched, patch_url):
    out = []
    for prefix, name, lic, used in SOURCE_INFO:
        hit = [(k, v) for k, v in fetched.items() if k.startswith(prefix)]
        if not hit:
            continue
        url, when = hit[0][1]
        if prefix == "bins/":
            url = f"{CDRAGON}/game/data/characters/"
        if prefix == "champion" and len(hit) > 1:
            url = f"{DDRAGON}/cdn/"
        out.append({"name": name, "url": url.split("?action=raw")[0], "license": lic, "used": used,
                    "fetched": max(v[1] for _, v in hit), "count": len(hit)})
    out.append({"name": "LoL 위키 골드 효율", "url": f"{WIKI}/Gold_efficiency", "license": "CC BY-SA 4.0",
                "used": "골드·모루 → 능력치 환산 기준값", "fetched": "수동 확인 2026-10-14", "count": 1})
    return out


# ---------------------------------------------------------------- 출처 링크
def wiki_page(name):
    return f"{WIKI}/" + urllib.parse.quote(name.replace(" ", "_"), safe=":/'()")


def aug_refs(en_name, wa, patch_url):
    refs = [{"label": "게임 데이터", "url": "https://raw.communitydragon.org/latest/game/maps/modespecificdata/kiwi.bin.json"}]
    if wa:
        refs.append({"label": "위키", "url": f"{WIKI}/ARAM:_Mayhem/Augments"})
    if patch_url:
        refs.append({"label": "이번 패치 노트", "url": patch_url + "#patch-aram:-mayhem"})
    if en_name:  # 통계는 가져오지 않고 보러 가는 링크만
        slug = re.sub(r"[^a-z0-9]+", "-", en_name.lower()).strip("-")
        refs.append({"label": "통계 보기 (외부)", "url": f"https://arammayhem.com/augments/{slug}/", "external": True})
    return refs


# ---------------------------------------------------------------- 증강 능력치 (rules.json stats)
def resolve_rule_stats(rules, aug_spells):
    """rules.json 의 stats 값을 숫자로 바꾼다.

    값 형식: 숫자 / "DataValue이름" / "-DataValue이름"(부호 반대) / {"calc": "계산식이름"}(레벨 비례·능력치 비례 가능)
    / {"calcRatio": "계산식이름", "stat": "MANA"} (계산식 안의 능력치 계수만). scale = 단위 맞추기(게임이 % 숫자로 적은 값 → 0.01),
    times(가정 배수)와 다르다. 게임 데이터 이름으로 적어 두면 패치로 수치가 바뀌어도 자동으로 따라간다.
    """
    warn = []
    for aid, r in rules["augments"].items():
        spec = r.get("stats")
        if not spec or aid not in aug_spells:
            continue
        calc = Calc(aug_spells[aid])
        out = {}
        for key, v in spec.items():
            if isinstance(v, (int, float, bool)):
                out[key] = v
            elif key == "_shred":  # C9-A3 중첩형 저항 감소 규칙: 숫자 해석 없이 그대로 넘긴다 (stats.js 가 푼다)
                out[key] = v
            elif isinstance(v, str):
                neg = v.startswith("-")
                val = calc.value(v.lstrip("-"), 1)
                if val is None:
                    warn.append(f"{aid}.{key}: 데이터 값 '{v}' 없음")
                    continue
                out[key] = -val if neg else val
            elif isinstance(v, dict) and "dv" in v:  # 게임 데이터 값 × 배수 (평균 중첩 같은 가정은 basis 에 이유)
                val = calc.value(v["dv"], 1)
                if val is None:
                    warn.append(f"{aid}.{key}: 데이터 값 '{v['dv']}' 없음")
                    continue
                out[key] = round(val * v.get("times", 1) * v.get("scale", 1), 6)
            elif isinstance(v, dict) and "calcRatio" in v:  # 계산식의 능력치 계수 (정신 변환: 최대 마나 × 0.5 → 0.5)
                e, _ = calc.calc(v["calcRatio"], 1)
                if e is None or not hasattr(e, "ratios") or v.get("stat") not in e.ratios:
                    warn.append(f"{aid}.{key}: 계산식 '{v['calcRatio']}' 에 {v.get('stat')} 계수 없음")
                    continue
                out[key] = round(e.ratios[v["stat"]] * v.get("scale", 1), 6)
            elif isinstance(v, dict) and "calc18" in v:  # 계산식의 18레벨 값 (중첩 계수는 stacks 개) × 배수
                e, _ = calc.calc(v["calc18"], 1)
                if e is None:
                    warn.append(f"{aid}.{key}: 계산식 '{v['calc18']}' 해석 실패")
                    continue
                if not hasattr(e, "ratios"):  # 곱셈 식은 여기서 숫자 하나로 못 줄인다
                    warn.append(f"{aid}.{key}: 계산식 '{v['calc18']}' 은 곱셈 식이라 18레벨 값으로 못 씀")
                    continue
                val = e.base + (e.lvl[1] if e.lvl else 0) + e.ratios.get("STACKS", 0) * v.get("stacks", 0)
                out[key] = round(val * v.get("times", 1) * v.get("scale", 1), 6)
            elif isinstance(v, dict) and "calc" in v:
                e, _ = calc.calc(v["calc"], 1)
                if e is None:
                    warn.append(f"{aid}.{key}: 계산식 '{v['calc']}' 해석 실패")
                    continue
                # scale = 단위 맞추기, times = 가정 배수(최대 중첩 수 등 — 이유는 basis 에)
                mul = v.get("scale", 1) * v.get("times", 1)
                if mul != 1:
                    e = e.scale(mul)
                # 능력치 계수(ratios)가 있으면 화면이 최종 능력치로 계산한다 (stats.js 늦은 능력치).
                # 계수는 작을 수 있어 자릿수를 넉넉히 (범람: 최대 마나 1당 0.00005 가 소수 넷째 자리 반올림으로 0 이 됐다)
                out[key] = {"base": [round(e.base, 8)], **({"lvl": [round(x, 8) for x in e.lvl]} if e.lvl else {}),
                            **({"ratios": {k2: [round(c, 8)] for k2, c in e.ratios.items()}} if e.ratios else {})} \
                    if hasattr(e, "ratios") else expr_json([e])
            elif key == "itemStats":  # 그 아이템을 가졌을 때만 붙는 능력치 {아이템 이름: {능력치: 값 | {calc18: 계산식}}} (업그레이드 증강)
                sub = {}
                for item_name, st in v.items():
                    vals = {}
                    for sk, sv in st.items():
                        if isinstance(sv, dict) and "calc18" in sv:
                            e, _ = calc.calc(sv["calc18"], 1)
                            if e is None or not hasattr(e, "ratios"):
                                warn.append(f"{aid}.itemStats.{item_name}.{sk}: 계산식 '{sv['calc18']}' 해석 실패")
                                continue
                            vals[sk] = round(e.base + (e.lvl[1] if e.lvl else 0), 6)
                        else:
                            vals[sk] = sv
                    sub[item_name] = vals
                out[key] = sub
            elif isinstance(v, dict):  # 스킬별 가속 {"Q": "QAbilityHaste"}
                sub = {}
                for slot, name in v.items():
                    if isinstance(name, (int, float)):  # 설명 수치를 바로 적은 것 (펜타킬 강화 스킬 가속 20)
                        sub[slot] = name
                        continue
                    val = calc.value(name, 1)
                    if val is None:
                        warn.append(f"{aid}.{key}.{slot}: 데이터 값 '{name}' 없음")
                    else:
                        sub[slot] = val
                out[key] = sub
        # 원거리 챔피언은 값이 다른 능력치: {능력치 키: 원거리 배율이 붙은 계산식 이름} → {키: 배율} (유리 대포 고정 피해 25% · 원거리 ×0.6)
        rs = {}
        for key, name in (r.get("rangedStats") or {}).items():
            rm = calc.ranged_mult(name, 1)
            if rm is None:
                warn.append(f"{aid}.rangedStats.{key}: 계산식 '{name}' 에 원거리 배율 없음")
            elif key in out:
                rs[key] = round(rm, 4)
        if rs:
            out["rangedScale"] = rs
        r["statsResolved"] = out
    return warn


FIGHT_SEC = 6  # 한타에서 평타를 이어 치는 시간 (web/stats.js AUTO_FIGHT_SEC 와 같은 가정)
AS_VALUE = re.compile(r"\s*(?:([\d.]+)~([\d.]+)(?:\(레벨 비례\))?|([\d.]+(?:/[\d.]+)*))\s*%(?:\(레벨 비례\))?")
FLAT_VALUE = re.compile(r"\s*(?:([\d.]+)~([\d.]+)(?:\(레벨 비례\))?|([\d.]+(?:/[\d.]+)*))")


def fight_buffs(c, rc, warn):
    """rules.json champions.fightBuffs: 자기 공격 속도를 올리는 스킬 (트리스타나 Q·미스 포츈 W 등).
    수치는 스킬 설명(게임 데이터로 채운 값)에서 최대 랭크·18레벨 값을 읽고, 가동률 = 지속 시간 ÷ 한타 FIGHT_SEC 초 (최대 1),
    기본 지속 효과는 1. 한타 기준 능력치(fightStats)에 더해 추천 점수에만 쓴다 (2026-11-12 통합 점검 D1: 약 30명이 계산에 없었다)"""
    out = []
    fs = dict(c.get("fightStats") or {})
    for spec in rc["fightBuffs"]:
        if spec["slot"] == "P":  # 패시브 (2026-11-13 통합: 벨베스·이렐리아 등 패시브 능력치)
            text = re.sub(r"<[^>]+>", "", c["passive"].get("desc", ""))
        else:
            sp = next((x for x in c["spells"] if x["slot"] == spec["slot"]), None)
            text = re.sub(r"<[^>]+>", "", (sp or {}).get("tooltip", ""))
        anchor = spec.get("anchor", "공격 속도가")
        pat = FLAT_VALUE if spec.get("flat") else AS_VALUE  # flat: '공격력이 30~230 증가' 처럼 % 가 아닌 값
        if spec.get("value") is not None:  # 설명에 수치가 없어 게임 데이터 값을 적은 것 (why 필수)
            m = None
        elif spec.get("before"):  # 'N%의 공격 속도를 얻습니다' 처럼 수치가 앞에 오는 문장
            m = re.search(pat.pattern + re.escape(spec["before"]), text)
        else:
            k = text.find(anchor)
            m = pat.match(text, k + len(anchor)) if k >= 0 else None
        if spec.get("value") is None and not m:
            warn.append(f"{c['id']}.fightBuffs {spec['slot']}: 설명에서 '{anchor} N%' 를 못 찾음")
            print("  [규칙] 경고:", warn[-1])  # 패치로 설명 문장이 바뀌면 빌드에서 바로 보이게
            continue
        if spec.get("value") is not None:
            val = spec["value"]
        else:
            val = float(m.group(2)) if m.group(2) else float(m.group(3).split("/")[-1])
            val = val if spec.get("unit") == "fraction" or spec.get("flat") else val / 100
        val *= spec.get("stacks", 1)  # 중첩당 값 × 최대 중첩
        up = spec.get("uptime", 1 if spec.get("passive") else min(1, spec["dur"] / FIGHT_SEC))
        stat = spec.get("stat", "AS")
        fs[stat] = round(fs.get(stat, 0) + val * up, 4)
        when = "기본 지속 효과" if spec.get("passive") else f"{spec['dur']:g}초"
        shown = f"{val:g}" if spec.get("flat") or stat in ("ARMOR", "MR", "AD") else f"{val * 100:g}%"
        out.append({"t": "game" if spec.get("value") is None else "calc",
                    "text": f"{'패시브' if spec['slot'] == 'P' else spec['slot']} {STAT_LABEL.get(stat, stat)} {shown} ({when}) × 한타 가동률 {up:.2f} — "
                    + ("스킬 설명 수치" if spec.get("value") is None else "게임 데이터 값") + (f" · {spec['why']}" if spec.get("why") else "")})
    if out:
        c["fightStats"] = fs
        out.append({"t": "assume", "text": f"가동률 = 지속 시간 ÷ 한타 {FIGHT_SEC}초 (한타 시작에 쓴다고 봄)",
                    "why": "구인수 중첩과 같은 한타 시간 가정이에요. 실게임 검증 필요", "noData": True})
    return out


OWN_HP_KEYS = {"HP", "bonusHP"}


def prune_target_hp_tags(rules, out_augs):
    """설명의 '최대 체력'이 대상 체력이면 자기 체력 태그(HP)를 뺀다: 계산 효과가 대상 체력(TGT_*)만 쓰고 자기 체력 계수·능력치가 없을 때.
    (2026-11-14 P1 E4: 화염 낙인 '최대 체력의 0.4% 화상'은 대상 체력인데 HP 태그가 붙어 체력 아이템과 연계로 잡혔다)
    규칙에서 tags 를 직접 정한 증강은 건드리지 않는다"""
    for a in out_augs:
        r = rules["augments"].get(a["id"]) or {}
        if "HP" not in (a.get("tags") or {}) or r.get("tags"):
            continue
        keys = set()
        for e in a.get("effects") or []:
            keys |= set((e.get("ratios") or {}).keys())
            keys |= {k.strip('"') for k in re.findall(r'TGT_\w+|"bonusHP"|"HP"', json.dumps(e.get("tree") or ""))}
        own = keys & OWN_HP_KEYS or any("HP" in k for k in (r.get("statsResolved") or {}))
        if not own and any(k.startswith("TGT_") for k in keys):
            del a["tags"]["HP"]


def summoner_cooldowns():
    """이 모드에서 쓸 수 있는 소환사 주문의 재사용 대기시간 {이름: 초}.

    칼바람 증강 모드(KIWI)의 표식(눈덩이) 80초 · 점멸 300초. 예전에는 소환사 주문 재사용 대기시간이
    계산에 아예 없어서, '소환사 주문을 쓰면' 터지는 증강을 한타에 한 번씩 그냥 세고 있었다 (v0.1.96 Phase 5B).
    """
    try:
        js = fetch_json(f"{CDRAGON}/plugins/rcp-be-lol-game-data/global/default/v1/summoner-spells.json",
                        "summoner-spells.json")
    except Exception as e:
        print("  [소환사 주문] 못 받음:", e)
        return {}
    out = {}
    for s in js:
        if MODE in (s.get("gameModes") or []) and s.get("cooldown"):
            out.setdefault(s["name"], float(s["cooldown"]))
    return out


def rule_summoner_triggers(rules, aug_spells, out_augs, summoners, warn):
    """rules.json summonerTrigger: '소환사 주문을 쓰면' 터지는 효과의 발동 간격 = 그 주문의 재사용 대기시간.

    증강이 그 주문에 스킬 가속을 주면(핀볼 50 · 데굴데굴 눈덩이! 100) 그만큼 짧아진다.
    발동 방식은 'time' 으로 적는다 — 쿨다운이 한타보다 길면 한타에는 한 번, 초당 피해는 그 간격으로 나뉜다.
    """
    by_id = {a["id"]: a for a in out_augs}
    for aid, r in rules["augments"].items():
        spec = r.get("summonerTrigger")
        if not spec or aid not in by_id or aid not in aug_spells:
            continue
        cd = summoners.get(spec["spell"])
        if not cd:
            warn.append(f"{aid}: 소환사 주문 '{spec['spell']}' 재사용 대기시간을 못 찾음")
            continue
        haste = Calc(aug_spells[aid]).value(spec["haste"], 1) if spec.get("haste") else 0
        if spec.get("haste") and not haste:
            warn.append(f"{aid}: 소환사 주문 가속 값 '{spec['haste']}' 없음")
        sec = round(cd * 100 / (100 + (haste or 0)), 2)
        src = f"소환사 주문 '{spec['spell']}' 재사용 대기시간 {cd:g}초"
        if haste:
            src += f" · 이 증강의 가속 {haste:g} → {sec:g}초"
        hit = 0
        for e in by_id[aid]["effects"]:
            if (e.get("trigger") or {}).get("type") in ("once", "time"):
                e["trigger"] = {"type": "time", "sec": sec, "from": src}
                hit += 1
        if not hit:
            warn.append(f"{aid}: summonerTrigger 를 걸 효과가 없음")


def rule_effects(rules, aug_spells, out_augs, warn):
    """rules.json effects: 설명에서 자동으로 못 뽑은 피해 효과를 게임 계산식 이름으로 붙인다 (패치 수치를 따라감)"""
    by_id = {a["id"]: a for a in out_augs}
    for aid, r in rules["augments"].items():
        if not r.get("effects") or aid not in by_id or aid not in aug_spells:
            continue
        calc = Calc(aug_spells[aid])
        added = []
        for spec in r["effects"]:
            if spec.get("dvBase") or spec.get("dvRatios"):  # 계산식 안이 이름 없는 값이라 못 풀 때: 이름 있는 데이터 값으로 '기본 + 능력치 비례'를 만든다
                b = calc.value(spec["dvBase"], 1) if spec.get("dvBase") else 0  # 기본 없이 비례만 (도취: 최대 마나 7%)
                rs = {k: calc.value(dv, 1) for k, dv in (spec.get("dvRatios") or {}).items()}
                e = None if b is None or None in rs.values() else Expr(b, None, rs)
            else:
                e, _ = calc.calc(spec["calc"], 1)
            if e is None:
                warn.append(f"{aid}: 효과 계산식 '{spec['calc']}' 해석 실패")
                continue
            trig = dict(spec.get("trigger") or {"type": "once"})
            if isinstance(trig.get("sec"), str):
                trig["sec"] = calc.value(trig["sec"], 1) or 0
            trig["from"] = spec.get("from", "rules.json")
            if spec.get("pctOf"):  # 계산식이 비율(최대 체력의 10% + 주문력 비례)이면 대상 능력치와 곱한다 (폭풍 쇄도 업그레이드)
                e = Node("*", [e, Expr(0, None, {spec["pctOf"]: 1})])
            if spec.get("times"):  # 평균 발동 비율·평균 중첩 (전부 다 무너뜨려: 앞선 중첩 평균 2, 5번째마다 폭발 = 1/5) — 이유는 basis
                e = e.scale(spec["times"])
            fx = {"kind": spec["kind"], "name": spec["calc"], **expr_json([e]), "trigger": trig}
            if spec.get("needsAuto"):  # 스킬 사용 후 다음 기본 공격에 터지는 효과 (장갑 충격 등: 주문 검과 같은 발동)
                fx["needsAuto"] = True
            if spec.get("needsItem"):  # 그 아이템이 있어야 터지는 효과 (업그레이드 증강)
                fx["needsItem"] = spec["needsItem"]
            for k in ("sec", "hits", "cooldown"):  # 아군 강화 지속시간·발동 횟수(바람전달자의 축복 3초) · 재사용 대기시간(광휘의 검 업그레이드: 주문 검 1.5초)
                if spec.get(k) is not None:
                    fx[k] = spec[k]
            if spec.get("needsMana"):  # 마나를 써야 나오는 효과 (푸른 방어막: '사용한 마나의 200~450%')
                fx["needsMana"] = True
            if spec.get("rangedScale") is not None:  # 원거리 챔피언은 값이 다른 효과 (해악의 숫자 3: 근접 6% · 원거리 3%, 위키)
                fx["rangedScale"] = spec["rangedScale"]
            else:
                apply_ranged_scale([fx], aug_spells[aid])
            # 설명에서 자동으로 뽑은 같은 효과(같은 계산식 이름·같은 발동 방식)가 있으면 규칙 것으로 바꾼다 (두 번 세지 않게).
            # 2026-11-14 간지럼 괴물: 적중 시 마법 피해 5~50 이 자동 추출 + 규칙으로 두 번 들어가 적중 피해가 2배였다 (전체 검증 P4)
            # 2026-12-05 v0.1.96 P5: 발동 방식까지 같아야 바꾸게 돼 있어, 규칙이 '발동 방식을 고치려고' 쓴 경우
            # (타오르는 새벽: once -> cast) 옛 효과가 남아 피해를 두 번 셌다. 같은 계산식 이름이면 발동 방식이
            # 달라도 규칙 것이 이긴다. 규칙이 직접 넣은 것(added)끼리는 서로 지우지 않는다 (한 규칙에 onhit+cast 둘 다 쓰는 자리가 있다)
            by_id[aid]["effects"] = [x for x in by_id[aid]["effects"] if any(x is y for y in added)
                                     or x.get("name") != fx["name"]]
            by_id[aid]["effects"].append(fx)
            added.append(fx)


def rule_drop_effects(rules, out_augs, warn):
    """rules.json dropEffects: 설명에서 자동으로 뽑았지만 피해가 아닌 효과를 뺀다.
    (튕기는 꿀벌: 퀘스트 보상 '공격력 +30'(ADPerMilestone)이 스킬 사용 후 물리 피해 30 으로 잡혔다, 2026-10-23 이슈 #42)"""
    by_id = {a["id"]: a for a in out_augs}
    for aid, r in rules["augments"].items():
        names = r.get("dropEffects")
        if not names or aid not in by_id:
            continue
        before = by_id[aid]["effects"]
        by_id[aid]["effects"] = [e for e in before if e.get("name") not in names]
        gone = {e.get("name") for e in before} - {e.get("name") for e in by_id[aid]["effects"]}
        for n in set(names) - gone:
            warn.append(f"{aid}: dropEffects '{n}' 에 해당하는 자동 효과가 없음")


def rule_effect_cooldowns(rules, aug_spells, out_augs, warn):
    """rules.json effectCooldown: 기본 공격·스킬마다 터지는 효과에 원본 재사용 대기시간을 건다 (발동 횟수 상한).

    설명에 '챔피언별 재사용 대기시간 30초'(골드 강탈)처럼 적혀 있거나 아예 없어서(쌍둥이 불꽃) 자동으로 못 읽은 것.
    없으면 기본 공격마다 터지는 것으로 세어 초당 피해가 수십 배로 부풀었다 (docs/증강_원본_대조_결과.md).
    """
    by_id = {a["id"]: a for a in out_augs}
    for aid, r in rules["augments"].items():
        spec = r.get("effectCooldown")
        if not spec or aid not in by_id or aid not in aug_spells:
            continue
        sec = Calc(aug_spells[aid]).value(spec["dv"], 1)
        if not sec:
            warn.append(f"{aid}: effectCooldown 데이터 값 '{spec['dv']}' 없음")
            continue
        hit = 0
        for e in by_id[aid]["effects"]:
            # cast* 는 갈래별 시전 빈도 (castCC·castHeal …, v0.1.96 Phase 5B 공통 계산 경로)
            trig_type = (e.get("trigger") or {}).get("type") or ""
            if (trig_type in ("onhit", "attacks") or trig_type.startswith("cast")) and not e.get("cooldown"):
                e["cooldown"] = sec
                e["trigger"]["cdFrom"] = f"재사용 대기시간 {sec:g}초 — 게임 데이터 값 '{spec['dv']}'"
                hit += 1
        if not hit:
            warn.append(f"{aid}: effectCooldown 을 걸 반복 발동 효과가 없음")


def rule_effect_cd_refund(rules, out_augs, warn):
    """rules.json effectCdRefund: 스킬을 쓸 때마다 줄어드는 재사용 대기시간 (마법 흡수 'Casting an Ability reduces this
    effect's cooldown by @TimeRefund@ seconds'). 실제로 몇 초가 되는지는 챔피언 시전 빈도에 달려 계산 엔진에서 푼다."""
    by_id = {a["id"]: a for a in out_augs}
    for aid, r in rules["augments"].items():
        spec = r.get("effectCdRefund")
        if not spec or aid not in by_id:
            continue
        hit = 0
        for e in by_id[aid]["effects"]:
            if (e.get("trigger") or {}).get("type") == "time":
                e["cdRefund"] = spec["sec"]
                e["trigger"]["cdFrom"] = f"스킬을 쓸 때마다 {spec['sec']:g}초 줄어듦"
                hit += 1
        if not hit:
            warn.append(f"{aid}: effectCdRefund 를 걸 'N초마다' 효과가 없음")


def rule_effect_crit_below(rules, aug_spells, out_augs, warn):
    """rules.json effectCritBelow: '체력이 X% 아래인 적에게는 치명타' 처럼 조건이 맞을 때만 일반 효과 대신 쓰는 치명타 버전 효과에
    조건 체력 비율(원본 값)을 붙인다 (e["critBelow"]). 계산은 일반 효과 + 조건 아래 몫 × (치명타 − 일반) (stats.js).
    없으면 일반·치명타 두 효과를 둘 다 전부 더했다 (2026-11-15 지옥불 난사 발동)."""
    by_id = {a["id"]: a for a in out_augs}
    for aid, r in rules["augments"].items():
        spec = r.get("effectCritBelow")
        if not spec or aid not in by_id or aid not in aug_spells:
            continue
        c = Calc(aug_spells[aid]).calc(spec["calc"], 1)[0]
        at = c.base if c else None
        if not at:
            warn.append(f"{aid}: effectCritBelow 값 '{spec['calc']}' 없음")
            continue
        hit = 0
        for e in by_id[aid]["effects"]:
            if re.search(r"crit", e.get("name") or "", re.I):
                e["critBelow"] = round(at, 4)
                hit += 1
        if not hit:
            warn.append(f"{aid}: effectCritBelow 를 걸 치명타 버전 효과가 없음")


def rule_effect_counts(rules, aug_spells, out_augs, warn):
    """rules.json effectCount / effectTrigger: 효과 한 번에 몇 발인지(원본 값), 발동 빈도를 바로잡는다.
    count = 원본 값(탄환 세례 5발·마법 미사일 3발·검무 8회), critPer = 치명타 확률 100% 일 때 더 쏘는 발 수(쌍둥이 불꽃 3·치명적 미사일 2).
    한 발만 세던 것 (2026-10-20 증강 원본 대조: 미구현 NumberOfMissiles·AdditionalBolts·TotalHits)"""
    by_id = {a["id"]: a for a in out_augs}
    for aid, r in rules["augments"].items():
        spec, trig = r.get("effectCount"), r.get("effectTrigger")
        if not (spec or trig) or aid not in by_id or aid not in aug_spells:
            continue
        calc = Calc(aug_spells[aid])
        fx = [e for e in by_id[aid]["effects"] if e["kind"] in ("physical", "magic", "true", "adaptive")]
        if not (fx if spec else by_id[aid]["effects"]):
            warn.append(f"{aid}: effectCount/effectTrigger 를 걸 효과가 없음")
            continue
        # 발동 방식은 그 증강의 모든 효과에 (같은 조건에서 피해와 회복이 같이 나는 증강: 굶주린 속박)
        for e in (fx if spec else by_id[aid]["effects"]):
            if spec:
                name = spec.get("dv") or spec.get("calc18")
                n = calc.value(name, 1) if spec.get("dv") else (calc.calc(name, 1)[0].base if calc.calc(name, 1)[0] else None)
                if n is None and name:
                    warn.append(f"{aid}: effectCount 값 '{name}' 없음")
                    continue
                if name:
                    e["count"] = n
                if spec.get("critPer"):
                    e["count"] = e.get("count", 1)
                    e["countCrit"] = calc.value(spec["critPer"], 1)
            if trig:
                e["trigger"] = {**trig, "from": trig.get("from", "rules.json effectTrigger")}


# 자동 규칙: rules.json 에 없는 증강(새 증강 등)은 설명의 '조건 없는 능력치 문장'만 능력치로 읽는다.
# 설명은 매번 게임 데이터 수치로 다시 채우므로 패치로 숫자가 바뀌어도 따라간다. 화면에 '자동 추정'으로 표시.
AUTO_STAT = [  # (설명 속 능력치 이름, 키, % 일 때 키, 나눌 값). 긴 이름부터 (체력 회복 및 보호막 효과 > 체력)
    ("회복 및 보호막 효과", "HSP", "HSP", 100), ("모든 피해 흡혈", "OMNIVAMP", "OMNIVAMP", 100),
    ("생명력 흡수", "LS", "LS", 100), ("치명타 확률", "CRIT", "CRIT", 100), ("공격 속도", "AS", "AS", 100),
    ("스킬 가속", "HASTE", None, 1), ("적응형 능력치", "adaptive", "adaptiveMult", 100),
    ("물리 관통력", "LETHALITY", None, 1), ("마법 관통력", "MPEN", "MPENP", 100),
    ("이동 속도", "MS", "MSP", 100), ("마법 저항력", "MR", None, 1), ("방어력", "ARMOR", None, 1),
    ("주문력", "AP", "APmult", 100), ("공격력", "AD", "ADmult", 100), ("체력", "HP", "HPmult", 100),
]
AUTO_COND = re.compile(r"시 |마다|동안|하면|면 |할 때|경우|중첩|퀘스트|보상|보유|이상|이하|처치|사망|적중|타격|"
                       r"사용하|대상|아군|주변|감소|잃|레벨 비례|당 |초 후|전투")
AUTO_SKIP = re.compile(r"멈춥|에만|만 적용|대신|바뀝|변경")  # 설명 어딘가에 이런 말이 있으면 통째로 사람 판단
AUTO_QUAL = re.compile(r"(궁극기|눈덩이|기본|총|소환사 주문|아이템|[QWER]|의)\s*$")  # 특정 대상 한정 수식어


def auto_stats(desc_html):
    """설명에서 조건 없는 '능력치가 N(%) 증가/획득' 문장을 능력치로. → ({키: 값}, [근거 문장])"""
    text = re.sub(r"<br\s*/?>", "\n", desc_html)
    text = re.sub(r"<[^>]+>", "", text)
    if AUTO_SKIP.search(text):
        return {}, []
    out, used = {}, []
    for i, sent in enumerate(re.split(r"(?<=다\.)|\n", text)):
        if (sent if i == 0 else sent[1:]).startswith(" "):  # 앞의 아이콘·스킬 이름이 빠진 문장 (Q 스킬 가속 등)
            continue
        s = sent.strip()
        if not s or AUTO_COND.search(s):
            continue
        hit = False
        for name, key, pkey, div in AUTO_STAT:
            m = re.search(re.escape(name) + r"(?:이|가|을|를)\s*([\d.]+)(%?)\s*(?:증가|획득|얻)", s)
            if not m or AUTO_QUAL.search(s[:m.start()]):
                continue
            k = pkey if m.group(2) else key
            if not k or k in out:
                continue
            out[k] = float(m.group(1)) / (div if m.group(2) else 1)
            s = s.replace(m.group(0), "")
            hit = True
        if hit:
            used.append(sent.strip())
    return out, used


# 화면 '근거'용 능력치 이름 (rules.json stats 키)
STAT_LABEL = {
    "critChanceMult": "치명타 확률 배수", "critToAD": "치명타 초과분 → 공격력", "critDmgMod": "치명타 피해 배수",
    "APtoBonusHP": "주문력 → 체력", "resistToAD": "방어·마저 → 공격력", "bonusMStoAD": "이동 속도 → 공격력", "APtoManaPct": "주문력 → 최대 마나 %",
    "bonusADmult": "추가 공격력 %",
    "HP": "체력", "AD": "공격력", "AP": "주문력", "ARMOR": "방어력", "MR": "마법 저항력", "AS": "공격 속도",
    "CRIT": "치명타 확률", "HASTE": "스킬 가속", "MS": "이동 속도", "MSP": "이동 속도", "LS": "생명력 흡수",
    "OMNIVAMP": "모든 피해 흡혈", "LETHALITY": "물리 관통력", "MPEN": "마법 관통력", "MPENP": "마법 관통력",
    "HSP": "회복·보호막 효과", "HPmult": "체력", "ADmult": "공격력", "APmult": "주문력", "ASmult": "총 공격 속도",
    "adaptive": "적응형 능력치", "adaptiveMult": "적응형 능력치", "dmgDealtMult": "가하는 피해",
    "skillDmgMult": "스킬 피해", "effectDmgMult": "아이템·증강 피해", "goldValue": "골드 가치",
    "basicHaste": "기본 스킬 가속", "ultHaste": "궁극기 가속 효과", "ultHasteAdd": "궁극기 가속",
    "slotHaste": "스킬별 가속", "onhitCdr": "적중 시 재사용 대기시간 감소(초)", "refundPct": "재사용 대기시간 반환 비율",
    "refundChanceRanged": "반환 확률(원거리)", "refundChanceMelee": "반환 확률(근접)", "invulnSec": "무적 시간(초)",
    "drSec": "피해 감소 → 무적 환산(초)", "controlSec": "제어력(초)", "controlPerCast": "스킬당 제어력(초)",
    "fearPerCast": "스킬당 공포(초)", "selfHeal": "자기 회복", "selfHp": "최대 체력 증가", "selfAbsorb": "주문 방어막·피해 흡수",
    "ehpPhysMult": "받는 물리 피해 감소",
    "ehpMagFlat": "마법 보호막", "bonusMANAtoAP": "추가 마나 → 주문력", "itemHPbonus": "아이템 체력 추가",
    "bonusResistMult": "추가 방어·마법 저항", "bonusARMORmult": "추가 방어력 증가", "bonusMRmult": "추가 마법 저항력 증가", "onhitRemainingPct": "남은 재사용 대기시간 감소",
    "refundAll": "모든 스킬에 반환 적용", "manaToHP": "최대 마나 → 체력", "skillVamp": "스킬 피해 → 회복",
    "healToDamage": "회복 → 피해", "ehpMult": "받는 피해 감소", "shieldMult": "스킬 보호막 강화", "ARPEN": "방어구 관통력", "AStoHASTE": "공격 속도 → 스킬 가속 전환", "HASTEtoDmg": "스킬 가속 1당 피해량", "critToHaste": "치명타 → 스킬 가속",
    "ultRefundEvery": "궁극기 추가 사용 주기(초)", "ultTriggerHaste": "궁극기 후 가속", "ultTriggerDur": "궁극기 후 지속(초)",
    "ultTriggerMs": "궁극기 후 이동 속도", "dashHaste": "돌진 스킬 가속", "fearCdDiv": "공포 시간 계산 나눗수",
    "APtoCRIT": "주문력 → 치명타 확률", "skillCritDmg": "스킬 치명타 피해", "onhitOnCrit": "치명타 시 적중 효과 추가", "onhitRepeat": "적중 효과 반복", "rampAS": "평타당 공격 속도 중첩", "rampMax": "최대 중첩",
    "effectCritDmg": "아이템·지속 피해 치명타 피해",
    "allyHealMult": "다른 아군 연쇄 회복", "allyShieldMult": "다른 아군 연쇄 보호막", "dmgToAllyHeal": "피해 → 아군 회복 충전", "allyHealCap": "아군 회복 최대", "allyActiveHeal": "사용 효과 아군 회복", "allyActiveShield": "사용 효과 아군 보호막",
}
# 0~1 비율로 저장하는 키 → 화면에 % 로
PCT_KEYS = {"AS", "CRIT", "MSP", "LS", "OMNIVAMP", "HSP", "MPENP", "HPmult", "ADmult", "APmult", "ASmult",
            "adaptiveMult", "dmgDealtMult", "skillDmgMult", "effectDmgMult", "refundPct", "refundChanceRanged",
            "refundChanceMelee", "ehpPhysMult", "itemHPbonus", "bonusResistMult", "bonusARMORmult", "bonusMRmult", "onhitRemainingPct",
            "bonusMANAtoAP", "ultTriggerMs", "manaToHP", "skillVamp", "healToDamage", "ehpMult", "shieldMult", "ARPEN", "skillCritDmg", "effectCritDmg", "allyHealMult", "allyShieldMult", "dmgToAllyHeal", "HASTEtoDmg"}


def _fmt_val(v, key=None):
    if key in PCT_KEYS and isinstance(v, (int, float)) and not isinstance(v, bool):
        return f"{round(v * 100, 2):g}%"
    if isinstance(v, dict):
        return " · ".join(f"{k} {_fmt_val(x)}" for k, x in v.items()) if "base" not in v else "레벨 비례"
    if isinstance(v, bool):
        return "예" if v else "아니요"
    return f"{v:g}" if isinstance(v, (int, float)) else str(v)


def rule_basis(rule, resolved, desc_html, warn, who):
    """규칙 수치마다 근거를 붙인다: 📊 게임 데이터 값 / 📖 설명 수치 / 🧮 계산 / ⚠️ 가정(이유). 근거 없는 가정값은 경고."""
    spec = rule.get("stats") or {}
    nums = {round(float(x), 4) for x in re.findall(r"\d+(?:\.\d+)?", re.sub(r"<[^>]+>", "", desc_html or ""))}
    out, unexplained = [], []
    if rule.get("auto"):
        out.append({"t": "auto", "text": rule.get("model", "").replace("자동 추정 (검토 필요): ", "설명 문장에서 자동으로 읽음: ")})
        wc = rule.get("wikiCheck") or {}
        ok = [STAT_LABEL.get(k, k) for k, v in wc.items() if v is True]
        bad = [STAT_LABEL.get(k, k) for k, v in wc.items() if v is False]
        if ok:
            out.append({"t": "wiki", "text": f"위키 설명과 일치: {', '.join(ok)}"})
        if bad:
            out.append({"t": "missing", "text": f"위키 설명과 다름 (확인 필요): {', '.join(bad)}"})
    for k, v in spec.items():
        label = STAT_LABEL.get(k, k)
        val = resolved.get(k, v)
        if isinstance(v, str):
            out.append({"t": "game", "text": f"{label} {_fmt_val(val, k)} — 게임 데이터 값 '{v.lstrip('-')}'"})
        elif isinstance(v, dict) and "dv" in v:
            out.append({"t": "game", "text": f"{label} {_fmt_val(val, k)} — 게임 데이터 값 '{v['dv']}'" + (f" × {v['times']:g}" if v.get("times", 1) != 1 else "")})
        elif isinstance(v, dict) and "calc18" in v:
            out.append({"t": "game", "text": f"{label} {_fmt_val(val, k)} — 게임 계산식 '{v['calc18']}' 18레벨 값"
                        + (f" (중첩 {v['stacks']}개)" if v.get("stacks") else "") + (f" × {v['times']:g}" if v.get("times", 1) != 1 else "")})
        elif isinstance(v, dict) and "calc" in v:
            out.append({"t": "game", "text": f"{label} — 게임 계산식 '{v['calc']}'" + (" (능력치 비례)" if isinstance(val, dict) and val.get("ratios") else "")})
        elif isinstance(v, dict) and "calcRatio" in v:
            out.append({"t": "game", "text": f"{label} {_fmt_val(val, k)} — 게임 계산식 '{v['calcRatio']}' 의 {v.get('stat')} 계수"})
        elif isinstance(v, dict) and "base" in v:  # 레벨 비례 수치 (설명에 나온 'a~b(레벨 비례)')
            lv = v.get("lvl") or [v["base"][0], v["base"][0]]
            out.append({"t": "desc", "text": f"{label} {lv[0]:g}~{lv[1]:g}(레벨 비례) — 설명에 나온 수치"})
        elif isinstance(v, dict):
            out.append({"t": "game", "text": f"{label} {_fmt_val(val)} — 게임 데이터 값 {', '.join(map(str, v.values()))}"})
        elif isinstance(v, bool):
            out.append({"t": "desc", "text": f"{label}: 설명 내용"})
        elif rule.get("basis"):
            continue  # 계산 근거(basis)가 설명한다. 설명 숫자와 우연히 같아도 '설명 수치'로 표시하지 않는다
        elif round(v, 4) in nums or round(v * 100, 4) in nums:
            out.append({"t": "desc", "text": f"{label} {_fmt_val(v, k)} — 설명에 나온 수치"})
        else:
            unexplained.append(f"{label} {_fmt_val(v, k)}")
    b = rule.get("basis") or {}
    if b.get("calc"):
        out.append({"t": "calc", "text": b["calc"]})
    for a in b.get("assume") or []:
        out.append({"t": "assume", "text": a["what"], "why": a["why"], "noData": a.get("noData", False)})
    if unexplained and not b:
        warn.append(f"{who}: 근거 없는 가정값 {', '.join(unexplained)} → rules.json basis 필요")
        out.append({"t": "missing", "text": "근거를 아직 적지 않은 값: " + ", ".join(unexplained)})
    return out


# 자동 추정 키 → 위키 영어 설명의 능력치 이름
WIKI_STAT = {
    "AS": "attack speed", "CRIT": "critical strike chance", "HASTE": "ability haste", "MS": "movement speed",
    "MSP": "movement speed", "AD": "attack damage", "ADmult": "attack damage", "AP": "ability power",
    "APmult": "ability power", "HP": "health", "HPmult": "health", "ARMOR": "armor", "MR": "magic resistance",
    "LS": "life steal", "OMNIVAMP": "omnivamp", "HSP": "heal and shield power", "adaptive": "adaptive force",
    "adaptiveMult": "adaptive force", "LETHALITY": "lethality", "MPEN": "magic penetration", "MPENP": "magic penetration",
}


def wiki_check(stats, wiki_text):
    """자동 추정 값마다 위키 설명에 같은 숫자 + 같은 능력치가 있는지: {키: True(일치)/False(다름)/None(위키에 없음)}"""
    text = re.sub(r"\{\{[a-z]+\|([^{}|]*\|)?", "", wiki_text or "", flags=re.I)
    text = re.sub(r"[{}'|\[\]]", " ", text).lower()
    out = {}
    for k, v in stats.items():
        word = WIKI_STAT.get(k)
        if not word or word not in text:
            out[k] = None
            continue
        want = round(v * 100, 2) if k in PCT_KEYS else round(v, 2)
        nums = set()
        for m in re.finditer(re.escape(word), text):
            nums.update(round(float(x), 2) for x in re.findall(r"\d+(?:\.\d+)?", text[max(0, m.start() - 40):m.start()]))
        out[k] = want in nums
    return out


def augment_category(plain):
    """숫자로 비교하기 어려운 증강의 종류 (화면에서 '왜 숫자가 없는지' 보여 주기)"""
    if re.search(r"퀘스트\s*:|조건\s*:.*보상\s*:", plain):
        return "quest"
    if re.search(r"무작위[^.]{0,12}(증강|영혼)|증강[^.]{0,8}무작위|일정 확률로 능력치 모루", plain):
        return "random"
    if re.search(r"소환사 주문|점멸 사용 가능 횟수|사용 시 커서 방향으로 돌진", plain):
        return "spell"
    return None


def augment_history(prev, out_augs, version):
    """이전 data.json 과 비교해 새 증강·설명 바뀐 증강을 찾는다.

    처음 본 패치(firstSeen)·설명이 바뀐 패치(descChanged)는 다음 갱신에도 이어 가서,
    같은 패치 동안은 매일 같은 목록이 나온다 (확인 이슈 내용이 하루 만에 사라지지 않게).
    """
    mm = lambda v: ".".join(str(v or "").split(".")[:2])
    old = {a["id"]: a for a in (prev or {}).get("augments", [])}
    for a in out_augs:
        # 게임 원문(자리표시자 채우기 전) 기준: 우리 해석 코드를 고쳐도 '바뀜'으로 잡히지 않게. 숫자는 빼고 문장만
        h = hashlib.sha1(re.sub(r"[\d.]+", "#", a.pop("_raw", "")).encode()).hexdigest()[:12]
        a["srcHash"] = h
        o = old.get(a["id"])
        if not prev:
            a["firstSeen"] = None  # 비교할 이전 데이터가 없으면 모름 (신규 표시 안 함)
        elif not o:
            a["firstSeen"] = version
        else:
            a["firstSeen"] = o.get("firstSeen")
            a["descChanged"] = version if o.get("srcHash") and o["srcHash"] != h else o.get("descChanged")
    new = [a for a in out_augs if a.get("firstSeen") and mm(a["firstSeen"]) == mm(version)]
    changed = [a for a in out_augs if a.get("descChanged") and mm(a["descChanged"]) == mm(version) and a not in new]
    return new, changed


# 위키에서만 오는 챔피언 값 (공속 계수·근접/원거리 체력·모드 재사용 대기시간은 게임 파일에서 읽어서 뺐다)
CHAMP_WIKI_KEYS = ("aram", "aramSource", "stats", "aramOff", "aramOffWhy")


def game_mode_hp(map12):
    """게임 파일 map12 'Kiwi_Balance' 상수 → 근접·원거리 추가 체력 {melee: [1레벨, 18레벨], ranged: […]} (없으면 None)
    (2026-10-21 확인: 근접 20·최대 600, 원거리 20·최대 400 = 위키 'Global stat changes' 와 같다)"""
    for v in (map12 or {}).values():
        if isinstance(v, dict) and v.get("mName") == "Kiwi_Balance":
            k = {n: (c or {}).get("mValue") for n, c in (v.get("mConstants") or {}).items()}
            if all(isinstance(k.get(n), (int, float)) for n in ("MeleeHealthBonus", "MeleeHealthBonusMax", "RangeHealthBonus", "RangeHealthBonusMax")):
                return {"melee": [k["MeleeHealthBonus"], k["MeleeHealthBonusMax"]], "ranged": [k["RangeHealthBonus"], k["RangeHealthBonusMax"]]}
    return None


def wiki_fallback_champs(prev, out_champs):
    """위키를 못 받았을 때 챔피언의 위키 값(칼바람 보정·레벨당 능력치 보정·모드 공속 상한 등)을 이전 data.json 에서"""
    pc = {c["id"]: c for c in (prev or {}).get("champions", [])}
    for c in out_champs:
        o = pc.get(c["id"])
        if not o:
            continue
        for k in CHAMP_WIKI_KEYS:
            if k in o:
                c[k] = o[k]
        if o.get("modeStats") and c.get("modeStats") is not None:  # 체력은 게임 파일 값 그대로, 공속 상한·치명타 초과분만
            c["modeStats"] = {**{k: v for k, v in o["modeStats"].items() if k != "hp"}, **c["modeStats"]}
        elif o.get("modeStats"):
            c["modeStats"] = o["modeStats"]


def wiki_fallback(prev, out_champs, out_items, out_augs, disabled):
    """위키를 못 받았을 때(2026-10-21 하루 종일 502) 위키에서 온 값을 이전 data.json 에서 이어 쓴다.
    없으면 칼바람 보정·공속 계수·모드 재사용 대기시간·아이템 같은 계열·증강 적용 스킬이 통째로 빠져 계산이 달라지고
    (테스트가 막아 새 패치 데이터가 하루 넘게 못 들어갔다). 이어 쓴 것은 data.json wikiFallback 에 남긴다"""
    if not prev:
        return None
    pi = {i["id"]: i for i in prev.get("items", [])}
    for it in out_items:
        o = pi.get(it["id"])
        if o and o.get("limit") and not it.get("limit"):
            it["limit"] = o["limit"]
    pa = {a["id"]: a for a in prev.get("augments", [])}
    for a in out_augs:
        o = pa.get(a["id"])
        if o and o.get("eligible") and not a.get("eligible"):
            a["eligible"] = o["eligible"]
    # 위키 기준으로 꺼 둔 증강(서버에서 끈 것)은 그대로 끈다
    wiki_off = {d[: -len(" (위키 기준)")] for d in prev.get("disabled", []) if d.endswith(" (위키 기준)")}
    gone = [a for a in out_augs if a["name"] in wiki_off]
    for a in gone:
        out_augs.remove(a)
        disabled.append(a["name"] + " (위키 기준)")
    return {"from": prev.get("builtAt"), "failed": list(WIKI_FAILED)}


def removed_augments(prev, out_augs, version):
    """이전 data.json 에 있었는데 이번 데이터에 없는 증강 (패치로 삭제·비활성). 같은 패치 동안은 이어 간다 (새 증강 페이지 'new.html')"""
    mm = lambda v: ".".join(str(v or "").split(".")[:2])
    ids = {a["id"] for a in out_augs}
    kept = [r for r in (prev or {}).get("removedAugs") or [] if mm(r.get("removedIn")) == mm(version) and r["id"] not in ids]
    seen = {r["id"] for r in kept}
    gone = [{"id": o["id"], "name": o.get("name"), "rarityName": o.get("rarityName"), "removedIn": version}
            for o in (prev or {}).get("augments", []) if o["id"] not in ids and o["id"] not in seen]
    return kept + gone


PATCH_ARROW = re.compile(r"([\d.]+)\s*(?:%|초)?\s*(?:⇒|→|->)\s*([\d.]+)")


def patch_mismatches(out_augs, aug_spells):
    """패치 노트의 '이전 ⇒ 이후' 숫자가 게임 데이터(설명 또는 값 목록)에 있는지 확인. 없으면 게임 파일 반영 전이거나 다른 수치."""
    bad = []
    for a in out_augs:
        plain = re.sub(r"<[^>]+>", "", a["desc"])
        nums = {float(x) for x in re.findall(r"\d+(?:\.\d+)?", plain)}
        for dv in (aug_spells.get(a["id"]) or {}).get("DataValues") or []:
            for x in dv.get("values") or []:
                nums.update({round(x, 4), round(x * 100, 4)})
        for line in a.get("patch") or []:
            for _, after in PATCH_ARROW.findall(line):
                try:
                    v = float(after)
                except ValueError:
                    continue
                if v not in nums:
                    bad.append((a, line))
    return bad


def review_report(version, new, changed, mismatch, rule_warn, auto_rules, no_number, hand_rules=()):
    """사람이 확인할 것 목록 (Markdown). 갱신 워크플로가 GitHub 이슈로 올린다."""
    out = [f"# 확인 필요 — 패치 {version}", "",
           "매일 갱신 때 자동으로 만든 목록이에요. 확인 후 rules.json 을 고치거나 이 이슈를 닫아 주세요.", ""]
    def sec(title, rows):
        if rows:
            out.extend([f"## {title} ({len(rows)})", *[f"- {r}" for r in rows], ""])
    sec("✨ 새 증강", [f"**{a['name']}** (`{a['id']}`) — "
                     + ("자동 추정 능력치 있음" if a["id"] in auto_rules else "숫자 없음: 규칙 필요" if a["id"] in no_number else "효과 자동 추출됨")
                     for a in new])
    sec("✏️ 설명이 바뀐 증강 (숫자 말고 문장이 바뀜)", [f"**{a['name']}** (`{a['id']}`)" + (" — 직접 만든 규칙 있음, 다시 확인" if a["id"] in hand_rules else "")
                                                for a in changed])
    label = {"applied": "📄 패치 노트 값 임시 적용", "stale": "⚠️ 게임 데이터가 아직 이전 값 (자리 못 짚음, 계산은 이전 값)",
             "differ": "⚠️ 이전·이후 값 모두 데이터에 없음"}
    sec("패치 노트 대조", [f"{label[r['status']]} — **{x['name']}**: {r['line']}" + (f" ({r['note']})" if r.get("note") else "")
                       for x, r in mismatch])
    sec("🔧 규칙 수치 경고 (값 이름이 사라짐 등)", rule_warn)
    sec("🌐 이번에 못 받은 위키 자료 (그 부분 없이 만듦)", WIKI_FAILED)
    return "\n".join(out) if len(out) > 4 else ""


ICON_MAX = {"augment": 128}  # 증강 아이콘은 256px 이지만 화면에서는 64px 이하로만 보인다 (선명도용 2배)


def optimize_icons(icons_dir):
    """아이콘 PNG → WebP (약 7.4MB → 2MB). Pillow 가 있을 때만 (웹 사이트·저장소용 데이터).

    프로그램의 '데이터 갱신'에는 Pillow 를 넣지 않아서 PNG 그대로 쓴다 → data.json iconExt 로 화면이 따라간다.
    """
    try:
        from PIL import Image
    except ImportError:
        return "png" if any(icons_dir.rglob("*.png")) or not any(icons_dir.rglob("*.webp")) else "webp"
    for png in list(icons_dir.rglob("*.png")):
        try:
            im = Image.open(png)
            im.load()
            limit = ICON_MAX.get(png.parent.name)
            if limit and max(im.size) > limit:
                im = im.resize((limit, limit), Image.LANCZOS)
            im.save(png.with_suffix(".webp"), "WEBP", quality=85, method=6)
            png.unlink()
        except Exception as e:
            print("  아이콘 변환 실패:", png.name, e)
            return "png"
    return "webp"


# ---------------------------------------------------------------- 수집
def configure(out=None, cache=None, refresh=None):
    """저장 위치를 바꾼다. 데스크톱 프로그램은 사용자 폴더에 받는다 (앱 번들 안은 쓰기 불가)."""
    global CACHE, WEB, ICONS, REFRESH
    if out:
        WEB = Path(out)
        ICONS = WEB / "icons"
    if cache:
        CACHE = Path(cache)
    if refresh is not None:
        REFRESH = refresh


def rules_hash(rules):
    """rules.json 내용의 지문. 칸 순서·줄 끝이 달라도 같은 내용이면 같은 값"""
    return hashlib.sha256(json.dumps(rules, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()[:16]


def main():
    # rules.json 은 챔피언 모드 능력치(mode)부터 증강·아이템 규칙까지 이 함수 곳곳에서 쓴다 → 맨 앞에서 한 번만 읽는다.
    # 2026-12-03 ~ 12-05: 아래 modeStats 가 rules 를 먼저 쓰는데 읽기는 한참 뒤였다 → UnboundLocalError 로
    # build_data.py 가 끝까지 못 돌았고, 근접 +15 방어력·마법 저항력(Phase 6 P0)이 web/data.json 에 못 들어갔다
    rules = json.loads((ROOT / "rules.json").read_text(encoding="utf-8"))
    # 지문은 '읽은 그대로'에서 뜬다. 아래에서 rules 에 계산한 칸(statsResolved 등)을 채워 넣기 때문에
    # 나중에 뜨면 rules.json 과 안 맞는다 (tools/data_check.py 가 그 둘을 견준다)
    rules_fingerprint = rules_hash(rules)
    CACHE.mkdir(parents=True, exist_ok=True)
    for d in ("champion", "item", "augment"):
        (ICONS / d).mkdir(parents=True, exist_ok=True)

    version = fetch_json(f"{DDRAGON}/api/versions.json", "versions.json")[0]
    cd_version = fetch_json(f"{CDRAGON}/content-metadata.json", "content-metadata.json")["version"]
    print("패치 버전:", version, "/ 게임 데이터:", cd_version)
    champs = fetch_json(f"{DDRAGON}/cdn/{version}/data/ko_KR/champion.json", "champion.json")["data"]
    champs = {k: v for k, v in champs.items() if SAFE_ID.fullmatch(k)}  # id 가 캐시 파일 경로에 쓰이므로 먼저 거른다
    items = fetch_json(f"{DDRAGON}/cdn/{version}/data/ko_KR/item.json", "item.json")["data"]
    map12 = fetch_json(f"{CDRAGON}/game/data/maps/shipping/map12/map12.bin.json", "map12.bin.json")
    kiwi = fetch_json(f"{CDRAGON}/game/maps/modespecificdata/kiwi.bin.json", "kiwi.bin.json")
    aug_lists = fetch_json(f"{CDRAGON}/plugins/rcp-be-lol-game-data/global/ko_kr/v1/augment-lists.json",
                           "augment-lists.json")
    items_bin = fetch_json(f"{CDRAGON}/game/items.cdtb.bin.json", "items.cdtb.bin.json")
    print("문자열 테이블 받는 중 (약 35MB, 첫 실행만)...")
    strings = RstStrings(fetch_json(f"{CDRAGON}/game/ko_kr/data/menu/en_us/lol.stringtable.json",
                                    "lol.stringtable.json")["entries"])
    # 위키 증강 이름(영어)과 짝짓기용 영어 문자열
    strings_en = RstStrings(fetch_json(f"{CDRAGON}/game/en_us/data/menu/en_us/lol.stringtable.json",
                                       "lol.stringtable.en.json")["entries"])
    # 게임 원본(증강 데이터·문자열)은 같은 때 받은 것끼리만 맞는다. 문자열만 옛 파일이면 새 증강이 이름 없이 만들어지는데도
    # '완료'로 끝났다 (프로그램 '데이터 갱신'은 사용자 PC 캐시가 있어 이 경로를 탄다, 2026-10-23 점검) → 실패로 끝내 이전 data.json 을 지킨다
    stale_core = [n for n in STALE if n in ("kiwi.bin.json", "augment-lists.json", "lol.stringtable.json", "lol.stringtable.en.json")]
    if stale_core and REFRESH:
        raise RuntimeError("게임 원본 일부를 새로 못 받았어요 (" + ", ".join(stale_core) + ") — 잠시 뒤 다시 해 주세요")
    wiki_aug_text = fetch_wiki(f"{WIKI}/Module:MayhemAugmentData/data?action=raw", "wiki_mayhemaugments.lua", empty="")
    wiki_items = fetch_wiki(f"{WIKI}/Module:ItemData/data?action=raw", "wiki_itemdata.lua", parse_lua_table, {})
    wiki_mayhem_page = fetch_wiki(f"{WIKI}/ARAM:_Mayhem?action=raw", "wiki_mayhem_page.txt", empty="")
    pn_url, pn_patch = patch_notes_url(version)
    try:
        patch = parse_mayhem_patch(fetch(pn_url, f"patchnotes_{pn_patch}.html").decode("utf-8"))
    except Exception as e:
        print("  패치 노트 받기 실패:", e)
        patch = None
    if patch:
        patch.update({"patch": pn_patch, "url": pn_url})
    patch_lines = {}  # 이름(한글) → 변경 줄
    for g in (patch or {}).get("groups", []):
        for en in g["entries"]:
            if en["name"]:
                patch_lines[en["name"]] = en["lines"]
    wiki = fetch_wiki(f"{WIKI}/Module:ChampionData/data?action=raw", "wiki_championdata.lua", parse_lua_table, {})
    try:
        wiki_augs = wiki_mayhem_augments(wiki_aug_text, wiki) if wiki_aug_text else {}
    except Exception as e:
        print("  [위키 증강 해석 실패 → 없이 진행]", e)
        WIKI_FAILED.append("wiki_mayhemaugments.lua")
        wiki_augs = {}
    item_wiki = {str(v.get("id")): k for k, v in wiki_items.items() if isinstance(v, dict) and v.get("id")}
    item_limit = {str(v.get("id")): v["itemlimit"] for v in wiki_items.values()
                  if isinstance(v, dict) and v.get("itemlimit") and v.get("id")}

    # --- 아이템: 칼바람 증강 모드가 실제로 쓰는 목록만
    mode = map12[MODE_PATH]
    mode_ids = set()
    for list_key in mode["itemLists"]:
        for ref in map12[list_key]["mItems"]:
            mode_ids.add(ref.split("/")[-1])
    out_items, missing, unknown_stats = [], [], []
    mode_ids = {i for i in mode_ids if i.isdigit()}  # 아이템 id 는 숫자만 (화면 속성·파일 이름에 쓰임)
    for iid in sorted(mode_ids, key=int):
        it = items.get(iid)
        if not it:
            missing.append(iid)
            continue
        if it.get("requiredChampion") or it.get("requiredAlly") or not it["gold"].get("purchasable"):
            continue
        is_boots = "Boots" in it.get("tags", [])
        depth = it.get("depth", 1)
        if is_boots and depth >= 2:
            kind = "boots"
        elif iid.startswith(("22", "99")) and len(iid) == 6:
            kind = "special"  # 증강 강화·퀘스트 보상 아이템 (22xxxx 6000G 강화템, 994403 황금 뒤집개). 상점 구매 불가
        elif not it.get("into") and it["gold"]["total"] >= 2000 and it.get("inStore", True):
            kind = "legendary"  # 상위 아이템이 없는 2000G 이상 완성템 (depth 로 판정하면 무한의 대검 등이 빠짐)
        else:
            continue  # 재료·소모품은 추천 대상 아님
        tags = {}
        for stat, val in it.get("stats", {}).items():
            if stat in ITEM_STATS and val:
                t, base = ITEM_STATS[stat]
                tags[t] = round(max(tags.get(t, 0), min(abs(val) / base, 1.5)), 2)
        for dt in it.get("tags", []):
            t = ITEM_DDRAGON_TAGS.get(dt)
            if t:
                tags[t] = max(tags.get(t, 0), 0.6)
        html, plain, names = to_html(it.get("description", ""))
        for t, s in tag_text(plain, names).items():
            if t == "HEALSHIELD" and "아군" not in plain:
                continue  # 자기 회복은 서포터용 '회복·보호막 강화'와 다르다
            if t in ITEM_DESC_TAGS:  # 스탯성 태그는 stats 값만 믿는다
                tags.setdefault(t, round(s * 0.7, 2))
        stats, unknown = item_stats(it.get("description", ""))
        unknown_stats.extend(f"{it['name']}: {u}" for u in unknown)
        effects, passive_html, mode_used = item_passive(items_bin.get(f"Items/{iid}"), strings)
        out_items.append({
            "id": iid, "name": it["name"], "kind": kind, "gold": it["gold"]["total"],
            "sell": it["gold"].get("sell"),  # 팔 때 돌려받는 골드 (교체 추천의 실제 비용)
            "tags": tags, "stats": stats, "desc": html, "effects": effects,
            "limit": item_limit.get(iid),  # 같은 계열 고유 효과(주문 검·히드라 …)는 하나만
            # 살 수 있는 챔피언 제한 (게임 데이터 mRequiredPurchaseIdentities: 루난의 허리케인 = 원거리만).
            # 2026-11-12 추천 점검: 근접 챔피언 빌드에 루난이 40번 들어갔다
            "only": purchase_only(items_bin.get(f"Items/{iid}")),
            "refs": [r for r in [
                {"label": "게임 데이터", "url": f"{CDRAGON}/game/items.cdtb.bin.json"},
                {"label": "위키", "url": wiki_page(item_wiki[iid])} if iid in item_wiki else None,
            ] if r],
            "passiveHtml": passive_html, "modeValues": mode_used,
            "from": [c for c in it.get("from", []) if c.isdigit()],  # 하위 부품 (지금 골드로 살 것 안내)
        })

    # 부품: 완성 아이템의 하위 부품 전체 (이름·가격·그 아래 부품). 게임 중 '지금 골드로 살 것' 계산에 쓴다
    parts = {}

    def add_part(pid):
        p = items.get(pid)
        if not p or pid in parts or not pid.isdigit():
            return
        parts[pid] = {"name": p["name"], "gold": p["gold"]["total"], "from": [c for c in p.get("from", []) if c.isdigit()],
                      # 게임 중 지금 능력치에 넣는다 (2026-10-17 카이사 판: 부품 공격력 20~35 가 빠져 계산이 실제보다 낮았다)
                      "stats": item_stats(p.get("description", ""))[0]}
        for c in parts[pid]["from"]:
            add_part(c)
    for i in out_items:
        for c in i["from"]:
            add_part(c)

    # --- 증강
    kiwi_names = next(g["augmentList"] for g in aug_lists if g["modeName"] == MODE)
    kiwi_names = [p.split("/")[-1] for p in kiwi_names]
    aug_data = {v["AugmentNameId"]: v for v in kiwi.values()
                if isinstance(v, dict) and v.get("__type") == "AugmentData"}
    rarity_name = {0: "실버", 1: "골드", 2: "프리즘"}
    out_augs, unresolved_total, disabled, disabled_ids, aug_spells = [], 0, [], set(), {}
    fill_rules = json.loads((ROOT / "rules.json").read_text(encoding="utf-8")).get("augments", {})  # descFill (설명 빈 값)
    wiki_matched = 0
    wiki_desc = {}  # 증강 id → 위키 영어 설명 (자동 추정 대조용)
    # 커뮤니티 드래곤이 아직 지난 패치인데 게임은 새 패치가 나왔으면(새 증강이 게임엔 있는데 데이터엔 없음) PBE 데이터에서
    # 새 증강만 미리 가져온다 (26.21: 게임 16.21 · 커뮤니티 드래곤 16.20 인 날, 새 증강 카드 이름을 못 읽어 평가가 비었다).
    # 수치는 PBE 값이라 실제와 다를 수 있다 → preview 표시. 커뮤니티 드래곤이 새 패치가 되면 저절로 실제 데이터로 바뀐다
    aug_sources = [(kiwi_names, aug_data, kiwi, strings, strings_en, None)]
    if PREVIEW and patch_behind(version, cd_version):
        try:
            p_kiwi = fetch_json(f"{CDRAGON_PBE}/game/maps/modespecificdata/kiwi.bin.json", "pbe_kiwi.bin.json")
            p_lists = fetch_json(f"{CDRAGON_PBE}/plugins/rcp-be-lol-game-data/global/ko_kr/v1/augment-lists.json", "pbe_augment-lists.json")
            p_str = RstStrings(fetch_json(f"{CDRAGON_PBE}/game/ko_kr/data/menu/en_us/lol.stringtable.json", "pbe_lol.stringtable.json")["entries"])
            p_en = RstStrings(fetch_json(f"{CDRAGON_PBE}/game/en_us/data/menu/en_us/lol.stringtable.json", "pbe_lol.stringtable.en.json")["entries"])
            p_names = [p.split("/")[-1] for p in next(g["augmentList"] for g in p_lists if g["modeName"] == MODE)]
            p_data = {v["AugmentNameId"]: v for v in p_kiwi.values() if isinstance(v, dict) and v.get("__type") == "AugmentData"}
            new = [n for n in p_names if n not in aug_data and n in p_data and p_data[n].get("Enabled") is not False
                   and preview_name_ok(p_str.get((p_data[n].get("NameTra") or "").lower()))]
            aug_sources.append((new, p_data, p_kiwi, p_str, p_en, "PBE"))
            print(f"  게임 {version} > 데이터 {cd_version}: PBE 에서 새 증강 {len(new)}개 미리 가져옴")
        except Exception as e:
            print("  [미리 보기] PBE 증강을 못 받음:", e)
    for kiwi_names_, aug_data_, K_, S_, SE_, preview in aug_sources:
      for name in kiwi_names_:
          if not SAFE_ID.fullmatch(name):  # 화면 속성·아이콘 파일 이름에 쓰이므로 영문·숫자·밑줄만
              print("  [건너뜀] 이상한 증강 id:", repr(name)[:60])
              continue
          a = aug_data_.get(name)
          if not a:
              missing.append(name)
              continue
          en_name = SE_.get((a.get("NameTra") or "").lower(), "")
          wa = wiki_augs.get(norm_name(en_name)) or {}
          if wa:
              wiki_matched += 1
          # 이름 칸이 빈 자리 표시용 증강(NameTra …_BlankName: 펜타킬 묶음의 공용 칸)은 고를 수 있는 증강이 아니라 뺀다.
          # 이름이 없어 목록·새 증강 페이지에 영문 id 'GoH_PentakillAug_Generic' 그대로 나왔다 (2026-10-22)
          if (a.get("NameTra") or "").lower().endswith("_blankname"):
              print("  [건너뜀] 이름 없는 자리 표시용 증강:", name)
              continue
          # 비활성: 게임 파일(Enabled=False) + 위키 '현재 비활성' 표시 (패치 없이 서버에서 끈 것까지)
          if a.get("Enabled") is False or wa.get("disabled"):
              label = S_.get((a.get("NameTra") or "").lower(), name)
              disabled.append(label + ("" if a.get("Enabled") is False else " (위키 기준)"))
              disabled_ids.add(name)
              continue
          wiki_desc[name] = wa.get("description", "")
          spell = K_.get(a.get("RootSpell", ""), {}).get("mSpell", {})
          raw = expand_templates(S_.get((a.get("AugmentTooltipTra") or "").lower()) or "", S_)
          # 툴팁이 다른 문구를 참조하는데 그 문구가 비어 있으면(가속 추구·위력 추구·압력솥·초장거리 저격) 기본 설명을 쓴다
          body = re.sub(r"<flavorText>.*?</flavorText>|<[^>]+>|\s+", "", raw, flags=re.S | re.I)
          if len(body) < 15:
              raw = expand_templates(S_.get((a.get("DescriptionTra") or "").lower()) or "", S_) or raw
          fill = desc_fill((fill_rules.get(name) or {}).get("descFill"), spell)
          text, unresolved = resolve_values(raw, spell, fill)
          ko_name = S_.get((a.get("NameTra") or "").lower(), "")
          # 패치 노트 대조: 게임 데이터가 아직 이전 값이고 자리가 확실하면 패치 노트 값으로 다시 계산
          p_check, patched = check_augment(spell, text, patch_lines.get(ko_name))
          if patched:
              spell = patched
              text, unresolved = resolve_values(raw, spell, desc_fill((fill_rules.get(name) or {}).get("descFill"), spell))
          aug_spells[name] = spell
          unresolved_total += len(unresolved)
          html, plain, names = to_html(text)
          icon = (a.get("AugmentLargeIconPath") or "").replace(".tex", ".png").lower()
          effects = augment_effects(raw, spell, plain)
          apply_ranged_scale(effects, spell)
          out_augs.append({
              "id": name,
              # 게임 데이터 아이콘이 공용 그림(genericabilityaugmenticon 등)이면 게임 증강 칸엔 다른 그림이 뜬다
              # (믿음직한 무기 = 챔피언 무기 그림) → 증강 칸 그림으로 확인할 수 없다
              "genericIcon": "generic" in icon or None,
              "num": a.get("AugmentPlatformId"),  # 경기 결과 파일(eog playerAugment1~6)의 증강 번호
              "effects": effects,
              "enName": en_name,
              "patch": patch_lines.get(ko_name),  # 이번 패치 변경
              "patchCheck": p_check or None,  # 줄마다 게임 데이터 대조 결과
              "refs": aug_refs(en_name, wa, pn_url if S_.get((a.get("NameTra") or "").lower(), "") in patch_lines else None),
              "eligible": wa.get("eligible"),  # 위키에 적용 스킬 목록이 있으면 그 챔피언들만 발동
              "name": S_.get((a.get("NameTra") or "").lower(), name),
              "rarity": a.get("rarity", 0),
              "rarityName": rarity_name.get(a.get("rarity", 0), "?"),
              "desc": ('<span class="muted small">미리 보기: 아직 정식 데이터가 없어 PBE(테스트 서버) 값이에요. 실제와 다를 수 있어요.</span><br>' + html) if preview else html,
              "tags": augment_tags(plain, names),
              "category": augment_category(plain),
              "unresolved": len(unresolved),
              "_icon": icon,
              "_cdragon": CDRAGON_PBE if preview else CDRAGON,
              "preview": preview,  # "PBE" = 커뮤니티 드래곤에 아직 없는 새 증강을 PBE 데이터로 미리 (수치가 실제와 다를 수 있음)
              "_raw": raw,
          })

    # --- 챔피언 (상세 데이터에서 스킬 특성 추출)
    (CACHE / "champion").mkdir(exist_ok=True)

    def detail(cid):
        for attempt in range(3):  # 챔피언 173명을 동시에 받아서 가끔 끊긴다
            try:
                return fetch_json(f"{DDRAGON}/cdn/{version}/data/ko_KR/champion/{cid}.json",
                                  f"champion/{cid}.json")["data"][cid]
            except Exception:
                if attempt == 2:
                    raise
                time.sleep(2)

    (CACHE / "bins").mkdir(exist_ok=True)

    def champ_bin(cid):
        for attempt in range(3):
            try:
                return fetch_json(f"{CDRAGON}/game/data/characters/{cid.lower()}/{cid.lower()}.bin.json",
                                  f"bins/{cid}.bin.json")
            except Exception:
                if attempt == 2:
                    raise
                time.sleep(2)

    (CACHE / "tactical").mkdir(exist_ok=True)

    def tactical(cid):
        """라이엇이 정한 챔피언 성향 (주 피해 유형 damageType, 평타↔스킬 style). 못 받으면 {} → 피해 유형 거르기 안 함"""
        try:
            return fetch_json(f"{CDRAGON}/plugins/rcp-be-lol-game-data/global/default/v1/champions/{champs[cid]['key']}.json",
                              f"tactical/{cid}.json").get("tacticalInfo") or {}
        except Exception:
            return {}

    print("챔피언 상세·스킬 데이터 받는 중...")
    with ThreadPoolExecutor(8) as ex:
        details = dict(zip(champs, ex.map(detail, champs)))
        bins = dict(zip(champs, ex.map(champ_bin, champs)))
        tacticals = dict(zip(champs, ex.map(tactical, champs)))
    out_champs, spell_unresolved, no_wiki, passive_found = [], 0, [], 0
    mode_global = mayhem_global_stats(wiki_mayhem_page)  # 모든 챔피언 공통 모드 능력치 (체력·공속 상한·치명타 초과분)
    game_hp = game_mode_hp(map12)  # 근접·원거리 추가 체력은 게임 파일 값이 우선 (위키가 멈춰도 최신)
    if game_hp:
        mode_global["hp"] = game_hp
    print(f"  모드 공통 능력치 (위키): {mode_global or '못 읽음'}")
    growth_fixed = []  # Data Dragon 성장치가 0 이라 위키 값으로 채운 칸
    mayhem_mods = mayhem_champion_overrides(wiki_mayhem_page, wiki)
    mayhem_cd = mayhem_cooldowns(wiki_mayhem_page, wiki)
    cd_applied = []
    for cid, c in champs.items():
        if not SAFE_ID.fullmatch(cid) or not str(c.get("key", "")).isdigit():
            print("  [건너뜀] 이상한 챔피언 id:", repr(cid)[:60])
            continue
        d = details[cid]
        traits, magic_share, features = champion_traits(d)
        spells, unresolved = process_champion(cid, d, bins[cid], c["name"])
        p_spell, p_key = passive_spell(bins[cid], cid)
        p_raw = expand_templates(strings.get((p_key or "").lower(), ""), strings)
        p_effects, p_html = [], None
        if p_raw:
            p_text, _ = resolve_values(p_raw, p_spell)
            p_html, p_plain, _ = to_html(p_text)
            p_effects = text_effects(p_raw, p_spell, p_plain)
            for e in p_effects:  # 패시브 회복·보호막의 대상 (v0.1.93 P4-A)
                if e["kind"] in ("heal", "shield"):
                    e["target"] = effect_target("", p_plain, c["name"])
            passive_found += 1
        spell_unresolved += unresolved
        for i, sp in enumerate(spells):
            sp["tooltip"], _, _ = to_html(sp["tooltip"])
            # 증강 모드 재사용 대기시간: 게임 파일이 우선, 게임 파일에 없을 때만 위키 표
            game_cd = mode_cooldown(bins[cid], d["spells"][i]["id"], len(sp["cooldown"])) if i < len(d["spells"]) else None
            if game_cd and game_cd != [round(v, 3) for v in sp["cooldown"]]:
                sp["cooldownBase"], sp["cooldown"] = sp["cooldown"], game_cd
                cd_applied.append(f"{c['name']} {sp['slot']} {sp['cooldownBase'][0]:g}→{game_cd[0]:g} (게임 파일)")
                continue
            if game_cd:
                continue
            line = mayhem_cd.get(cid, {}).get(sp["slot"])
            vals = _wiki_ranks(line, sp["ranks"]) if line else None
            if vals:  # 증강 모드 전용 재사용 대기시간 (위키)
                sp["cooldownBase"], sp["cooldown"] = sp["cooldown"], vals
                cd_applied.append(f"{c['name']} {sp['slot']} {sp['cooldownBase'][0]:g}→{vals[0]:g}")
        aram, as_ratio = wiki_extras(wiki, c["name"], cid)
        as_ratio = game_as_ratio(bins[cid], cid) or as_ratio  # 공격 속도 계수는 게임 파일 우선
        c["stats"], fixed = wiki_growth_fix(wiki, c["name"], cid, c["stats"])
        growth_fixed.extend(fixed)
        # 칼바람 증강 모드: 일반 칼바람 보정 위에 모드 전용 보정을 덮어쓴다 (위키)
        aram_source = "칼바람" if aram else None
        if cid in mayhem_mods:
            aram = {**(aram or {}), **mayhem_mods[cid]}
            aram_source = "칼바람 + 증강 모드"
        if as_ratio is None:
            no_wiki.append(cid)
        out_champs.append({
            "id": c["id"], "key": c["key"], "name": c["name"], "title": c["title"],
            "tags": c["tags"], "partype": c["partype"], "info": c["info"],
            "range": c["stats"]["attackrange"], "melee": c["stats"]["attackrange"] <= 250,
            "traits": traits, "magicShare": magic_share,
            # 주 피해 유형 (기본 빌드에서 반대 유형 아이템을 빼는 기준). kPhysical/kMagic/kMixed → physical/magic/mixed
            "damageType": DAMAGE_TYPE.get(tacticals[cid].get("damageType")),
            "style": tacticals[cid].get("style"),
            "features": features + (["melee"] if c["stats"]["attackrange"] <= 250 else ["ranged"]),
            "stats": c["stats"], "asRatio": as_ratio or c["stats"]["attackspeed"], "aram": aram,
            "aramSource": aram_source,
            # 모드 공통 능력치: 근접·원거리별 기본 체력 [1레벨, 18레벨], 공속 상한, 치명타 초과분 → 적응형
            "modeStats": {k: v for k, v in {
                # 제이스는 2026-11-13 판에서 원거리 값(−200)으로 나왔지만 케일(같은 원거리 정체성)은 근접 값이 맞았다(tests/replay).
                # 제이스는 형태(해머·캐논)에 따라 달라지는 것으로 보여 바꾸지 않는다 (실게임 확인 필요, docs/추천엔진_개선_결과.md)
                "hp": (mode_global.get("hp") or {}).get("melee" if c["stats"]["attackrange"] <= 250 else "ranged"),
                "asCap": mode_global.get("asCap"), "critAdaptive": mode_global.get("critAdaptive"),
                # 근접·원거리가 더 받는 추가 방어력·마법 저항력 (2026-12-03 v0.1.95 Phase 6 실사용 검증).
                # 위키 'Global stat changes' 자동 읽기(mayhem_global_stats)는 체력·공속 상한·치명타 적응형만 가져온다 →
                # 값은 rules.json 의 mode 한 곳에만 둔다 (근거·가정도 거기 있다).
                # 근접·원거리 값을 둘 다 넣는다: '검을 뽑아라'로 원거리가 근접이 되면 계산할 때 골라 써야 해서
                # (stats.js 가 champ.melee 로 고른다). 지금 원거리 값은 0 이라 아래 if v 에서 빠진다
                "meleeARMOR": (rules.get("mode") or {}).get("meleeBonusARMOR"),
                "meleeMR": (rules.get("mode") or {}).get("meleeBonusMR"),
                "rangedARMOR": (rules.get("mode") or {}).get("rangedBonusARMOR"),
                "rangedMR": (rules.get("mode") or {}).get("rangedBonusMR"),
            }.items() if v} or None,
            "patch": patch_lines.get(c["name"]),
            # 라이엇 공식 추천 아이템 (추천 점수 가산점. 칼바람 전용이 없으면 일반 게임, 둘 다 없으면 None)
            "officialItems": official_items(bins[cid]),
            "refs": [r for r in [
                {"label": "스킬 수치 (게임 데이터)", "url": f"{CDRAGON}/game/data/characters/{cid.lower()}/{cid.lower()}.bin.json"},
                {"label": "기본 능력치 (Data Dragon)", "url": f"{DDRAGON}/cdn/{version}/data/ko_KR/champion/{cid}.json"},
                {"label": "주 피해 유형 (게임 데이터)", "url": f"{CDRAGON}/plugins/rcp-be-lol-game-data/global/default/v1/champions/{c['key']}.json"},
                {"label": "칼바람 보정 (위키)", "url": f"{WIKI}/{urllib.parse.quote(c['id'])}/ARAM" if False else f"{WIKI}/ARAM:_Mayhem#List_of_mode_overrides"} if aram else None,
                {"label": "이번 패치 노트", "url": pn_url + "#patch-aram:-mayhem"} if patch_lines.get(c["name"]) else None,
            ] if r],
            "passive": {"name": d["passive"]["name"], "desc": p_html or to_html(d["passive"]["description"])[0],
                        "effects": p_effects,
                        "cc": spell_cc_seconds(re.sub(r"<[^>]+>", "", p_html or d["passive"]["description"]))},
            "spells": spells,
        })
    try:
        prev = json.loads((WEB / "data.json").read_text(encoding="utf-8"))
    except Exception:
        prev = None
    # 위키를 못 받았으면 위키에서 오던 챔피언 값(칼바람 보정 등)을 이전 데이터에서 — 패치 노트 덮어쓰기보다 먼저
    if WIKI_FAILED:
        wiki_fallback_champs(prev, out_champs)
    for c in out_champs:  # 패치 노트 대조 (모드 보정·재사용 대기시간은 확실하면 패치 노트 값으로)
        c["patchCheck"] = check_champion(c, c["patch"]) if c["patch"] else None
    # 챔피언 스킬·패시브의 '중첩당' 계수는 챔피언 중첩(CSTACKS)으로 (증강의 중첩과 섞이지 않게)
    def to_cstacks(o):
        if isinstance(o, dict):
            for key in ("ratios", "r"):
                if isinstance(o.get(key), dict) and "STACKS" in o[key]:
                    o[key]["CSTACKS"] = o[key].pop("STACKS")
            for v in o.values():
                to_cstacks(v)
        elif isinstance(o, list):
            for v in o:
                to_cstacks(v)
    rules_champs = json.loads((ROOT / "rules.json").read_text(encoding="utf-8")).get("champions", {})
    stack_warn = []
    for c in out_champs:
        to_cstacks(c["spells"])
        to_cstacks(c["passive"]["effects"])
        rc = rules_champs.get(c["id"])
        if rc and rc.get("asCap"):  # 공격 속도 상한이 챔피언마다 다른 경우 (그레이브즈: 재장전 속도 상한, 레벨 1·18 값)
            c["asCapLv"] = rc["asCap"]
        if rc and rc.get("asFixed"):  # 공격 속도 고정·추가 공격 속도는 공격력으로 (진)
            c["asFixed"] = rc["asFixed"]
        if rc and rc.get("fight"):  # 한타 기준 능력치·스킬 효과 (게임 계산식에 없는 설명 수치): 추천 점수에만
            c["fightStats"] = rc["fight"]
        if rc and rc.get("effectTarget"):  # 설명에서 읽은 회복·보호막 대상이 틀린 경우 덮어쓰기 (v0.1.93 P4-A, basis 에 근거)
            for slot, names in rc["effectTarget"].items():
                src = c["passive"]["effects"] if slot == "P" else (next((s for s in c["spells"] if s["slot"] == slot), {}) or {}).get("effects") or []
                for nm, tgt in names.items():
                    hit = [e for e in src if e.get("name") == nm]
                    if not hit:
                        stack_warn.append(f"{c['name']}: effectTarget {slot} '{nm}' 효과가 없음")
                    for e in hit:
                        e["target"] = tgt
        if rc and rc.get("dropEffects"):  # 서로 대안인 피해를 둘 다 세던 자리 (v0.1.95 F5-A, basis 에 근거)
            # 설명 원문이 '~한 경우' 로 갈라 놓은 값은 함께 들어가지 않는다 (카서스 Q 단일 대상, 럼블 E 위험 상태).
            # 이름이 비슷하다는 이유로 자동으로 빼지 않는다 — 챔피언·스킬·효과 이름을 규칙에 직접 적은 것만 뺀다.
            for slot, names in rc["dropEffects"].items():
                sp = next((s for s in c["spells"] if s["slot"] == slot), None)
                if sp is None:
                    stack_warn.append(f"{c['name']}: dropEffects {slot} 스킬이 없음")
                    continue
                for nm in names:
                    if not any(e.get("name") == nm for e in sp["effects"]):
                        stack_warn.append(f"{c['name']}: dropEffects {slot} '{nm}' 효과가 없음 (패치로 이름 바뀜?)")
                sp["effects"] = [e for e in sp["effects"] if e.get("name") not in names]
        if rc and rc.get("spellCd"):  # 게임 원본에 재사용 대기시간이 아예 없는 스킬 (v0.1.95 F5-D, basis 에 출처)
            # 데이터에 값이 생기면 그쪽을 쓴다 — 규칙은 0 인 자리만 채운다 (패치로 값이 들어오면 저절로 비켜난다)
            for slot, vals in rc["spellCd"].items():
                sp = next((s for s in c["spells"] if s["slot"] == slot), None)
                if sp is None:
                    stack_warn.append(f"{c['name']}: spellCd {slot} 스킬이 없음")
                    continue
                if max(sp["cooldown"] or [0]) > 0:
                    stack_warn.append(f"{c['name']}: spellCd {slot} 데이터에 값이 생겼다 ({sp['cooldown'][:3]}) → 규칙 미적용")
                    continue
                sp["cooldownFrom"] = "rules"
                sp["cooldown"] = [round(float(v), 2) for v in (vals * len(sp["cooldown"]))[:len(sp["cooldown"])]]                     if len(vals) == 1 else [round(float(v), 2) for v in vals]
        if rc and rc.get("perSecDamage"):  # 값 자체가 '초당 피해' 인 효과 (v0.1.95 F5-E, basis 에 근거)
            for slot, names in rc["perSecDamage"].items():
                sp = next((s for s in c["spells"] if s["slot"] == slot), None)
                for nm in names:
                    e = next((e for e in (sp or {}).get("effects", []) if e.get("name") == nm), None)
                    if e is None:
                        stack_warn.append(f"{c['name']}: perSecDamage {slot} '{nm}' 효과가 없음")
                    else:
                        e["perSec"] = True
        if rc and rc.get("dotTotal"):  # 몇 초에 걸쳐 들어가는 총량 (v0.1.95 F5-E)
            for slot, names in rc["dotTotal"].items():
                sp = next((s for s in c["spells"] if s["slot"] == slot), None)
                for nm, spec in names.items():
                    e = next((e for e in (sp or {}).get("effects", []) if e.get("name") == nm), None)
                    if e is None:
                        stack_warn.append(f"{c['name']}: dotTotal {slot} '{nm}' 효과가 없음")
                    else:
                        e["dotSec"] = spec["sec"] if isinstance(spec, dict) else spec
                        if isinstance(spec, dict) and spec.get("needsAuto"):
                            e["dotNeedsAuto"] = True
        if rc and rc.get("empowerAttack"):  # 기본 공격을 대체·강화하는 스킬 (v0.1.95 F5-E)
            for slot, spec in rc["empowerAttack"].items():
                sp = next((s for s in c["spells"] if s["slot"] == slot), None)
                e = next((e for e in (sp or {}).get("effects", []) if e.get("name") == spec["effect"]), None)
                if e is None:
                    stack_warn.append(f"{c['name']}: empowerAttack {slot} '{spec['effect']}' 효과가 없음")
                else:
                    e["empower"] = {k: v for k, v in spec.items() if k != "effect"}
        if rc and rc.get("onhitEvery"):  # 몇 번째 기본 공격마다 들어가는 피해 (v0.1.95 F5-C, basis 에 근거)
            for slot, names in rc["onhitEvery"].items():
                sp = next((s for s in c["spells"] if s["slot"] == slot), None)
                for nm, every in names.items():
                    e = next((e for e in (sp or {}).get("effects", []) if e.get("name") == nm), None)
                    if e is None:
                        stack_warn.append(f"{c['name']}: onhitEvery {slot} '{nm}' 효과가 없음")
                    else:
                        e["onhit"], e["every"] = True, every
        if rc and rc.get("autoReplace"):  # 기본 공격을 대체하는 스킬 (v0.1.95 F5-C, basis 에 근거)
            for slot, nm in rc["autoReplace"].items():
                sp = next((s for s in c["spells"] if s["slot"] == slot), None)
                e = next((e for e in (sp or {}).get("effects", []) if e.get("name") == nm), None)
                if e is None:
                    stack_warn.append(f"{c['name']}: autoReplace {slot} '{nm}' 효과가 없음")
                else:
                    e["autoReplace"] = True
        if rc and rc.get("dpsRate"):  # 장기 초당 피해의 발동 간격 (v0.1.95 F5-B, basis 에 근거)
            # 게임 파일에 충전 값이 있다고 모두 같게 세지 않는다. 바로 들어가는 피해인 스킬만 규칙에 적어 켠다
            # (설치물·평타 강화형은 적중 조건이 달라 여기서 켜지 않는다).
            for slot, how in rc["dpsRate"].items():
                sp = next((s for s in c["spells"] if s["slot"] == slot), None)
                if sp is None or (how == "ammo" and not sp.get("ammo")):
                    stack_warn.append(f"{c['name']}: dpsRate {slot} '{how}' 에 쓸 값이 없음")
                    continue
                sp["dpsRate"] = how
        if rc and rc.get("allyDealt"):  # 아군이 넣는 추가 피해 (나미 E 등): 서포터 자기 피해가 아니라 기준 아군의 적중 피해로 센다 (v0.1.93 P1)
            for slot, names in rc["allyDealt"].items():
                sp = next((s for s in c["spells"] if s["slot"] == slot), None)
                for nm, how in names.items():
                    e = next((e for e in (sp or {}).get("effects", []) if e.get("name") == nm), None)
                    if e is None:
                        stack_warn.append(f"{c['name']}: allyDealt {slot} '{nm}' 효과가 없음")
                    else:
                        e["ally"] = how
        buff_basis = fight_buffs(c, rc, stack_warn) if rc and rc.get("fightBuffs") else []
        if rc and rc.get("rangeAt18"):  # 레벨이 오르면 원거리가 되는 챔피언 (케일 6레벨 525 · 16레벨 625)
            c["range"] = rc["rangeAt18"]
            c["melee"] = False
        if rc and (rc.get("fight") or rc.get("rangeAt18")):
            c["fightBasis"] = rule_basis({"basis": rc.get("basis")}, {}, "", stack_warn, c["name"])
        if buff_basis:
            c["fightBasis"] = (c.get("fightBasis") or []) + buff_basis
        if rc and (rc.get("dropEffects") or rc.get("dpsRate") or rc.get("onhitEvery") or rc.get("autoReplace")
                   or rc.get("spellCd") or rc.get("perSecDamage") or rc.get("dotTotal")
                   or rc.get("empowerAttack")) and not (rc.get("fight") or rc.get("rangeAt18") or rc.get("effectTarget")):
            c["fightBasis"] = (c.get("fightBasis") or []) + rule_basis({"basis": rc.get("basis")}, {}, "", stack_warn, c["name"])
        if rc and rc.get("effectTarget") and not (rc.get("fight") or rc.get("rangeAt18")):
            c["fightBasis"] = (c.get("fightBasis") or []) + rule_basis({"basis": rc.get("basis")}, {}, "", stack_warn, c["name"])
        if rc and rc.get("allyBasis"):  # 아군이 넣는 추가 피해(allyDealt)의 근거
            c["fightBasis"] = (c.get("fightBasis") or []) + rule_basis({"basis": rc["allyBasis"]}, {}, "", stack_warn, c["name"])
        if rc and rc.get("aramOff") and rc["aramOff"].get("temporary"):
            # 임시 규칙은 원본이 갱신되면 할 일이 없어진다 → 그때 알려서 지우게 한다 (중복 적용 방지, v0.1.95)
            gone = [k for k in rc["aramOff"]["keys"] if k not in (c.get("aram") or {})]
            if gone:
                rule_warn.append(f"{c['name']}: aramOff 임시 규칙이 끌 값이 없다 ({', '.join(gone)}) → 원본이 갱신됐으니 rules.json 에서 지워도 된다")
        if rc and rc.get("aramOff") and c.get("aram"):  # 실게임 능력치 대조로 증강 모드에 없다고 확인한 일반 칼바람 보정
            c["aramOff"] = {k: c["aram"].pop(k) for k in rc["aramOff"]["keys"] if k in c["aram"]}
            c["aramOffWhy"] = rc["aramOff"]["why"]
            c["aram"] = c["aram"] or None
        if rc and (rc.get("stats") or rc.get("stacks")):  # 중첩형 패시브·스킬: 게임 중반 평균 중첩
            c["stackStats"] = rc.get("stats") or {}
            c["stacks"] = rc.get("stacks", 0)
            text = c["passive"]["desc"] + " ".join(sp["tooltip"] for sp in c["spells"])
            c["stackBasis"] = rule_basis(rc, c["stackStats"], text, stack_warn, c["name"])
        # 아군 지원 분류와 회복·보호막 특성: 스킬·패시브·규칙 효과가 모두 붙은 뒤에, 계산되는 효과로 정한다 (v0.1.93 P4-A).
        # 예전 기준은 '설명 한 줄에 아군 + 회복·보호막'이라, 아군 몫이 계산에 없는 챔피언(닐라·루시안·헤카림)도 들어왔다.
        if ally_support_sources(c):
            if "allysupport" not in c["features"]:
                c["features"] = sorted(c["features"] + ["allysupport"])
            c["traits"]["HEALSHIELD"] = ally_healshield_trait(c)
        elif "allysupport" in c["features"]:
            c["features"] = [f for f in c["features"] if f != "allysupport"]
            c["traits"]["HEALSHIELD"] = min(c["traits"].get("HEALSHIELD", 0), 0.4)  # 자기 회복만 있으면 약하게 (champion_traits 와 같게)
            if not c["traits"]["HEALSHIELD"]:
                c["traits"].pop("HEALSHIELD", None)
    out_champs.sort(key=lambda c: c["name"])

    # --- 아이콘
    jobs = [(f"{DDRAGON}/cdn/{version}/img/champion/{c['id']}.png", ICONS / "champion" / f"{c['id']}.png")
            for c in out_champs]
    jobs += [(f"{DDRAGON}/cdn/{version}/img/item/{i}.png", ICONS / "item" / f"{i}.png")
             for i in [x["id"] for x in out_items] + list(parts)]
    jobs += [(f"{a['_cdragon']}/game/{a['_icon']}", ICONS / "augment" / f"{a['id']}.png")
             for a in out_augs if a["_icon"]]
    jobs = [(u, p) for u, p in jobs if REFRESH or not (p.exists() or p.with_suffix(".webp").exists())]
    failed = []

    def dl(job):
        url, path = job
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=60) as r:
                path.write_bytes(r.read())
        except Exception:
            failed.append(url)

    print(f"아이콘 {len(jobs)}개 받는 중...")
    with ThreadPoolExecutor(16) as ex:
        list(ex.map(dl, jobs))
    icon_ext = optimize_icons(ICONS)
    # PNG 로 받는 경우(Pillow 없음)에도 PNG 받기에 실패해 WebP 만 남은 아이콘은 WebP 로 보여 준다
    webp_only = sorted(f"{p.parent.name}/{p.stem}" for p in ICONS.rglob("*.webp")
                       if not p.with_suffix(".png").exists()) if icon_ext == "png" else []
    for a in out_augs:
        a["icon"] = any((ICONS / "augment" / f"{a['id']}.{x}").exists() for x in ("png", "webp"))
        del a["_icon"], a["_cdragon"]

    aug_ids = {a["id"] for a in out_augs}
    item_names = {i["name"] for i in out_items}
    # 사용 효과가 있는 완성 아이템 (아이템 가속 증강 → items). 패치로 아이템이 바뀌어도 빌드할 때마다 다시 채운다
    active_items = [i["name"] for i in out_items if i["kind"] == "legendary" and "t-active" in (i["desc"] or "")]
    for r in rules["augments"].values():
        if r.get("itemsActive"):
            r["items"] = active_items
    for aid, r in rules["augments"].items():
        if aid not in aug_ids and aid not in disabled_ids:  # 비활성 증강 규칙은 다시 켜질 때를 위해 남겨 둔다
            print("  [규칙] 없는 증강:", aid)
        for n in r.get("items", []):
            if n not in item_names:
                print("  [규칙] 없는 아이템:", aid, n)
    summoner_cds = summoner_cooldowns()
    print(f"  소환사 주문 재사용 대기시간: {summoner_cds}")
    rule_warn = resolve_rule_stats(rules, aug_spells)
    rule_drop_effects(rules, out_augs, rule_warn)
    rule_effects(rules, aug_spells, out_augs, rule_warn)
    rule_summoner_triggers(rules, aug_spells, out_augs, summoner_cds, rule_warn)  # 소환사 주문 간격
    rule_effect_counts(rules, aug_spells, out_augs, rule_warn)  # 발동 방식(effectTrigger)을 먼저 고치고
    rule_effect_cooldowns(rules, aug_spells, out_augs, rule_warn)  # 그 방식을 보고 쿨다운을 건다
    rule_effect_cd_refund(rules, out_augs, rule_warn)  # 스킬을 쓰면 줄어드는 쿨
    rule_effect_crit_below(rules, aug_spells, out_augs, rule_warn)
    prune_target_hp_tags(rules, out_augs)
    # rules effectUptime: 조건이 맞을 때만 터지는 효과의 가동률 (아티스트 보호: 최대 사거리 75% 밖에서 쏜 공격만). 근거는 basis assume
    for aid, r in rules["augments"].items():
        if r.get("effectUptime") is not None:
            for a in out_augs:
                if a["id"] == aid:
                    for e in a["effects"]:
                        e["uptime"] = r["effectUptime"]
    auto_rules = {}  # rules.json 에 능력치 규칙이 없는 증강 → 설명에서 자동 추정
    for a in out_augs:
        if (rules["augments"].get(a["id"]) or {}).get("stats"):
            continue
        st, used = auto_stats(a["desc"])
        if st:
            r = rules["augments"].setdefault(a["id"], {})
            r.update({"statsResolved": st, "auto": True, "model": "자동 추정 (검토 필요): " + " / ".join(used)})
            r["wikiCheck"] = wiki_check(st, wiki_desc.get(a["id"], ""))
            auto_rules[a["id"]] = st
            bad = [k for k, ok in r["wikiCheck"].items() if ok is False]
            if bad:
                rule_warn.append(f"{a['name']}: 자동 추정 {', '.join(bad)} 값이 위키 설명과 다름 → 확인 필요")
    aug_by_id = {a["id"]: a for a in out_augs}
    for aid, r in rules["augments"].items():  # 규칙 수치 근거 (화면 '근거')
        if aid in aug_by_id and (r.get("stats") or r.get("statsResolved")):
            r["basisView"] = rule_basis(r, r.get("statsResolved") or {}, aug_by_id[aid]["desc"], rule_warn, aug_by_id[aid]["name"])
    for item in out_items:  # 아이템 고유 효과 능력치
        ir = rules.get("items", {}).get(item["name"])
        if not ir:
            continue
        if ir.get("dropEffects"):  # 버프를 피해로 잘못 뽑은 효과 (흐르는 물의 지팡이 '주문력 +40' → 마법 피해 40)
            before = {e.get("name") for e in item["effects"]}
            item["effects"] = [e for e in item["effects"] if e.get("name") not in ir["dropEffects"]]
            for n in set(ir["dropEffects"]) - before:
                rule_warn.append(f"아이템 {item['name']}: dropEffects '{n}' 에 해당하는 효과가 없음")
        for e in item["effects"]:  # 발동 방식 바로잡기 (루난의 허리케인 탄환: '적중 시'가 아니라 '기본 공격 시', 위키)
            if e.get("name") in (ir.get("effectTrigger") or {}):
                e["trigger"] = dict(ir["effectTrigger"][e["name"]])
            # 한 번 터질 때 몇 번 들어가는지 (지크의 융합 폭풍: 5초 동안 매초 → 5번). 게임 데이터 Duration 으로 정한다
            if e.get("name") in (ir.get("effectTicks") or {}):
                e["ticks"] = ir["effectTicks"][e["name"]]
        for n in set(ir.get("effectTicks") or {}) - {e.get("name") for e in item["effects"]}:
            rule_warn.append(f"아이템 {item['name']}: effectTicks '{n}' 에 해당하는 효과가 없음")
        for n in set(ir.get("effectTrigger") or {}) - {e.get("name") for e in item["effects"]}:
            rule_warn.append(f"아이템 {item['name']}: effectTrigger '{n}' 에 해당하는 효과가 없음")
        if not ir.get("stats"):
            continue
        # 패치로 수치가 바뀌었는지 보는 확인 문구: 상점 설명(desc)에 없고 아이템 칸 설명(passiveHtml)에만 적힌 수치가 있다
        # (지평선의 초점 '10% 증가한 피해'). 근거 표시(rule_basis)가 보는 범위와 같게 둘 다 본다
        plain = re.sub(r"<[^>]+>", "", (item.get("passiveHtml") or "") + item["desc"])
        if ir.get("check") and ir["check"] not in plain:
            rule_warn.append(f"아이템 {item['name']}: 설명에 '{ir['check']}' 없음 (패치로 수치 변경?) → 미적용")
            continue
        item["passiveStats"] = ir["stats"]
        item["basisView"] = rule_basis(ir, ir["stats"], (item.get("passiveHtml") or "") + item["desc"], rule_warn, item["name"])
    new_augs, changed_augs = augment_history(prev, out_augs, version)
    wiki_fb = wiki_fallback(prev, out_champs, out_items, out_augs, disabled) if WIKI_FAILED else None
    if wiki_fb:
        print(f"  위키 {len(WIKI_FAILED)}개 실패 → 위키 값은 이전 데이터({wiki_fb['from']})에서 이어 씀")
    removed_augs = removed_augments(prev, out_augs, version)
    mismatch = [(x, r) for x in out_augs + out_champs for r in (x.get("patchCheck") or [])
                if r["status"] in ("applied", "stale", "differ")]
    no_number = {a["id"] for a in out_augs
                 if not a["effects"] and not (rules["augments"].get(a["id"]) or {}).get("statsResolved")}
    report = review_report(version, new_augs, changed_augs, mismatch, rule_warn, auto_rules, no_number,
                           {k for k, v in rules["augments"].items() if not v.get("auto")})
    (WEB / "review.md").write_text(report, encoding="utf-8")
    sources = build_sources(FETCHED, pn_url if patch else None)
    data = {"version": version, "dataVersion": cd_version, "sources": sources, "patchNotes": patch,
            "builtAt": time.strftime("%Y-%m-%d %H:%M"), "mode": MODE, "iconExt": icon_ext, "iconWebpOnly": webp_only,
            # 이 데이터가 어느 rules.json 으로 만들어졌는지 (tools/data_check.py 가 빌드 앞에서 본다).
            # 글자 차이·순서에 안 흔들리게 정규화해서 해시한다 (줄 끝 차이·git 체크아웃으로 오탐이 나지 않게)
            "rulesHash": rules_fingerprint, "summoners": summoner_cds,
            "format": DATA_FORMAT, "tags": TAGS, "rules": rules,
            "disabled": disabled,
            "wikiFallback": wiki_fb,
            "champions": out_champs, "items": out_items, "parts": parts, "augments": out_augs,
            "removedAugs": removed_augs}
    # 해시로 찾은 문자열을 캐시에 (aug_audit.js 는 xxhash 가 없어 새 증강 툴팁을 못 읽고 '새 문제 없음'으로 넘겼다)
    (CACHE / "stringtable.found.json").write_text(json.dumps(strings.found, ensure_ascii=False), encoding="utf-8")
    tmp = WEB / "data.json.tmp"  # 쓰다 꺼져도 반쯤 쓰인 data.json 이 남지 않게
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, WEB / "data.json")

    n_leg = sum(i["kind"] == "legendary" for i in out_items)
    n_boots = sum(i["kind"] == "boots" for i in out_items)
    no_tag = sum(1 for a in out_augs if not a["tags"])
    with_q = sum(1 for a in out_augs if a["unresolved"])
    print(f"챔피언 {len(out_champs)} / 아이템 전설 {n_leg} + 신발 {n_boots} / 증강 {len(out_augs)}")
    print(f"  비활성(Enabled=False)이라 제외한 증강 {len(disabled)}개: {', '.join(disabled)}")
    print(f"  스킬 수치 못 채운 자리 {spell_unresolved}개 (스킬 {sum(len(c['spells']) for c in out_champs)}개 중)")
    print(f"  위키 데이터 없는 챔피언 {len(no_wiki)}명: {', '.join(no_wiki)}")
    print(f"  Data Dragon 성장치 0 → 위키 값: {len(growth_fixed)}칸 ({', '.join(sorted(set(growth_fixed)))})")
    print(f"  위키 증강 짝짓기 {wiki_matched}/{len(kiwi_names)}, 적용 스킬 목록 있는 증강 "
          f"{sum(1 for a in out_augs if a.get('eligible'))}개, 증강 모드 전용 보정 챔피언 {len(mayhem_mods)}명, "
          f"같은 계열 표시 아이템 {sum(1 for i in out_items if i.get('limit'))}개")
    print(f"  증강 모드 재사용 대기시간 조정 {len(cd_applied)}개: {', '.join(cd_applied)}")
    print(f"  패시브 수치 설명 찾음 {passive_found}명, 패시브 효과(피해·보호막·회복) 있는 챔피언 "
          f"{sum(1 for c in out_champs if c['passive']['effects'])}명")
    print(f"  고유 효과 수치 뽑은 아이템 {sum(1 for i in out_items if i['effects'])}개 / {len(out_items)}개, "
          f"칼바람 전용 수치 적용 {sum(1 for i in out_items if i['modeValues'])}개")
    print(f"  아이템 능력치 줄 해석 실패 {len(unknown_stats)}개: {unknown_stats[:5]}")
    for w in rule_warn:
        print("  [규칙 수치]", w)
    print(f"  자동 추정 능력치 {len(auto_rules)}개: {', '.join(a['name'] for a in out_augs if a['id'] in auto_rules)}")
    print(f"  새 증강 {len(new_augs)}개, 설명 바뀐 증강 {len(changed_augs)}개, 패치 노트 숫자 불일치 {len(mismatch)}건"
          + (" → web/review.md" if report else ""))
    from collections import Counter
    pc = Counter(r["status"] for x in out_augs + out_champs for r in (x.get("patchCheck") or []))
    print(f"  패치 노트 대조: {dict(pc)}")
    print(f"  증강 중 수치 일부 못 채움(?) {with_q}개, 효과 태그 분류 안 됨 {no_tag}개")
    print(f"  모드 목록에 있지만 데이터 없음 {len(missing)}개, 아이콘 실패 {len(failed)}개")
    for u in failed[:5]:
        print("   실패:", u)


if __name__ == "__main__":
    main()
