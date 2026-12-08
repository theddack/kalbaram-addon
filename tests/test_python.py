"""파이썬 쪽 테스트: python -m unittest discover -s tests

패치 노트 대조, 자동 추정·위키 대조, 근거, 기록 이름 가리기, 아이템 세트 저장 보호, 주소 제한.
네트워크·롤 클라이언트·GUI 없이 돈다 (pywebview 가 없으면 가짜 모듈로 대신한다).
"""
import copy
import json
import os
import pathlib
import sys
from pathlib import Path
import tempfile
import time
import types
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
try:
    import webview  # noqa: F401
except Exception:  # CI 처럼 GUI 라이브러리가 없으면 desktop.py 를 불러올 수 있게만
    sys.modules["webview"] = types.ModuleType("webview")

import build_data as B  # noqa: E402
import desktop  # noqa: E402
import lcu  # noqa: E402
from patch_check import check_augment, check_champion, presence, split_line  # noqa: E402

DATA = json.loads((ROOT / "web" / "data.json").read_text(encoding="utf-8"))
CHAMP = {c["id"]: c for c in DATA["champions"]}


class PatchCheck(unittest.TestCase):
    def test_split(self):
        self.assertEqual(split_line("W - 용기 재사용 대기시간: 22~12초 ⇒ 18~12초"), ("W", "용기 재사용 대기시간", "22~12초", "18~12초"))
        self.assertEqual(split_line("기본 지속 효과 - 인내심: 1% ⇒ 2%")[0], "P")
        self.assertIsNone(split_line("삭제 마나 흡수: 삭제"))

    def test_mode_override_applied_when_wiki_is_old(self):
        sw = copy.deepcopy(CHAMP["Swain"])
        sw["aram"]["dmg_taken"] = 1.05
        r = check_champion(sw, ["받는 피해량: 105% ⇒ 100%"])[0]
        self.assertEqual(r["status"], "applied")
        self.assertAlmostEqual(sw["aram"]["dmg_taken"], 1.0)

    def test_mode_override_differ_is_not_applied(self):
        sw = copy.deepcopy(CHAMP["Swain"])
        r = check_champion(sw, ["가하는 피해량: 90% ⇒ 95%"])[0]
        self.assertEqual(r["status"], "differ")
        self.assertEqual(sw["aram"]["dmg_dealt"], CHAMP["Swain"]["aram"]["dmg_dealt"])

    def test_cooldown_list_and_linear_range(self):
        th = copy.deepcopy(CHAMP["Thresh"])
        w = next(s for s in th["spells"] if s["slot"] == "W")
        w["cooldown"] = [21, 20, 19, 18, 17]
        self.assertEqual(check_champion(th, ["W - 어둠의 통로 재사용 대기시간: 21/20/19/18/17초 ⇒ 19/18/17/16/15초"])[0]["status"], "applied")
        self.assertEqual(w["cooldown"], [19, 18, 17, 16, 15])
        ga = copy.deepcopy(CHAMP["Garen"])
        gw = next(s for s in ga["spells"] if s["slot"] == "W")
        gw["cooldown"] = [22, 19.5, 17, 14.5, 12]
        check_champion(ga, ["W - 용기 재사용 대기시간: 22~12초 ⇒ 18~12초"])
        self.assertEqual(gw["cooldown"], [18, 16.5, 15, 13.5, 12])

    def test_current_data_has_valid_checks(self):
        """지금 데이터의 대조 결과가 정해진 값만 쓰는지 (이전 값·불일치는 오류가 아니라 확인 이슈로 간다)"""
        for x in DATA["champions"] + DATA["augments"]:
            for r in x.get("patchCheck") or []:
                self.assertIn(r["status"], ("ok", "applied", "stale", "differ", "unknown"), x["name"])

    def test_augment_unique_datavalue(self):
        spell = {"DataValues": [{"name": "Cooldown", "values": [15.0] * 3}, {"name": "Other", "values": [2.0] * 3}]}
        res, patched = check_augment(spell, "이 효과는 15초의 재사용 대기시간이 적용됩니다.", ["재사용 대기시간: 15초 ⇒ 5초"])
        self.assertEqual(res[0]["status"], "applied")
        self.assertEqual(next(d for d in patched["DataValues"] if d["name"] == "Cooldown")["values"], [5.0] * 3)

    def test_augment_mode_override_also_patched(self):
        # 계산기는 모드별 덮어쓰기 값을 먼저 쓴다 → 거기도 바꿔야 'applied' 가 실제 계산에 들어간다 (2026-10-23 점검)
        from lol_calc import Calc
        spell = {"DataValues": [{"name": "Cooldown", "values": [15.0] * 3}],
                 "DataValuesModeOverride": {"Kiwi": {"SpellDataValues": [{"name": "Cooldown", "values": [15.0] * 3}]}}}
        res, patched = check_augment(spell, "이 효과는 15초의 재사용 대기시간이 적용됩니다.", ["재사용 대기시간: 15초 ⇒ 5초"])
        self.assertEqual(res[0]["status"], "applied")
        self.assertEqual(Calc(patched).value("Cooldown", 1), 5.0)
        self.assertEqual(spell["DataValuesModeOverride"]["Kiwi"]["SpellDataValues"][0]["values"], [15.0] * 3, "원본은 그대로")

    def test_presence_notation(self):
        self.assertEqual(presence({30.0, 90.0, 25.0, 15.0}, "75~225 + 0.6", "90~270 + 0.75 + 0.45", "3초 동안 부착 피해"), "ok")
        self.assertEqual(presence(set(), "", "30/40/50", "", "30~50(레벨 비례)"), "ok")


class RstStrings(unittest.TestCase):
    """26.21(16.21)부터 게임 문자열 테이블의 새 키는 해시로만 들어 있다 (PBE 16.22 에서 확인)"""
    def test_hash_key_fallback(self):
        try:
            import xxhash  # noqa: F401  requirements-data.txt (매일 갱신 CI 에 설치)
        except ImportError:
            self.skipTest("xxhash 없음")
        s = B.RstStrings({"{3c19a691d2}": "리치 두뇌", "{27215d72a6}": "음속 장벽", "old_key": "예전 키"})
        self.assertEqual(s.get("Kiwi_Augment_LichBrain_Name".lower()), "리치 두뇌", "PBE 실제 해시")
        self.assertEqual(s.get("Kiwi_Augment_Sound_Barrier_Name"), "음속 장벽", "하위 38비트 (40비트면 {67215d72a6} 로 틀림)")
        self.assertEqual(s.get("old_key"), "예전 키", "예전처럼 이름 키도")
        self.assertEqual(s.get("없는 키", ""), "")
        self.assertEqual(s.found, {"kiwi_augment_lichbrain_name": "리치 두뇌", "kiwi_augment_sound_barrier_name": "음속 장벽"},
                         "해시로 찾은 것만 남긴다 (aug_audit.js 가 읽는다)")

    def test_no_xxhash_fails_loudly(self):
        # 없으면 새 증강 이름·설명이 비는데도 '완료'로 끝났다 (2026-10-23 맥 로컬 빌드)
        s = B.RstStrings({"old_key": "예전 키"})
        with mock.patch.dict(sys.modules, {"xxhash": None}):
            self.assertEqual(s.get("old_key"), "예전 키", "이름 키는 그대로")
            with self.assertRaises(RuntimeError):
                s.get("Kiwi_Augment_BEES_Name")


class WikiFallback(unittest.TestCase):
    def test_keeps_previous_wiki_values(self):
        prev = {"builtAt": "어제",
                "champions": [{"id": "Syndra", "aram": {"dmg_dealt": 1.05}, "asRatio": 0.6, "stats": {"hp": 1},
                               "modeStats": {"hp": [1, 2], "asCap": 5.0}}],
                "items": [{"id": "3078", "limit": "spellblade"}], "augments": [{"id": "A", "eligible": ["Syndra"]}],
                "disabled": ["꺼진 증강 (위키 기준)"]}
        champs = [{"id": "Syndra", "aram": None, "asRatio": 0.625, "stats": {"hp": 0}, "modeStats": {"hp": [20, 400]}}]
        B.wiki_fallback_champs(prev, champs)
        self.assertEqual(champs[0]["aram"], {"dmg_dealt": 1.05})
        self.assertEqual(champs[0]["asRatio"], 0.625, "공속 계수는 게임 파일 값 그대로")
        self.assertEqual(champs[0]["modeStats"], {"hp": [20, 400], "asCap": 5.0}, "체력은 게임 파일, 공속 상한은 이전 위키 값")
        items, augs, disabled = [{"id": "3078"}], [{"id": "A", "name": "가"}, {"id": "B", "name": "꺼진 증강"}], []
        B.WIKI_FAILED[:] = ["wiki_championdata.lua"]
        try:
            fb = B.wiki_fallback(prev, champs, items, augs, disabled)
        finally:
            B.WIKI_FAILED.clear()
        self.assertEqual(fb["from"], "어제")
        self.assertEqual(items[0]["limit"], "spellblade")
        self.assertEqual(augs[0]["eligible"], ["Syndra"])
        self.assertEqual([a["id"] for a in augs], ["A"], "위키 기준으로 꺼 둔 증강은 그대로 끈다")
        self.assertEqual(disabled, ["꺼진 증강 (위키 기준)"])


class GameFileSources(unittest.TestCase):
    """위키 대신 게임 파일에서 읽는 값 (2026-10-21 위키 502 대응)"""
    def test_mode_hp(self):
        m12 = {"{d9801b7f}": {"mName": "Kiwi_Balance", "mConstants": {
            "MeleeHealthBonus": {"mValue": 20.0}, "MeleeHealthBonusMax": {"mValue": 600.0},
            "RangeHealthBonus": {"mValue": 20.0}, "RangeHealthBonusMax": {"mValue": 400.0}}}}
        self.assertEqual(B.game_mode_hp(m12), {"melee": [20.0, 600.0], "ranged": [20.0, 400.0]})
        self.assertIsNone(B.game_mode_hp({}))

    def test_mode_cooldown_and_as_ratio(self):
        import champion_data as C
        bin_json = {
            "Characters/Garen/Spells/GarenWAbility/GarenW": {"__type": "SpellObject", "mSpell": {
                "cooldownTime": [22.0, 22.0, 19.5, 17.0, 14.5, 12.0, 12.0],
                "{f9c2333e}": {"Kiwi": {"value": [18.0, 18.0, 16.5, 15.0, 13.5, 12.0, 10.5]}}}},
            "Characters/Garen/CharacterRecords/Root": {"__type": "CharacterRecord", "attackSpeedRatioModifiable": {"baseValue": 0.625}}}
        self.assertEqual(C.mode_cooldown(bin_json, "GarenW", 5), [18.0, 16.5, 15.0, 13.5, 12.0], "가렌 W 실제 게임 파일 값")
        self.assertIsNone(C.mode_cooldown(bin_json, "GarenQ", 5))
        self.assertEqual(C.game_as_ratio(bin_json, "Garen"), 0.625)


class ManaRestoreNotDamage(unittest.TestCase):
    """v0.1.93: 마나 회복 수치(유미 E manarestore)가 마법 피해 태그 안에 있어도 피해로 세지 않는다"""
    def test_skip_mana_restore(self):
        import champion_data as C
        self.assertTrue(C.skip_effect("magic", "manarestore", " 회복시킵니다"))
        self.assertTrue(C.skip_effect("magic", "ManaRefund", ""))
        self.assertFalse(C.skip_effect("magic", "totaldamage", "의 마법 피해를 입힙니다"))
        self.assertFalse(C.skip_effect("magic", "maxmanadamage", "의 마법 피해"), "최대 마나 비례 피해는 피해")


class AllyHealShieldTrait(unittest.TestCase):
    """v0.1.93 P3 E2: 아군을 돕는 챔피언의 회복·보호막 특성 = 지원 수치가 나오는 스킬·패시브 수 × 0.4 (최대 1). 예전 1.0 고정 규칙은 없앴다"""
    def test_count_rule(self):
        import build_data as B
        sp = lambda slot, *effects: {"slot": slot, "effects": list(effects)}
        heal = {"kind": "heal", "base": [50, 100], "target": "ally"}
        zero = {"kind": "shield", "base": [0, 0], "target": "ally"}
        lv = {"kind": "heal", "base": [0], "lvl": [35, 100], "target": "allies"}
        own = {"kind": "shield", "base": [300], "target": "self"}
        one = {"spells": [sp("W", {"kind": "shield", "base": [90], "target": "ally"}), sp("Q", {"kind": "magic", "base": [80]})], "passive": {"effects": []}}
        self.assertEqual(B.ally_healshield_trait(one), 0.4, "아군 보호막 스킬 하나")
        self.assertEqual(B.ally_healshield_trait({"spells": [sp("Q", zero)], "passive": {"effects": []}}), 0, "수치 0 은 세지 않음")
        self.assertEqual(B.ally_healshield_trait({"spells": [sp("Q", own), sp("W", own)], "passive": {"effects": []}}), 0, "자기 보호막은 세지 않음 (v0.1.93 P4-A)")
        self.assertEqual(B.ally_healshield_trait({"spells": [sp("Q", {**own, "target": "selfAndAllies"})], "passive": {"effects": []}}), 0.4, "자신과 아군이 함께 받으면 셈")
        self.assertEqual(B.ally_healshield_trait({"spells": [sp("Q", heal), sp("W", heal), sp("R", heal)], "passive": {"effects": [lv]}}), 1.0, "최대 1")
        self.assertEqual(B.ally_healshield_trait({"spells": [sp("W", {"kind": "magic", "base": [80], "ally": {"hits": 1}})], "passive": {"effects": [lv]}}), 0.8,
                         "아군이 넣는 피해(ally) 와 레벨 비례 패시브")
        rule = {"spells": [], "passive": {"effects": []}, "fightStats": {"_effects": [{"src": "W 변덕쟁이", "kind": "allyAS", "base": [0.3]}, {"src": "패시브 영향력", "kind": "allyOnhit", "base": [0]}]}}
        self.assertEqual(B.ally_healshield_trait(rule), 0.8, "규칙 효과는 출처마다, 아군 강화 종류는 수치 없이도 셈")

    def test_ally_support_classification(self):
        """아군 지원 분류도 계산되는 아군 몫으로 (설명에만 '아군'이 있는 챔피언은 빠진다, v0.1.93 P4-A)"""
        d = json.loads((Path(__file__).resolve().parent.parent / "web" / "data.json").read_text(encoding="utf-8"))
        feat = {c["id"]: c.get("features") or [] for c in d["champions"]}
        for cid in ("Soraka", "Lulu", "Janna", "Nunu"):
            self.assertIn("allysupport", feat[cid], cid)
        for cid in ("Nilah", "Lucian", "Hecarim", "Galio", "Kled", "Yorick"):
            self.assertNotIn("allysupport", feat[cid], cid)

    def test_data_has_no_fixed_one(self):
        d = json.loads((Path(__file__).resolve().parent.parent / "web" / "data.json").read_text(encoding="utf-8"))
        lux = next(c for c in d["champions"] if c["id"] == "Lux")
        soraka = next(c for c in d["champions"] if c["id"] == "Soraka")
        self.assertEqual(lux["traits"]["HEALSHIELD"], 0.4)
        self.assertEqual(soraka["traits"]["HEALSHIELD"], 0.8, "Q 는 자기 회복이라 W·R 만 셈 (v0.1.93 P4-A)")


class RemovedAugments(unittest.TestCase):
    def test_removed_carried_within_patch(self):
        prev = {"augments": [{"id": "A", "name": "가"}, {"id": "B", "name": "나", "rarityName": "프리즘"}], "removedAugs": []}
        r = B.removed_augments(prev, [{"id": "A"}], "16.21.1")
        self.assertEqual([x["name"] for x in r], ["나"])
        # 다음 날 같은 패치: 이전 data.json 엔 B 가 이미 없어도 목록을 이어 간다
        r2 = B.removed_augments({"augments": [{"id": "A"}], "removedAugs": r}, [{"id": "A"}], "16.21.1")
        self.assertEqual([x["id"] for x in r2], ["B"])
        # 다음 패치엔 지운다
        self.assertEqual(B.removed_augments({"augments": [{"id": "A"}], "removedAugs": r}, [{"id": "A"}], "16.22.1"), [])


class PatchBehind(unittest.TestCase):
    def test_patch_behind(self):
        self.assertTrue(B.patch_behind("16.21.1", "16.20.8248524+branch.releases-16-20.content.release"))
        self.assertFalse(B.patch_behind("16.21.1", "16.21.8300000+branch.releases-16-21.content.release"))
        self.assertFalse(B.patch_behind("16.21.1", "16.22.8301522+branch.main.content.beta"))

    def test_preview_name_needs_translation(self):
        # 2026-11-04 16.22: PBE 미리 보기 증강 'RISE' 는 한국어 문자열도 영문 그대로라 이름이 영문 id 처럼 나와
        # 데이터 검사에 걸려 자동 갱신이 멈췄다 → 번역 안 된 PBE 증강은 미리 가져오지 않는다
        self.assertFalse(B.preview_name_ok("RISE"))
        self.assertFalse(B.preview_name_ok(""))
        self.assertFalse(B.preview_name_ok("둠"))  # 한 글자 이름은 글자 인식 오인이 잦다
        self.assertTrue(B.preview_name_ok("음속 장벽"))
        self.assertTrue(B.preview_name_ok("Hide on bush"))  # 실제 한국어 이름이 영어인 증강

    def test_one_hit_wonder_rule_reads_game_value(self):
        # 16.22 원 히트 원더: 원본 계산식은 해시 이름({8530cf80} = Calc_AbilityDamagetoAH 75)만 있다 → 가속 1당 0.75%
        rules = json.loads((ROOT / "rules.json").read_text(encoding="utf-8"))
        rules["augments"] = {"OneHitWonder": rules["augments"]["OneHitWonder"]}
        part = lambda n: {"mFormulaParts": [{"mNumber": n, "__type": "NumberCalculationPart"}], "__type": "GameCalculation"}
        spell = {"mSpellCalculations": {"{8530cf80}": part(75.0), "{0fc39473}": part(100.0)}}
        warn = B.resolve_rule_stats(rules, {"OneHitWonder": spell})
        self.assertEqual(warn, [])
        self.assertAlmostEqual(rules["augments"]["OneHitWonder"]["statsResolved"]["HASTEtoDmg"], 0.0075)


class AutoAndWiki(unittest.TestCase):
    def test_auto_stats_conservative(self):
        self.assertEqual(B.auto_stats("치명타 확률이 25% 증가합니다.")[0], {"CRIT": 0.25})
        self.assertEqual(B.auto_stats("기본 공격 시 공격 속도가 30% 증가합니다.")[0], {})  # 조건
        self.assertEqual(B.auto_stats("궁극기 스킬 가속이 30 증가합니다.")[0], {})  # 대상 한정
        self.assertEqual(B.auto_stats("이동 속도가 100% 증가합니다. 피해를 입은 후 6초 동안은 효과가 멈춥니다.")[0], {})

    def test_auto_matches_hand_rules(self):
        R = DATA["rules"]["augments"]
        for a in DATA["augments"]:
            st, _ = B.auto_stats(a["desc"])
            hand = (R.get(a["id"]) or {})
            # 가정(평균 중첩 등)을 근거와 함께 적은 규칙은 설명의 1중첩 값과 일부러 다르다 (26.21 왕관의 무게)
            if st and not hand.get("auto") and not (hand.get("basis") or {}).get("assume"):
                res = hand["statsResolved"]
                for k, v in st.items():
                    # '추가 공격력 %'를 손 규칙은 추가 공격력만(bonusADmult)으로 정확히 적는다 (26.21 묵직한 한 방)
                    key = k if k in res else {"ADmult": "bonusADmult"}.get(k, k)
                    self.assertAlmostEqual(res[key], v, places=3, msg=a["name"])

    def test_wiki_check(self):
        self.assertEqual(B.wiki_check({"AS": 1.0}, "Additionally, you gain {{as|100% '''bonus''' attack speed}}."), {"AS": True})
        self.assertEqual(B.wiki_check({"AS": 0.5}, "you gain {{as|100% bonus attack speed}}"), {"AS": False})


class Basis(unittest.TestCase):
    def test_every_literal_has_basis(self):
        warn = []
        for aid, r in json.loads((ROOT / "rules.json").read_text(encoding="utf-8"))["augments"].items():
            a = next((x for x in DATA["augments"] if x["id"] == aid), None)
            if a and r.get("stats"):
                B.rule_basis(r, DATA["rules"]["augments"][aid].get("statsResolved") or {}, a["desc"], warn, a["name"])
        self.assertEqual(warn, [])


class Logs(unittest.TestCase):
    RAW = {"activePlayer": {"riotId": "나#KR1", "summonerName": "나"},
           "allPlayers": [{"riotId": "나#KR1", "riotIdGameName": "나", "riotIdTagLine": "KR1"},
                          {"riotId": "적#1", "riotIdGameName": "적", "riotIdTagLine": "1"}],
           "events": {"Events": [{"KillerName": "적", "VictimName": "나", "Assisters": ["적"]}]}}

    def test_redact(self):
        out = json.dumps(desktop.redact_names(self.RAW), ensure_ascii=False)
        for n in ("나#", "적#", "KR1", '"나"', '"적"'):
            self.assertNotIn(n, out)
        self.assertIn("플레이어0", out)
        self.assertIn("플레이어1", out)

    def test_prune(self):
        d = pathlib.Path(tempfile.mkdtemp())
        for i in range(35):
            f = d / f"game_{i:02d}.json"
            f.write_text("{}", encoding="utf-8")
            os.utime(f, (time.time() - 100 + i,) * 2)
        desktop.prune_logs(d, 30)
        left = sorted(p.name for p in d.glob("game_*.json"))
        self.assertEqual(len(left), 30)
        self.assertNotIn("game_00.json", left)


class DataSanity(unittest.TestCase):
    def test_big_drop_blocks_refresh(self):
        sys.path.insert(0, str(ROOT / "tools"))
        import data_sanity
        old = {"champions": [{"id": "A", "name": "a"}] * 170, "augments": [{}] * 215, "items": [{}] * 300}
        self.assertEqual(data_sanity.problems(old, old), [])
        self.assertEqual(data_sanity.problems(old, {**old, "augments": [{}] * 210}), [], "패치로 몇 개 빠지는 건 괜찮다")
        self.assertTrue(data_sanity.problems(old, {**old, "augments": [{}] * 100}), "절반으로 줄면 막는다")
        self.assertTrue(data_sanity.problems(old, {**old, "items": []}))

    def test_emptied_fields_block_refresh(self):
        # 개수는 그대로인데 칸이 비면(문자열 해시를 못 찾아 이름이 영문 id) 막는다 (2026-10-23 점검)
        sys.path.insert(0, str(ROOT / "tools"))
        import data_sanity
        aug = {"name": "벌이다!!!", "desc": "설명", "icon": True}
        old = {"champions": [{"id": "A", "name": "a", "damageType": "magic"}] * 10, "augments": [aug] * 100, "items": [{}] * 10}
        self.assertEqual(data_sanity.problems(old, old), [])
        broken = {**old, "augments": [aug] * 80 + [{"name": "BEES", "desc": "", "icon": True}] * 20}
        self.assertEqual(data_sanity.problems(old, broken), ["augments 한글 이름 100% → 80%", "augments 설명 100% → 80%"])
        self.assertEqual(data_sanity.problems(old, {**old, "augments": [aug] * 97 + [{"name": "BEES", "desc": "x", "icon": True}] * 3}), [],
                         "새 증강 몇 개는 괜찮다")
        self.assertTrue(data_sanity.problems(old, {**old, "champions": [{"id": "A", "name": "a"}] * 10}), "피해 유형이 전부 빔")


class LockfileCheck(unittest.TestCase):
    def test_bad_lockfile_rejected(self):
        import tempfile
        from pathlib import Path
        import lcu
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "lockfile"
            for bad in ("L:1:abc:pw:https", "L:1:99999:pw:https", "L:1:2999:pw:ftp"):
                p.write_text(bad, encoding="utf-8")
                with self.assertRaises(ValueError, msg=bad):
                    lcu.Lcu(str(p))
            p.write_text("L:1:2999:pw:https", encoding="utf-8")
            self.assertEqual(lcu.Lcu(str(p)).base, "https://127.0.0.1:2999")


class Lcu(unittest.TestCase):
    def test_clean_item_set(self):
        self.assertEqual(lcu.clean_item_set("222", "x" * 99, [{"type": "a", "items": ["3031"]}])[1], "x" * 60)
        # 롤 상점은 이모지를 '?' 로 그린다 → 빼고 보낸다
        _, _, out = lcu.clean_item_set("222", "t", [{"type": "🎯 기본 빌드 (탱커형)", "items": [1]},
                                                    {"type": "🔥 강철 같은 심장 고르면", "items": [1]}, {"type": "❤️ 변칙", "items": [1]}])
        self.assertEqual([b["type"] for b in out], ["기본 빌드 (탱커형)", "강철 같은 심장 고르면", "변칙"])
        for bad in (("abc", "t", [{"items": [1]}]), ("222", "t", [{"items": ["1;x"]}]), ("222", "t", []),
                    (None, "t", [{"items": [1]}]), ("222", "t", ["x"]), ("222", "t", [{"items": "12"}])):
            with self.assertRaises(ValueError):
                lcu.clean_item_set(*bad)

    def _client(self, get_reply):
        c = lcu.Lcu.__new__(lcu.Lcu)
        c.puts = []
        c.summoner_id = lambda: (123, 456)

        def req(method, path, body=None):
            if method == "GET":
                return get_reply
            c.puts.append(body)
        c.req = req
        return c

    def test_current_champion_from_session_first(self):
        c = lcu.Lcu.__new__(lcu.Lcu)
        replies = {"/lol-champ-select/v1/session": {"localPlayerCellId": 2, "myTeam": [{"cellId": 1, "championId": 39},
                                                                                     {"cellId": 2, "championId": 799}]},
                   "/lol-champ-select/v1/current-champion": 39}  # 대기석에서 바꾼 뒤에도 앞 챔피언으로 남는 경우
        c.req = lambda m, path, body=None: replies[path]
        self.assertEqual(c.current_champion(), 799)
        replies["/lol-champ-select/v1/session"] = {}
        replies["/lol-gameflow/v1/session"] = {}
        self.assertEqual(c.current_champion(), 39)
        # 선택이 끝난 뒤: 그 판 챔피언 목록의 내 챔피언 (current-champion 은 바꾸기 전 챔피언으로 남는다)
        replies["/lol-gameflow/v1/session"] = {"gameData": {"playerChampionSelections": [
            {"puuid": "other", "championId": 101}, {"puuid": "me", "championId": 136}]}}
        replies["/lol-summoner/v1/current-summoner"] = {"puuid": "me"}
        self.assertEqual(c.current_champion(), 136)

    def test_keeps_user_sets_and_backs_up(self):
        c = self._client({"itemSets": [{"uid": "mine", "title": "내 세트"}], "accountId": 456})
        bd = tempfile.mkdtemp()
        c.write_item_set(222, "t", [{"type": "a", "items": [3031]}], backup_dir=bd)
        titles = [s["title"] for s in c.puts[0]["itemSets"]]
        self.assertEqual(titles, ["t", "내 세트"])
        self.assertEqual(len(os.listdir(bd)), 1)

    def test_old_name_sets_replaced(self):
        """저장소 이름을 바꾸기 전(aram-augment-tool-)에 등록한 세트도 우리 것으로 보고 교체"""
        c = self._client({"itemSets": [{"uid": "aram-augment-tool-222", "title": "예전"}, {"uid": "mine", "title": "내 세트"}]})
        c.write_item_set(222, "새", [{"type": "a", "items": [3031]}])
        sets = c.puts[0]["itemSets"]
        self.assertEqual([s["title"] for s in sets], ["새", "내 세트"])
        self.assertTrue(sets[0]["uid"].startswith("kalbaram-addon-"))

    def test_no_write_when_read_fails(self):
        for reply in (None, {}, {"itemSets": None}):
            c = self._client(reply)
            with self.assertRaises(RuntimeError):
                c.write_item_set(222, "t", [{"type": "a", "items": [3031]}])
            self.assertEqual(c.puts, [], "읽기 실패면 저장(PUT) 안 함")


class Settings_stub:
    def get(self, k, default=None):
        return default


class Desktop(unittest.TestCase):
    def test_numpy_single_thread(self):
        # 아이콘 비교가 모든 코어를 잡아 게임이 끊기지 않게: desktop 을 불러오면 계산 라이브러리 스레드는 1개
        src = (ROOT / "desktop.py").read_text(encoding="utf-8")
        self.assertLess(src.index("OPENBLAS_NUM_THREADS"), src.index("import augocr"))
        self.assertEqual(os.environ.get("OPENBLAS_NUM_THREADS"), "1")

    def test_calc_time_counted_once_per_calc(self):
        api = desktop.Api(Settings_stub())
        for seq in (1, 1, 2):
            api.set_overlay({"calcMs": 30 * seq, "calcSeq": seq})
        sm = api.calc_summary()
        self.assertEqual(sm["n"], 2, "같은 계산을 여러 번 보내도 한 번")
        self.assertEqual(sm["max"], 60)
        self.assertIsNone(api.calc_summary(), "부르면 비운다")

    def _flow_api(self):
        """증강 선택 흐름(pickflow)을 재는 Api + 기록 스텁"""
        api = desktop.Api(Settings_stub())
        got = []

        class Rec:
            dir = "g1"

            def event(self, kind, data=None, dedupe=False):
                got.append((kind, data))

        class Reader:
            state = {}
            shop_targets = []
        api._rec, api._reader = Rec(), Reader()
        return api, got, Reader

    def test_pickflow_times_tip_and_item_rec_separately(self):
        """클릭 → 팁 사라짐 → 선택 확정 → 아이템 추천을 따로 잰다 (v0.1.96 P5).
        예전엔 둘이 한 번에 묶여 '팁만 빨리 사라지고 아이템 추천은 그대로 늦는지'를 못 가렸다"""
        api, got, R = self._flow_api()
        card = {"name": "강타자", "label": "추천"}
        buy0 = ["크라켄 학살자", "구인수의 격노검"]
        R.state = {"clicked": False, "pickSeq": 0}
        api.set_overlay({"cards": [card, card, card], "recLog": {"nextBuy": buy0}})
        R.state = {"clicked": True, "pickSeq": 0}            # 카드를 눌렀다
        api.set_overlay({"cards": [card, card, card], "recLog": {"nextBuy": buy0}})
        api.set_overlay({"cards": [None, None, None], "recLog": {"nextBuy": buy0}})  # 팁이 사라졌다
        R.state = {"clicked": True, "pickSeq": 1}            # 고른 증강이 정해졌다
        api.set_overlay({"cards": [None, None, None], "recLog": {"nextBuy": buy0}})
        api.set_overlay({"cards": [None, None, None], "recLog": {"nextBuy": ["몰락한 왕의 검"]}})  # 아이템 추천이 바뀌었다
        flows = [d for k, d in got if k == "pickflow"]
        self.assertEqual(len(flows), 1, got)
        fl = flows[0]
        self.assertIsNotNone(fl["tip"], "팁이 사라진 시각")
        self.assertIsNotNone(fl["pick"], "선택이 확정된 시각")
        self.assertIsNotNone(fl["buy"], "아이템 추천이 간 시각")
        self.assertIsNotNone(fl["lag"], "팁 사라짐 → 아이템 추천 사이")
        self.assertLessEqual(fl["tip"], fl["buy"], "팁이 아이템 추천보다 먼저")
        self.assertEqual(fl["back"], 0, "리롤·선택 실패가 없었다")
        self.assertEqual(fl["nth"], 1)

    def test_pickflow_counts_the_tip_coming_back_on_reroll(self):
        """리롤·선택 실패로 선택 화면이 다시 뜨면 팁이 돌아온 것을 센다 (팁이 영영 사라지지 않았는지)"""
        api, got, R = self._flow_api()
        card = {"name": "강타자", "label": "추천"}
        R.state = {"clicked": False, "pickSeq": 0}
        api.set_overlay({"cards": [card, card, card]})
        R.state = {"clicked": True, "pickSeq": 0}
        api.set_overlay({"cards": [card, card, card]})
        api.set_overlay({"cards": [None, None, None]})       # 팁이 사라졌다
        api.set_overlay({"cards": [card, card, card]})       # 선택이 안 됐다 → 다시 떴다
        api.set_overlay({"cards": [None, None, None]})       # 다시 사라졌다
        api.set_overlay({"cards": [card, card, card]})       # 또 떴다
        self.assertEqual(api._flow["back"], 2, "팁이 두 번 돌아왔다")
        self.assertNotIn("pick", api._flow, "고른 것은 아직 안 정해졌다")

    def test_parse_live_real_game_snapshots(self):
        # 실제 경기 기록(베인 판, 이름 가린 것)이 그대로 읽힌다: 챔피언·레벨·아이템·실제 능력치·적 5명
        folder = ROOT / "tests" / "data" / "games" / "vayne_20261015"
        for f in sorted(folder.glob("live_*s.json")):
            st = desktop.parse_live(json.loads(f.read_text(encoding="utf-8")))
            self.assertEqual(st["champion"], "Vayne", f.name)
            self.assertEqual(len(st["enemies"]), 5, f.name)
            self.assertIn("attackDamage", st["stats"], f.name)
            self.assertIn(st["team"], ("ORDER", "CHAOS"), "내 팀 (점수판 어느 쪽이 적인지)")
        st = desktop.parse_live(json.loads((folder / "live_1202s.json").read_text(encoding="utf-8")))
        self.assertEqual(st["level"], 18)
        self.assertIn("3031", st["items"])  # 무한의 대검

    def test_statcheck_logged_when_build_changes(self):
        api = desktop.Api(Settings_stub())
        got = []

        class Rec:
            dir = "g1"

            def event(self, kind, data=None, dedupe=False):
                got.append((kind, data))
        api._rec = Rec()
        sc = lambda lv, ad: {"level": lv, "items": ["3031"], "augs": [], "rows": {"AD": [100, ad]}}
        for x in (sc(3, 58), sc(3, 61), sc(4, 61)):  # 같은 레벨·아이템에서 실제 값만 흔들리면(버프) 다시 안 남긴다
            api.set_overlay({"statCheck": x})
        checks = [d for k, d in got if k == "statcheck"]
        self.assertEqual([c["level"] for c in checks], [3, 4])

    def test_statcheck_logged_periodically(self):
        """성장 능력치(윤 탈 치명타·극악무도 주문력) 추정을 나중에 되짚어 보려면 '같은 상태에서 두 번 읽은 값'이 필요하다.
        그래서 레벨·아이템·증강이 그대로여도 STATCHECK_EVERY 초마다 한 줄 남긴다 (2026-11-16, 기록은 능력치 숫자뿐이라 개인정보가 없다)"""
        api = desktop.Api(Settings_stub())
        got = []

        class Rec:
            dir = "g1"

            def event(self, kind, data=None, dedupe=False):
                got.append((kind, data))
        api._rec = Rec()
        sc = lambda ad: {"level": 9, "items": ["3031"], "augs": [], "rows": {"AD": [100, ad]}}
        now = [1000.0]
        api._now = lambda: now[0]
        api.set_overlay({"statCheck": sc(100)})
        now[0] += 5
        api.set_overlay({"statCheck": sc(101)})  # 아직 주기 전 → 안 남김
        now[0] += desktop.STATCHECK_EVERY
        api.set_overlay({"statCheck": sc(102)})  # 주기가 지나 한 줄 더
        checks = [d for k, d in got if k == "statcheck"]
        self.assertEqual([c["rows"]["AD"][1] for c in checks], [100, 102])
        self.assertTrue(checks[1].get("periodic"), "주기 기록은 표시해 둔다")

    def test_pickfix_logged_once(self):
        # 화면이 실제 능력치로 고른 증강을 바로잡으면 그 판 기록에 한 번만 남긴다 (매번 보내는 화면 정보에 같이 실려 온다)
        api = desktop.Api(Settings_stub())
        got = []

        class Rec:
            dir = "g1"

            def event(self, kind, data=None, dedupe=False):
                got.append((kind, data))
        api._rec = Rec()
        fix = {"from": "죽음의 춤", "to": "보석 건틀릿", "off": ["CRIT"]}
        for _ in range(3):
            api.set_overlay({"pickFix": fix})
        self.assertEqual([d for k, d in got if k == "pickfix"], [fix])

    def test_live_url_local_only(self):
        old = os.environ.get("ARAM_LIVE_URL")
        try:
            os.environ["ARAM_LIVE_URL"] = "https://evil.example.com/x"
            self.assertEqual(desktop.live_url(), desktop.LIVE_URL_DEFAULT)
            os.environ["ARAM_LIVE_URL"] = "https://127.0.0.1:1234/x"
            self.assertEqual(desktop.live_url(), "https://127.0.0.1:1234/x")
        finally:
            os.environ.pop("ARAM_LIVE_URL", None)
            if old:
                os.environ["ARAM_LIVE_URL"] = old

    def test_api_exposes_only_methods(self):
        api = desktop.Api(desktop.Settings())
        public = [n for n in dir(api) if not n.startswith("_")]
        self.assertTrue(all(callable(getattr(api, n)) for n in public), public)
        self.assertLessEqual(len(public), 24)  # set_board · set_box_pos · card_summary · set_box_detail · set_box_font (2026-10-19~20)

    def test_version_compare(self):
        self.assertGreater(desktop.version_tuple("0.1.10"), desktop.version_tuple("0.1.9"))


class FakeCanvas:
    """overlay.draw 시험용: 글자가 비면 bbox 가 None (Tk 와 같은 동작)"""
    def __init__(self):
        self.items, self.n = {}, 0

    def delete(self, *a):
        if a and all(isinstance(i, int) for i in a):  # 하나만 지우기 (Tk 와 같게)
            for i in a:
                self.items.pop(i, None)
            return
        self.items.clear()

    def create_text(self, x, y, text="", **kw):
        self.n += 1
        self.items[self.n] = (x, y, text)
        return self.n

    def create_rectangle(self, *a, **kw):
        self.n += 1
        self.items[self.n] = a
        self.kw = getattr(self, "kw", {})
        self.kw[self.n] = kw
        return self.n

    def bbox(self, i):
        x, y, text = self.items[i]
        return None if not text else (x - 50, y, x + 50, y + 20)

    def tag_raise(self, *a):
        pass

    def move(self, i, dx, dy):
        v = self.items[i]
        self.items[i] = (v[0] + dx, v[1] + dy, v[2]) if len(v) == 3 else (v[0] + dx, v[1] + dy, v[2] + dx, v[3] + dy)


class Overlay(unittest.TestCase):
    def test_warm_glyphs_covers_card_icons_and_cleans_up(self):
        # 2026-10-24 멜 판: 첫 카드 그리기 4.2초 = 윈도우 Tk 가 이모지를 처음 그릴 때 대체 글꼴 찾기 → 표시 창을 만들 때 미리 그린다
        import overlay, re
        app = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
        labels = re.search(r"const TIER_LABEL = \{(.*?)\};", app, re.S).group(1) + re.search(r"const LINK_LABEL = \{(.*?)\};", app, re.S).group(1)
        icons = set(re.findall(r'\[\s*"([^"]+)",', labels))
        self.assertTrue(icons)
        self.assertEqual({i for i in icons if i not in overlay.WARM_GLYPHS}, set(), "카드 등급·연계 아이콘은 미리 그린다")
        c = FakeCanvas()
        overlay.warm_glyphs(c)
        self.assertEqual(c.items, {}, "미리 그린 글자는 지운다")
        # 2026-10-25 라이즈 판: 게임 창 높이의 글꼴 크기마다, 화면에 나올 한글까지 미리 잰다
        made = []
        c.create_text = lambda x, y, text="", **kw: (made.append((kw["font"], text)), FakeCanvas.create_text(c, x, y, text=text))[1]
        chars = desktop.overlay_chars(ROOT / "web")
        self.assertIn("강", chars)
        self.assertIn("추", chars)
        overlay.warm_glyphs(c, 1575, chars)
        sizes = {f[1] for f, _ in made}
        self.assertIn(-round(overlay.FONT_PX[0] * 1575 / 1080), sizes, "카드 제목 크기")
        self.assertIn(-round(overlay.FONT_PX[2] * 1575 / 1080), sizes, "가장 작게 줄인 이유 크기")
        self.assertTrue(all(chars in t for _, t in made))

    def test_draw_handles_empty_label(self):
        import overlay
        payload = {"cards": [{"icon": "", "label": "", "reason": ""}, None,
                             {"icon": "🔥", "label": "강력 추천", "tier": "S", "reason": "잘 맞아요"}],
                   "hud": ["다음 구매: 무한의 대검", "💰 지금 B.F. 대검 (1300G)"]}
        c = FakeCanvas()
        overlay.draw(c, payload, 1600, 900)  # 예외 없이
        self.assertGreater(len(c.items), 3)

    def test_best_card_edge_and_steady_box(self):
        """1순위 카드는 금색 테두리. 상점 상자는 줄 수가 줄어도 크기가 그대로 (커졌다 작아졌다 = '창이 움직임')"""
        import overlay

        class Lines(FakeCanvas):
            def bbox(self, i):
                x, y, text = self.items[i]
                return None if not text else (x, y, x + 100, y + 20 * (text.count("\n") + 1))

        c = Lines()
        cards = [{"label": "S · 1순위", "tier": "S", "reason": "잘 맞아요", "best": True}, None, {"label": "B", "tier": "B", "reason": "보통"}]
        overlay.draw(c, {"cards": cards}, 1600, 900)
        edges = [kw.get("outline") for kw in c.kw.values()]
        self.assertEqual(edges.count(overlay.BEST_EDGE), 2, edges)  # 1순위 카드의 제목·이유 상자
        boxes = []
        for n in (5, 2):
            overlay.draw(c, {"hud": [f"줄{i}" for i in range(n)], "shop": True}, 1600, 900)
            boxes.append([a for a in c.items.values() if len(a) == 4 and not isinstance(a[2], str)][0])
        self.assertEqual(boxes[0], boxes[1])

    def test_box_lines_readable(self):
        """상자 글자는 이유 글자보다 크게, '다음 구매' 는 한 줄에 하나씩 · 쿨타임 아이콘은 상자 밑으로 (2026-10-19 지적: 글자가 작아 읽기 어렵다)"""
        import overlay
        self.assertEqual(overlay.hud_lines(["다음 구매: 루난의 허리케인(만드는 중) > 무한의 대검", "💰 지금 단검 (250G)", "고른 증강: 취약"]),
                         [("다음 구매", True), ("1. 루난의 허리케인(만드는 중)", False), ("2. 무한의 대검", False),
                          ("💰 지금 단검 (250G)", True), ("고른 증강: 취약", False)])
        self.assertGreater(overlay.HUD_PX, overlay.FONT_PX[1])
        c = FakeCanvas()
        hud = ["다음 구매: " + " > ".join(f"아이템{i}" for i in range(3))] + [f"줄{i}" for i in range(12)]
        import time
        timers = [{"id": "x", "name": "x", "kind": "auto", "period": 10, "base": time.time()}]
        overlay.draw(c, {"hud": hud, "shop": True, "timers": timers}, 1600, 900)
        box = [a for a in c.items.values() if len(a) == 4 and not isinstance(a[2], str)][0]
        self.assertGreaterEqual(c.timer_y, box[3], "쿨타임은 상자 밑에서 시작")

    def test_card_reason_stays_above_reroll(self):
        """이유가 길어도 새로고침 버튼(이름 줄 + CARD_BOTTOM) 위에서 끝난다. 글자 크기는 픽셀(음수)이라 화면 배율을 안 탄다 (2026-10-15 지적)"""
        import overlay

        class FontCanvas(FakeCanvas):
            def __init__(self):
                super().__init__()
                self.fonts = {}

            def create_text(self, x, y, text="", font=None, width=None, **kw):
                i = super().create_text(x, y, text=text)
                self.fonts[i], self.width = font, width or 10 ** 6
                return i

            def itemconfig(self, i, font=None, text=None):
                if font:
                    self.fonts[i] = font
                if text is not None:
                    self.items[i] = (*self.items[i][:2], text)

            def bbox(self, i):
                if i not in self.fonts:
                    return super().bbox(i)
                x, y, text = self.items[i]
                px = -self.fonts[i][1]
                lines = -(-len(text) * px // self.width)  # 글자 폭 ≈ 글자 크기
                return None if not text else (x - 50, y, x + 50, y + int(lines * px * 1.4))

        W, H, name_y = 2520, 1575, 0.4019
        reason = "🛡️ 적 대응 · 취약과 잘 맞아요. 🔄 폭딜형으로 변신 · 스킬 한 바퀴 피해가 늘어요 (360 → 564)."
        card = {"icon": "🔥", "label": "강력 추천 · 1순위", "tier": "S", "reason": reason}
        pos = {"y": name_y + overlay.BELOW_NAME, "bottom": name_y + overlay.CARD_BOTTOM, "xs": [0.29, 0.5, 0.72]}
        c = FontCanvas()
        overlay.draw(c, {"cards": [card] * 3, "pos": pos}, W, H, scale=H / 1080)
        self.assertTrue(all(f[1] < 0 for f in c.fonts.values()), "글자 크기는 픽셀")
        reasons = [i for i, v in c.items.items() if len(v) == 3 and v[2] and reason.startswith(v[2].rstrip("…"))]
        self.assertEqual(len(reasons), 3)
        for i in reasons:
            self.assertLessEqual(c.bbox(i)[3] + 4, int(H * pos["bottom"]))
            self.assertTrue(c.items[i][2].startswith("🛡️ 적 대응"), "앞 문장은 남는다")
        short = {**card, "reason": "잘 맞아요."}
        c = FontCanvas()
        overlay.draw(c, {"cards": [short], "pos": pos}, W, H, scale=H / 1080)
        self.assertIn(("Malgun Gothic" if overlay.IS_WINDOWS else "Apple SD Gothic Neo", -round(overlay.FONT_PX[1] * H / 1080)),
                      c.fonts.values(), "짧으면 줄이지 않는다")
        # 카드 아래 끝(edge)에 바닥을 맞춘다: 짧은 이유는 설명을 덮지 않게 아래로 (2026-10-20 피드백 #18)
        edge = {**pos, "edge": name_y + overlay.CARD_EDGE, "bottom": name_y + overlay.CARD_EDGE}
        c = FontCanvas()
        overlay.draw(c, {"cards": [short], "pos": edge}, W, H, scale=H / 1080)
        texts = [i for i, v in c.items.items() if len(v) == 3 and v[2]]
        low = max(c.bbox(i)[3] for i in texts)
        self.assertEqual(low + 4, int(H * edge["edge"]), "바닥이 카드 아래 끝")
        self.assertGreaterEqual(min(c.items[i][1] for i in texts), int(H * edge["y"]), "이름 밑보다 위로 가지 않는다")

    def test_swap_marker_below_box(self):
        """아이템 칸이 다 찼을 때 바꾸기: 상자가 뜰 때만, 상자 밑에 아이콘 (판다 ✕ → 산다)"""
        import overlay
        sw = {"sell": "3153", "buy": "3036", "sellName": "몰락한 왕의 검", "buyName": "도미닉 경의 인사"}
        payload = {"cards": [None] * 3, "hud": ["다음 구매: 무한의 대검"], "swap": sw}
        self.assertEqual(overlay.layout(payload, 1600, 900), [], "상자가 안 뜨면 바꾸기도 안 뜬다")
        self.assertEqual([k for k, *_ in overlay.layout({**payload, "shop": "dead"}, 1600, 900)], ["hud"], "죽어 있기만 하면 한 줄 요약만")
        shop = {"left": 0.2}
        items = overlay.layout({**payload, "shop": shop}, 1600, 900)
        self.assertEqual([k for k, *_ in items], ["hud", "swap"])

        class C(FakeCanvas):
            images = []

            def tag_lower(self, *a):
                pass
        c = C()
        overlay.draw(c, {**payload, "shop": shop}, 1600, 900, icon_dir=str(ROOT / "web" / "icons" / "augment"))
        swap_rect = [v for v in c.items.values() if len(v) == 4 and v[1] > 900 * overlay.BOX_Y]
        self.assertTrue(swap_rect, "상자 밑에 바꾸기 칸")
        if HAS_IMG:
            img = overlay.swap_image(str(ROOT / "web" / "icons" / "item" / "3153.webp"), str(ROOT / "web" / "icons" / "item" / "3036.webp"), 40)
            self.assertEqual(img.size, (100, 40))
            r, g, b = img.getpixel((20, 20))
            self.assertGreater(r, g, "팔 아이템 가운데는 빨간 ✕")

    def test_queue_not_used_when_not_running(self):
        import overlay
        ov = overlay.Overlay()
        for _ in range(100):
            ov.update({"cards": []})
        self.assertEqual(ov.q.qsize(), 0)
        self.assertEqual(ov.payload, {"cards": []})


class Diag(unittest.TestCase):
    """멈춤 진단 기록: 멈춘 기능과 그때 스레드 위치, 다시 움직임, 게임 화면 표시 상태 변화만 남긴다"""

    def test_stale_recover_and_status(self):
        path = pathlib.Path(tempfile.mkdtemp()) / "diag.log"
        beats = {"a": time.time(), "b": None}
        status = {"v": "게임 창 없음"}
        d = desktop.Diag(path, {"a": (lambda: beats["a"], 10), "b": (lambda: beats["b"], 10)},
                         status=lambda: status["v"])
        d.check()
        d.check()  # 같은 상태는 한 번만
        beats["a"] -= 60  # b 는 아직 안 돈 상태(None) → 멈춤으로 보지 않는다
        d.check()
        d.check()  # 계속 멈춰 있어도 한 번만
        beats["a"] = time.time()
        status["v"] = "표시 중 · 테두리 없음 1920×1080"
        d.check()
        status["v"] = "표시 중 · 테두리 없음 2560×1440"  # 크기만 바뀐 건 남기지 않는다
        d.check()
        log = path.read_text(encoding="utf-8")
        self.assertEqual(log.count("게임 화면 표시:"), 2)
        self.assertEqual(log.count("멈춤: a"), 1)
        self.assertNotIn("멈춤: b", log)
        self.assertIn("다시 움직임: a", log)
        self.assertIn("MainThread", log)  # 멈춘 순간 스레드 위치
        self.assertNotIn(str(pathlib.Path.home()), log)  # 사용자 폴더 경로는 ~ 로


class DataFiles(unittest.TestCase):
    def test_prepare_web_replaces_old_or_broken_data(self):
        d = pathlib.Path(tempfile.mkdtemp())
        bundled = {"version": "16.21.1", "format": 2, "dataVersion": "b"}
        old = {"version": "16.20.1", "format": 2, "dataVersion": "a"}
        newer = {"version": "16.22.1", "format": 2, "dataVersion": "c"}
        (d / "b.json").write_text(json.dumps(bundled), encoding="utf-8")
        for mine, keep in ((old, False), (newer, True), (None, False), ({**newer, "format": 1}, False)):
            p = d / "m.json"
            p.write_text(json.dumps(mine) if mine else '{"version": "16.2', encoding="utf-8")  # None → 반쯤 쓰인 파일
            m, b = desktop.data_patch(p), desktop.data_patch(d / "b.json")
            replace = m is None or (b and (m[0] <= b[0] or m[1] < b[1]))
            self.assertEqual(not replace, keep, mine)

    def test_slim_bundle_and_unpack_icons(self):
        # 2026-10-25 요청: 버전 폴더 6개를 지우니 '파일 24,000개' → 빌드에서 안 쓰는 Tcl/Tk 데이터를 지우고 아이콘은 zip 한 파일로
        sys.path.insert(0, str(ROOT / "tools"))
        import slim_bundle
        d = pathlib.Path(tempfile.mkdtemp())
        internal = d / "build" / "_internal"
        for rel in ("_tcl_data/init.tcl", "_tcl_data/tzdata/Asia/Seoul", "_tcl_data/msgs/ko.msg", "_tcl_data/encoding/cp949.enc",
                    "_tcl_data/encoding/koi8-r.enc", "_tk_data/tk.tcl", "_tk_data/ttk/ttk.tcl", "_tk_data/msgs/ko.msg",
                    "web/icons/augment/A.webp", "web/icons/item/1001.webp", "web/app.js"):
            (internal / rel).parent.mkdir(parents=True, exist_ok=True)
            (internal / rel).write_bytes(b"x" * 10)
        before, after = slim_bundle.slim(d / "build")
        self.assertEqual((before, after), (11, 6))
        left = {p.relative_to(internal).as_posix() for p in internal.rglob("*") if p.is_file()}
        self.assertEqual(left, {"_tcl_data/init.tcl", "_tcl_data/encoding/cp949.enc", "_tk_data/tk.tcl", "_tk_data/ttk/ttk.tcl",
                                "web/icons.zip", "web/app.js"})
        dst = d / "data" / "icons"
        desktop.unpack_icons(internal / "web" / "icons.zip", dst)
        self.assertEqual(sorted(p.relative_to(dst).as_posix() for p in dst.rglob("*") if p.is_file()), ["augment/A.webp", "item/1001.webp"])
        (dst / "item" / "1001.webp").write_bytes(b"new patch icon")  # '데이터 갱신'으로 받은 아이콘(크기 다름)은 앱 것으로 되돌린다
        desktop.unpack_icons(internal / "web" / "icons.zip", dst)
        self.assertEqual((dst / "item" / "1001.webp").read_bytes(), b"x" * 10)

    def test_settings_concurrent_writes(self):
        import threading
        st = desktop.Settings.__new__(desktop.Settings)
        st.path = pathlib.Path(tempfile.mkdtemp()) / "settings.json"
        st.v = {}
        ts = [threading.Thread(target=lambda i=i: [st.set(**{f"k{i}": j}) for j in range(30)]) for i in range(8)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertEqual(len(json.loads(st.path.read_text(encoding="utf-8"))), 8)  # 깨지지 않은 JSON

    def test_data_has_format_and_parts(self):
        self.assertGreaterEqual(DATA.get("format", 0), 2)
        self.assertTrue(DATA["parts"])
        for i in DATA["items"]:
            for c in i.get("from", []):
                self.assertIn(c, DATA["parts"], i["name"])


class DataQuality(unittest.TestCase):
    """매일 갱신이 망가진 데이터를 올리지 않게 (위키를 못 받으면 칼바람 보정이 사라진다 등)"""
    def test_enough_data(self):
        self.assertGreaterEqual(len(DATA["champions"]), 160)
        self.assertGreaterEqual(len(DATA["augments"]), 180)
        self.assertGreaterEqual(sum(1 for c in DATA["champions"] if c.get("aram")), 150, "칼바람 보정(위키)")
        self.assertGreaterEqual(sum(1 for a in DATA["augments"] if a["effects"] or (DATA["rules"]["augments"].get(a["id"]) or {}).get("statsResolved")), 120)

    def test_level_table_offset(self):
        """레벨별 수치 표의 시작 칸 (카타리나 패시브 68~240, 럭스 패시브 20~190 — 위키와 일치)"""
        from lol_calc import Calc
        for cid, calc, want in (("Katarina", "TotalDamage", (68, 240)), ("Lux", "TotalDamage", (20, 190))):
            p = ROOT / ".cache" / "bins" / f"{cid}.bin.json"
            if not p.exists():
                self.skipTest("캐시 없음 (CI)")
            b = json.loads(p.read_text(encoding="utf-8"))
            sp = next(v["mSpell"] for k, v in b.items() if isinstance(v, dict) and "Passive" in k
                      and isinstance(v.get("mSpell"), dict) and calc in (v["mSpell"].get("mSpellCalculations") or {}))
            e, _ = Calc(sp).calc(calc, 1)
            self.assertEqual((round(e.lvl[0]), round(e.lvl[1])), want)


class CalcNames(unittest.TestCase):
    """해시 이름·증강 능력치 코드 (2026-10-20 증강 원본 대조: 설명에 '?' 16개 증강)"""
    def test_hashed_name(self):
        """CommunityDragon 이 이름을 모르는 계산식은 {fnv1a} 로 적는다 (승리를 위한 회전 SpinDamageAmp_Ult = {90a024ae})"""
        from lol_calc import Calc, fnv1a
        self.assertEqual(fnv1a("SpinDamageAmp_Ult"), "{90a024ae}")
        sp = {"DataValues": [{"name": fnv1a("HiddenValue"), "values": [0, 7, 7]}],
              "mSpellCalculations": {"{90a024ae}": {"mFormulaParts": [{"__type": "NumberCalculationPart", "mNumber": 0.5}],
                                                    "mDisplayAsPercent": True}}}
        c = Calc(sp)
        self.assertEqual(c.calc("SpinDamageAmp_Ult", 1)[0].base, 0.5)
        self.assertEqual(c.value("HiddenValue", 1), 7)

    def test_clamp_and_subpart_unit(self):
        """한계(clamp)는 숫자·레벨 비례에 적용한다. StatBySubPart 도 mStat 23 단위 100배 (2026-10-23 점검)"""
        from lol_calc import Calc
        num = lambda n: {"__type": "NumberCalculationPart", "mNumber": n}
        lvl = {"__type": "ByCharLevelInterpolationCalculationPart", "mStartValue": 0.1, "mEndValue": 0.9}
        ap = {"__type": "StatByCoefficientCalculationPart", "mStat": 2, "mCoefficient": 0.01}
        clamp = lambda parts: {"mFormulaParts": [{"__type": "ClampSubPartsCalculationPart", "mFloor": 0.2, "mCeiling": 0.5, "mSubparts": parts}]}
        sub = {"mFormulaParts": [{"__type": "StatBySubPartCalculationPart", "mStat": 23, "mSubpart": num(0.05)}]}
        c = Calc({"mSpellCalculations": {"N": clamp([num(0.9)]), "L": clamp([lvl]), "R": clamp([num(0.1), ap]), "S": sub}})
        self.assertEqual(c.calc("N", 1)[0].base, 0.5)
        self.assertEqual(c.calc("L", 1)[0].lvl, (0.2, 0.5))
        self.assertEqual(c.calc("R", 1)[0].ratios, {"AD": 0.01}, "계수가 섞이면 한계 없이 (원본 9곳 모두 표시용)")
        self.assertAlmostEqual(c.calc("S", 1)[0].ratios["MPENP"], 5.0)

    def test_augment_stat_codes(self):
        """11 스킬 가속 · 22/23 마법 관통력 고정·% (1%당 → 0~1 비율이라 100배) · 34 회복·보호막 효과 (위키 증강 설명과 대조)"""
        from lol_calc import Calc, fmt_expr_ranks
        part = lambda stat, coef: {"__type": "StatByCoefficientCalculationPart", "mStat": stat, "mCoefficient": coef}
        sp = {"mSpellCalculations": {
            "Haste": {"mFormulaParts": [part(11, 0.7)]},
            "Bear": {"mFormulaParts": [part(22, 2), part(23, 5)]},
            "Faith": {"mFormulaParts": [part(34, 750)]},
        }}
        c = Calc(sp)
        self.assertEqual(c.calc("Haste")[0].ratios, {"HASTE": 0.7})
        self.assertEqual(c.calc("Bear")[0].ratios, {"MPEN": 2, "MPENP": 500})
        e = c.calc("Faith")[0]
        self.assertEqual(e.ratios, {"HSP": 750})
        self.assertEqual(fmt_expr_ranks([e]), "회복·보호막 효과 1%당 7.5")  # '75000% 회복·보호막 효과' 로 나왔다

    def test_ranged_mult(self):
        """원거리 배율 (2026-11-12 통합 점검 N1): 숫자·값 이름, 바꿔 쓴 식·참조만 더한 식은 물려받고, 자기 몫이 섞이면 None"""
        from lol_calc import Calc
        num = lambda n: {"__type": "NumberCalculationPart", "mNumber": n}
        sp = {"DataValues": [{"name": "RangedMod", "values": [0.7, 0.7]}],
              "mSpellCalculations": {
                  "Dmg": {"mFormulaParts": [num(100)], "mRangedMultiplier": num(0.5)},
                  "ByDv": {"mFormulaParts": [num(10)], "mRangedMultiplier": {"__type": "NamedDataValueCalculationPart", "mDataValue": "RangedMod"}},
                  "Mod": {"__type": "GameCalculationModified", "mModifiedGameCalculation": "Dmg", "mMultiplier": num(0.2)},
                  "Ref": {"mFormulaParts": [{"mSpellCalculationKey": "Dmg"}]},
                  "Mixed": {"mFormulaParts": [{"mSpellCalculationKey": "Dmg"}, num(5)]},
                  "Plain": {"mFormulaParts": [num(1)]},
              }}
        c = Calc(sp)
        self.assertEqual(c.ranged_mult("Dmg"), 0.5)
        self.assertAlmostEqual(c.ranged_mult("ByDv"), 0.7)
        self.assertEqual(c.ranged_mult("Mod"), 0.5)
        self.assertEqual(c.ranged_mult("Ref"), 0.5)
        self.assertIsNone(c.ranged_mult("Mixed"))
        self.assertIsNone(c.ranged_mult("Plain"))


class Measure(unittest.TestCase):
    EOG = {"mucJwtDto": {"jwt": "eyJsecret.abc"}, "multiUserChatPassword": "eyJsecret.abc", "gameId": 123, "gameLength": 900, "gameMode": "KIWI",
           "localPlayer": {"summonerName": "나", "puuid": "abc", "championId": 222, "level": 18,
                           "stats": {"TOTAL_DAMAGE_DEALT_TO_CHAMPIONS": 30000, "TOTAL_DAMAGE_TAKEN": 24000, "TOTAL_HEAL": 3000}},
           "teams": [{"players": [{"summonerName": "나", "puuid": "abc"}, {"summonerName": "적", "puuid": "x"}]}]}

    def test_redact_and_summary(self):
        red = json.dumps(desktop.redact_eog(self.EOG), ensure_ascii=False)
        for n in ('"나"', '"적"', "abc", "eyJ"):
            self.assertNotIn(n, red)
        d = pathlib.Path(tempfile.mkdtemp())
        (d / "eog_123.json").write_text(red, encoding="utf-8")
        m = desktop.measure_summary(d)
        self.assertEqual(m["games"], 1)
        self.assertEqual(m["perMinute"]["TOTAL_DAMAGE_DEALT_TO_CHAMPIONS"]["avg"], 2000.0)

    def test_watcher_saves_once_after_game(self):
        d = pathlib.Path(tempfile.mkdtemp())
        w = desktop.LcuWatcher(d)
        w.record = True  # 기록 설정을 읽기 전(속성 없음)엔 저장하지 않는다 (2026-10-23)

        class Fake:
            calls = 0

            def phase(self):
                return "EndOfGame"

            def current_champion(self):
                return 0

            def req(self, method, path, body=None):
                Fake.calls += 1
                return Measure.EOG
        w.client = Fake()
        w.poll()
        w.poll()  # 같은 게임은 한 번만 저장
        files = list(d.glob("eog_*.json"))
        self.assertEqual(len(files), 1)
        self.assertNotIn("abc", files[0].read_text(encoding="utf-8"))
        self.assertEqual(desktop.measure_summary(d)["games"], 1)

    def test_record_off_saves_nothing(self):
        # 개선용 기록이 꺼져 있으면 (일반 사용자 기본값) 경기 결과·한 판 기록을 남기지 않는다
        import gamelog
        d = pathlib.Path(tempfile.mkdtemp())
        w = desktop.LcuWatcher(d / "measure")
        rec = gamelog.GameRecorder(d / "games")
        desktop.apply_record(False, rec, None, w)
        w.client = type("C", (), {"req": lambda self, *a, **k: Measure.EOG})()
        w.save_eog()
        rec.start("Bard")
        rec.event("picked", {"picked": "취약"})
        rec.finish()
        self.assertEqual([p.name for p in d.rglob("*")], [])
        desktop.apply_record(True, rec, None, w)
        w.save_eog()
        rec.start("Bard")
        rec.finish()
        self.assertEqual(len(list((d / "measure").glob("eog_*.json"))), 1)
        self.assertEqual(len(list((d / "games").glob("*.zip"))), 1)

    def test_bad_format_ignored(self):
        self.assertIsNone(desktop.eog_summary({"gameId": 1}))
        self.assertIsNone(desktop.eog_summary("x"))


class DataIds(unittest.TestCase):
    def test_ids_safe(self):
        for a in DATA["augments"]:
            self.assertRegex(a["id"], r"^[A-Za-z0-9_]{1,80}$")
        for i in DATA["items"]:
            self.assertRegex(i["id"], r"^\d+$")


if __name__ == "__main__":
    unittest.main()


class AugOcr(unittest.TestCase):
    """증강 선택 화면 읽기: 글자 맞추기·카드 나누기·고른 카드 정하기 (윈도우 없이 확인되는 부분)"""

    def setUp(self):
        import augocr
        self.o = augocr
        names = [a["name"] for a in json.loads((ROOT / "web" / "data.json").read_text(encoding="utf-8"))["augments"]]
        self.m = augocr.Matcher(names)

    def test_match_with_ocr_errors(self):
        self.assertEqual(self.m.match("강 타 자")[0], "강타자")  # 한국어 OCR 은 글자마다 띄우기도 한다
        self.assertEqual(self.m.match("정신 변환")[0], "정신 변환")
        self.assertEqual(self.m.match("정신 변화")[0], "정신 변환")  # 한 글자 틀림
        self.assertIsNone(self.m.match("기본 공격 시 최대 체력의")[0])  # 설명 글자는 안 맞는다

    def test_two_letter_names_are_not_rescued(self):
        """두 글자 이름은 '한 글자 차이' 되살리기에 넣지 않는다 (2026-12-04 v0.1.96 P1).
        넣으면 화면에 흔한 '공격'이 증강 '공포'로 둔갑한다. 베이가 판 '흡수'는 그 칸에서 글자가
        아예 안 뽑힌 경우라 맞추기를 고쳐도 소용없었다 — 그래서 칸별 읽은 글자를 기록에 남기는 쪽으로 갔다"""
        m = self.o.Matcher(["공포", "흡수", "구원", "후원"])
        self.assertEqual(m.match("공포")[0], "공포")      # 제대로 읽히면 그대로
        self.assertIsNone(m.match("공격")[0])            # 한 글자 차이라고 '공포'로 보지 않는다
        self.assertIsNone(m.match("흠수")[0])

    def test_english_name_maps_to_korean(self):
        m = self.o.Matcher([("강타자", "Heavy Hitter"), ("정신 변환", "Mind to Matter"), "눈 폭발"])
        self.assertEqual(m.match("Heavy Hitter")[0], "강타자")
        self.assertEqual(m.match("Mind to Mater")[0], "정신 변환")  # 한 글자 틀려도
        self.assertEqual(m.match("눈 폭발")[0], "눈 폭발")

    def test_words_of_different_height_stay_together(self):
        # 윈도우 가상 PC 실측 단어 상자 (1024x700 창, 이름 줄 y≈322): 높이가 달라도 한 이름으로 묶여야 한다
        m = self.o.Matcher([("눈 폭발", "Snowblast"), ("강타자", "Heavy Hitter"), ("정신 변환", "Mind to Matter")])
        W, H = 1024, 700
        words = [("Snowblast", 220, 313, 88, 18), ("Heavy", 466, 313, 50, 22), ("Hitter", 522, 314, 52, 17),
                 ("Mind", 717, 313, 42, 17), ("to", 765, 316, 16, 14), ("Matter", 787, 313, 58, 17)]
        offers = self.o.find_offers(words, W, H, m)
        self.assertEqual(self.o.slots(offers, W), ["눈 폭발", "강타자", "정신 변환"])

    def test_merged_line_split_into_cards(self):
        W, H = 1920, 1080
        y = int(H * 0.46)
        words = [("점액", 560, y, 60, 30), ("천지", 625, y, 60, 30), ("강타자", 900, y, 90, 30),
                 ("정신", 1250, y, 60, 30), ("변환", 1315, y, 60, 30), ("저항", 1290, y + 40, 40, 20)]
        offers = self.o.find_offers(words, W, H, self.m)
        self.assertEqual(self.o.slots(offers, W), ["점액 천지", "강타자", "정신 변환"])
        # 두 장만 읽혔으면 화면 위치로 칸을 정한다
        two = self.o.find_offers(words[2:], W, H, self.m)
        self.assertEqual(self.o.slots(two, W), [None, "강타자", "정신 변환"])
        # 이름 줄 밖(위쪽 글자)은 무시
        self.assertEqual(self.o.find_offers([(t, x, 50, w, h) for t, x, _, w, h in words], W, H, self.m), [])

    def test_two_cards_on_super_wide_screen(self):
        # 32:9 에선 카드가 가운데(약 0.41·0.5·0.59)에 모여 3등분이면 두 장이 같은 칸이 됐다 (2026-10-23 점검)
        W = 3840
        L, M, R = ("가", 1574, 0), ("나", 1920, 0), ("다", 2266, 0)
        self.assertEqual(self.o.slots([L, R], W), ["가", None, "다"])
        self.assertEqual(self.o.slots([L, M], W), ["가", "나", None])
        self.assertEqual(self.o.slots([M, R], W), [None, "나", "다"])
        self.assertEqual(self.o.slots([R], W), [None, None, "다"])
        self.assertEqual(self.o.slots([M], W), [None, "나", None])

    def test_card_pos_for_overlay(self):
        import overlay
        W, H = 1920, 1080
        offers = [("눈 폭발", 620, 497), ("강타자", 945, 497), ("정신 변환", 1300, 497)]
        pos = self.o.card_pos(offers, W, H)
        self.assertEqual(pos["xs"], [round(620 / W, 4), round(945 / W, 4), round(1300 / W, 4)])
        self.assertAlmostEqual(pos["nameY"], 497 / H, places=3)
        # 두 장만 읽혀도 빈 칸은 간격으로 채운다
        two = self.o.card_pos([offers[0], offers[2]], W, H)
        self.assertAlmostEqual(two["xs"][1], (620 + 1300) / 2 / W, places=3)
        # 게임 화면 표시는 읽은 카드 자리에 붙는다
        items = overlay.layout({"cards": [{"label": "a"}] * 3, "pos": {**overlay.DEFAULT_POS, "xs": pos["xs"],
                                                                          "y": pos["nameY"] + overlay.BELOW_NAME}}, W, H)
        self.assertEqual([x for _, x, _, _ in items], [620, 945, 1300])
        self.assertEqual(items[0][2], int(H * (497 / H + overlay.BELOW_NAME)))

    def test_click_to_card(self):
        pos = {"xs": [0.29, 0.5, 0.72], "nameY": 0.46}
        self.assertEqual(self.o.card_at(pos, 0.51, 0.40), 1)
        self.assertEqual(self.o.card_at(pos, 0.30, 0.60), 0)
        self.assertIsNone(self.o.card_at(pos, 0.5, 0.70), "카드 밑 새로고침 버튼은 고른 게 아니다")
        self.assertIsNone(self.o.card_at(pos, 0.61, 0.40), "카드 사이 빈 곳")

    def test_tracker_offers_then_pick(self):
        t = self.o.Tracker()
        offers = ["치명적 리듬", "영혼 흡수", "화염 낙인"]
        t.click(1)  # 선택 화면 전 클릭은 무시
        t.feed(offers)
        self.assertEqual(t.state["offers"], offers)
        seq = t.state["seq"]
        t.feed(offers)
        self.assertEqual(t.state["seq"], seq)  # 같은 선택지는 다시 안 보낸다
        t.click(1)  # 영혼 흡수 클릭
        t.feed(None)
        self.assertEqual(t.state["pickSeq"], 0)  # 한 번 못 읽은 걸로는 닫힘 아님
        t.feed(None)
        self.assertEqual((t.state["picked"], t.state["pickSeq"], t.state["offers"]), ("영혼 흡수", 1, None))

    def test_click_hides_the_card_tip_without_deciding_the_pick(self):
        """카드를 누르면 게임 화면 카드 팁은 바로 지우라고 알리되, 고른 증강은 기존대로 선택 화면이 닫힌 뒤에 정한다.
        (2026-12-04 15판 측정: 누른 뒤 팁이 사라지기까지 첫 증강 평균 2.4초·최대 10.1초, 그 시간의 대부분이
        '선택 화면이 닫혔나'를 다시 보는 주기를 기다린 것이었다. 클릭만으로 고른 것을 확정하지는 않는다, v0.1.96 P5)"""
        t = self.o.Tracker()
        offers = ["치명적 리듬", "영혼 흡수", "화염 낙인"]
        t.feed(offers)
        self.assertFalse(t.state["clicked"], "선택 화면이 막 떴을 땐 팁을 보여 준다")
        t.click(1)
        self.assertTrue(t.state["clicked"], "누른 그 순간 팁을 지우라고 알린다")
        self.assertEqual((t.state["picked"], t.state["pickSeq"]), (None, 0), "고른 것은 아직 정하지 않는다")
        t.feed(None)
        self.assertEqual(t.state["pickSeq"], 0, "한 번 못 읽은 걸로는 닫힘 아님 (기존 길 그대로)")
        t.feed(None)
        self.assertEqual((t.state["picked"], t.state["pickSeq"]), ("영혼 흡수", 1))
        # 다음 선택 화면에서는 다시 보여 준다
        t.feed(["궁극의 반복", "불여우", "쌍둥이 불꽃"])
        self.assertFalse(t.state["clicked"], "새 선택 화면: 카드 팁을 다시 보여 준다")

    def test_card_tip_comes_back_when_the_pick_did_not_take(self):
        """눌렀는데도 선택 화면이 그대로면 카드 팁을 도로 보여 준다 (빗나간 클릭·인식 실패).
        팁을 지우는 것만 되돌리고 '무엇을 눌렀나'는 그대로 둔다 (v0.1.96 P5)"""
        import time as _t
        t = self.o.Tracker()
        offers = ["치명적 리듬", "영혼 흡수", "화염 낙인"]
        t.feed(offers)
        t.click(1)
        self.assertTrue(t.state["clicked"])
        t.feed(offers)
        self.assertTrue(t.state["clicked"], "바로 다음 화면까지는 지운 채로 (보통은 여기서 닫힌다)")
        t._clicked_at = _t.time() - t.TIP_BACK - 0.1   # TIP_BACK 만큼 지났는데도 화면이 그대로
        t.feed(offers)
        self.assertFalse(t.state["clicked"], "팁을 도로 보여 준다")
        self.assertEqual(t._click, 1, "무엇을 눌렀는지는 그대로 (선택 확정 쪽은 안 건드린다)")
        # 그러고 나서 화면이 닫히면 고른 것은 원래대로 정해진다
        t.feed(None)
        t.feed(None)
        self.assertEqual(t.state["picked"], "영혼 흡수")

    def test_card_tip_comes_back_right_away_on_reroll(self):
        """새로고침을 누르면 아직 고르는 중이니 카드 팁을 바로 되돌린다"""
        t = self.o.Tracker()
        t.feed(["궁극의 반복", "불여우", "쌍둥이 불꽃"])
        t.click(1)
        self.assertTrue(t.state["clicked"])
        t.reroll(2)
        self.assertFalse(t.state["clicked"], "새로고침 = 아직 고르는 중")
        self.assertEqual(t._click, 1, "그 전 클릭은 그대로 (기존 규칙)")

    def test_rerolling_a_slot_drops_an_earlier_click_on_that_same_slot(self):
        """그 칸을 새로고침했다 = 그 칸은 안 골랐다. 앞선 클릭을 지워 새 카드 이름이 고른 증강이 되지 않게 (v0.1.96 P0).

        2026-12-06 스몰더 판: 0번 칸을 눌렀지만 안 골라져 0.9초 뒤 그 칸을 새로고침했는데, 남아 있던 클릭이
        화면이 닫힐 때 0번 칸의 새 이름(축소 엔진)을 고른 증강으로 기록했다. 정답은 전부 다 무너뜨려였다"""
        t = self.o.Tracker()
        t.feed(["광휘의 검 업그레이드", "치명적 리듬", "붐 앤 베이스"])
        t.click(0)
        self.assertEqual(t._click, 0)
        t.reroll(0)
        self.assertIsNone(t._click, "새로고침한 칸을 가리키던 클릭은 지운다")
        t.feed(["축소 엔진", "치명적 리듬", "붐 앤 베이스"])
        t.click(2)  # 그 뒤에 진짜로 고른 카드
        t.feed(None)
        t.feed(None)
        self.assertEqual(t.state["picked"], "붐 앤 베이스", "뒤에 온 진짜 클릭이 쓰인다")

    def test_rerolling_one_slot_keeps_a_click_on_another_slot(self):
        """다른 칸을 가리킨 클릭은 새로고침과 상관없다 — 그대로 둔다 (2026-11-17 파이크 판 규칙을 지킨다)"""
        t = self.o.Tracker()
        t.feed(["불여우", "치명적 리듬", "붐 앤 베이스"])
        t.click(0)
        t.reroll(2)
        self.assertEqual(t._click, 0, "다른 칸 새로고침은 그 클릭을 건드리지 않는다")
        t.feed(["불여우", "치명적 리듬", "대지의 영혼"])
        t.feed(None)
        t.feed(None)
        self.assertEqual(t.state["picked"], "불여우")

    def test_waiting_gets_shorter_after_a_sure_click_without_loosening_the_check(self):
        """확실히 누른 뒤에는 다음 읽기까지 짧게 쉰다. 닫힘 판정 기준(연속 2번 못 읽기)은 그대로다 (v0.1.96 P5)"""
        self.assertLess(self.o.CLICK_FAST, self.o.INTERVAL, "누른 뒤가 평소보다 짧아야 한다")
        self.assertEqual(self.o.Tracker.CLOSE_AFTER, 2, "판정 기준은 안 바뀐다")
        t = self.o.Tracker()
        t.feed(["치명적 리듬", "영혼 흡수", "화염 낙인"])
        t.click(1)
        self.assertTrue(t.state["clicked"], "누른 뒤에는 빠른 주기 조건이 켜진다")
        t.feed(None)
        self.assertIsNone(t.state["picked"], "한 번 못 읽은 것으로는 아직 안 정한다")
        t.feed(None)
        self.assertEqual(t.state["picked"], "영혼 흡수", "두 번 연속 못 읽어야 정한다 — 기준 그대로")

    def test_unsure_click_does_not_hide_the_card_tip(self):
        """카드 자리가 아닌 곳을 눌렀을 때(짐작·새로고침 줄)는 팁을 지우지 않는다 — 아직 고르는 중일 수 있다"""
        t = self.o.Tracker()
        t.feed(["치명적 리듬", "영혼 흡수", "화염 낙인"])
        t.click(2, sure=False)
        self.assertFalse(t.state["clicked"])

    def test_reroll_fill_keeps_click(self):
        """새로고침한 칸 이름이 뒤늦게 읽혀도, 그 전에 다른 칸을 누른 클릭을 잃지 않는다.
        (2026-11-17 파이크 판 9:36: 불여우(1번 칸) 클릭 0.3초 뒤 새로고침한 3번 칸 이름이 읽혀 클릭이 지워졌고,
        카드가 닫힌 뒤의 화면 클릭 때문에 '대지의 영혼'으로 기록됐다. 경기 결과 정답은 불여우)"""
        t = self.o.Tracker()
        t.feed(["궁극의 반복", "불여우", "쌍둥이 불꽃"])
        t.reroll(2)
        t.click(1)                                        # 불여우를 누름
        t.feed(["궁극의 반복", "불여우", "대지의 영혼"])   # 새로고침한 칸 이름이 뒤늦게 읽힘
        self.assertEqual(t.state["offers"], ["궁극의 반복", "불여우", "대지의 영혼"])
        t.click(2)                                        # 카드가 닫힌 뒤 화면 클릭
        t.click(2)
        for _ in range(self.o.Tracker.CLOSE_AFTER):
            t.feed(None)
        self.assertEqual(t.state["picked"], "불여우")

    def test_new_screen_after_reroll_still_resets_click(self):
        """새로고침한 칸 말고 다른 칸까지 바뀌면 다음 선택 화면이라 그 전 클릭은 버린다"""
        t = self.o.Tracker()
        t.feed(["궁극의 반복", "불여우", "쌍둥이 불꽃"])
        t.reroll(2)
        t.click(1)
        t.feed(["도주 계획", "채널 고정", "대지의 영혼"])  # 세 칸이 다 다른 화면
        t.click(0)
        for _ in range(self.o.Tracker.CLOSE_AFTER):
            t.feed(None)
        self.assertEqual(t.state["picked"], "도주 계획")

    def test_hover_partial_names_keep_screen_open(self):
        # v0.1.13 실제 PC: 마우스를 올리자 이름이 잘려 읽혀 닫힘으로 착각 → 그 뒤 클릭을 못 잡았다
        t = self.o.Tracker()
        offers = ["포로 쇄도", None, "지옥불 난사 발동"]
        t.feed(offers)
        for _ in range(5):
            t.feed(None, partial=True)  # '포로' · '난사 발동' 만 보임
        self.assertEqual(t.state["pickSeq"], 0, "잘린 이름이 보이는 동안은 열린 것")
        t.click(2)
        t.feed(None)
        t.feed(None)
        self.assertEqual(t.state["picked"], "지옥불 난사 발동")
        m = self.o.Matcher(["포로 쇄도", "지옥불 난사 발동"])
        self.assertEqual(m.match("포로 쇄도 저항")[0], "포로 쇄도")
        self.assertTrue(m.partial("포로"))
        self.assertFalse(m.partial("이전 공격과 다른 기본 공격 또는 스킬로 적 챔피언에게 피해를 입히면"))

    def test_cut_name_shared_by_two_augments_is_not_guessed(self):
        # 2026-10-17 사미라 판: 설명 창이 가려 '지옥불'만 읽혔는데 지옥불 영혼으로 짐작 → 그 상태에서 누른 카드가 틀린 증강으로
        m = self.o.Matcher(["지옥불 영혼", "지옥불 난사 발동", "미친 과학자", "우르프의 챔피언"])
        self.assertEqual(m.match("지옥불")[0], None)
        self.assertEqual(m.match("지옥불 난사 발동")[0], "지옥불 난사 발동")
        self.assertEqual(m.match("미친 과학")[0], "미친 과학자", "앞부분이 한 증강뿐이면 그대로")
        t = self.o.Tracker()
        full = ["지옥불 난사 발동", "미친 과학자", "우르프의 챔피언"]
        t.feed(full)
        seq = t.state["seq"]
        t.feed([None, None, "우르프의 챔피언"])  # 설명 창이 가린 읽기
        self.assertEqual((t.state["seq"], t.state["offers"]), (seq, full), "가려진 읽기는 같은 선택지")
        t.click(0)
        t.feed([None, None, "우르프의 챔피언"])
        t.feed(None)
        t.feed(None)
        self.assertEqual(t.state["picked"], "지옥불 난사 발동")

    def test_quick_click_between_polls_is_caught(self):
        # 2026-10-25 알리스타 판: 두 번 확인 사이에 눌렀다 뗀 카드 클릭을 놓쳤다 → '지난 확인 뒤 눌림' 비트도 본다
        m = self.o._Mouse.__new__(self.o._Mouse)

        class Pt:
            x, y = 0, 0

        class U:
            states = []

            def GetAsyncKeyState(self, vk):
                return self.states.pop(0)

            def GetCursorPos(self, p):
                p.x, p.y = 100, 200

        m.u, m.down = U(), False
        m.wt = type("W", (), {"POINT": Pt})
        m.ct = type("C", (), {"byref": staticmethod(lambda p: p)})
        U.states = [0x0001, 0, 0x8000, 0x8001, 0]
        self.assertEqual(m.clicked(), (100, 200), "확인 사이에 눌렀다 뗌")
        self.assertIsNone(m.clicked())
        self.assertEqual(m.clicked(), (100, 200), "새로 누름")
        self.assertIsNone(m.clicked(), "누르고 있는 동안은 한 번만")
        self.assertIsNone(m.clicked())

    def test_released_click_keeps_previous_cursor(self):
        # 2026-10-28 바루스 판: 카드를 누르고 바로 마우스를 아래로 내려, 뗀 뒤 확인한 위치(화면 맨 아래)만 남았다
        m = self.o._Mouse.__new__(self.o._Mouse)

        class Pt:
            x, y = 0, 0

        class U:
            states, at = [], []

            def GetAsyncKeyState(self, vk):
                return self.states.pop(0)

            def GetCursorPos(self, p):
                p.x, p.y = self.at.pop(0)

        m.u, m.down = U(), False
        m.wt = type("W", (), {"POINT": Pt})
        m.ct = type("C", (), {"byref": staticmethod(lambda p: p)})
        U.states, U.at = [0, 0x0001, 0x8000], [(500, 400), (480, 1570), (480, 1570)]
        self.assertIsNone(m.clicked())
        self.assertEqual(m.clicked(), (480, 1570, 500, 400), "뗀 클릭: 지금 위치 + 직전 위치")
        m.down = False
        self.assertEqual(m.clicked(), (480, 1570), "누르고 있는 클릭은 지금 위치만")

    def test_replay_judge_separates_shortfall(self):
        """경기 결과 칸은 6개뿐이고 표시용 증강도 한 칸을 쓴다 → 칸이 꽉 찬 판에서 기록에만 있는 증강은
        '감지 실패'가 아니라 '칸 모자람'이다 (gamelog.tidy shortfall 과 같은 기준)."""
        import importlib.util
        spec = importlib.util.spec_from_file_location("aug_replay", ROOT / "tools" / "aug_replay.py")
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        truth = ["헤비", "전부 다 무너뜨려", "조준경 부착", "과충전", "환영 무기"]
        picks = truth + ["스래시"]
        self.assertEqual(m.judge(truth, {"augments": truth})[0], "맞음")
        self.assertEqual(m.judge(picks, {"augments": truth, "slots": 6})[0], "칸 모자람")
        self.assertEqual(m.judge(picks, {"augments": truth, "shortfall": True})[0], "칸 모자람")
        # 칸이 안 찼으면 칸 모자람이 아니다
        self.assertEqual(m.judge(truth + ["스래시"], {"augments": truth, "slots": 5})[0], "다름")
        # 결과에만 있는 것이 있으면 칸 모자람이 아니다
        self.assertEqual(m.judge(["헤비"], {"augments": truth, "slots": 6})[0], "다름")
        # 못 읽은 칸은 따로 알린다
        self.assertIn("못 읽은 칸", m.judge([None] + truth[1:], {"augments": truth})[1])

    def test_first_click_of_the_screen_wins(self):
        """같은 선택 화면에서는 먼저 온 클릭이 고른 카드다 (확실·짐작을 가리지 않는다).

        예전(v0.1.93까지)엔 확실한 클릭을 늘 먼저 썼다. 그 규칙은 2026-10-28 에 들어왔는데,
        그때 '짐작'은 *직전 위치*(덜 믿을 만한 쪽)를 뜻했다. 2026-11-08 에 '직전 위치가 더 믿을 만하다'로
        바꾸면서 확실·짐작의 뜻이 서로 뒤집혔는데 우선순위만 그대로 남아, 나중에 온 클릭이 이기게 됐다.
        실제로 파이크(253초)·케이틀린(431초) 두 판에서 먼저 온 짐작이 정답인데 0.6~1.9초 뒤 클릭에 졌다."""
        offers = ["탭 댄서", "한 발에 두 놈", "신성한 눈덩이"]
        t = self.o.Tracker()
        t.feed(offers)
        t.click(1, sure=False)
        for _ in range(3):
            t.feed(None)
        self.assertEqual(t.state["picked"], "한 발에 두 놈", "짐작한 칸")
        t = self.o.Tracker()
        t.feed(offers)
        t.click(1, sure=False)
        t.click(2)
        for _ in range(3):
            t.feed(None)
        self.assertEqual(t.state["picked"], "한 발에 두 놈", "먼저 온 짐작이 나중 확실보다 앞선다")
        t = self.o.Tracker()
        t.feed(offers)
        t.click(2)
        t.click(1, sure=False)
        for _ in range(3):
            t.feed(None)
        self.assertEqual(t.state["picked"], "신성한 눈덩이", "확실이 먼저 왔으면 확실")
        t = self.o.Tracker()
        t.feed(offers)
        t.click(0, sure=False)
        t.feed(["탭 댄서", "검을 뽑아라", "신성한 눈덩이"])
        for _ in range(3):
            t.feed(None)
        self.assertIsNone(t.state.get("picked"), "새로고침 전 짐작은 버린다")

    def test_rerolled_slot_clicked_before_name_read_keeps_slot(self):
        """2026-11-15 그레이브즈 판 재현: 0번 칸을 새로고침하고 1.6초 만에 그 칸을 눌러 새 이름('검을 뽑아라')을 못 읽었다.
        이름은 못 정하더라도 '어느 칸을 눌렀는지'는 남겨, 화면이 그 칸 이름을 못 읽었다고 알릴 수 있게 한다.
        이름을 지어내지 않는다 (새로고침 전 옛 이름으로 메우면 2026-10-20 신드라 판처럼 한 판 내내 틀린다)."""
        t = self.o.Tracker()
        t.feed(["탭 댄서", "최종 형태", "RISE"])
        t.reroll(0)
        self.assertEqual(t.state["offers"], [None, "최종 형태", "RISE"], "새로고침한 칸은 비운다")
        t.click(0)
        for _ in range(self.o.Tracker.CLOSE_AFTER):
            t.feed(None)
        self.assertIsNone(t.state["picked"], "이름을 모르면 정하지 않는다")
        self.assertEqual(t.state["pickedSlot"], 0, "누른 칸은 남긴다")
        self.assertEqual(t.state["pickedFrom"], [None, "최종 형태", "RISE"])
        # 아무 칸도 안 누르고 닫힌 경우에는 칸이 없다
        t2 = self.o.Tracker()
        t2.feed(["탭 댄서", "최종 형태", "RISE"])
        for _ in range(self.o.Tracker.CLOSE_AFTER + 1):
            t2.feed(None)
        self.assertIsNone(t2.state.get("pickedSlot"))

    def test_pyke_guess_then_world_clicks(self):
        """2026-11-16 파이크 253초 재현: 카드(0번)를 누른 짐작 뒤, 카드가 닫히고 게임 화면을 누른 클릭이 들어온다.
        경기 결과 정답은 0번 칸 '속전속결'이었는데 예전 규칙은 1번 칸 '바다의 영혼'으로 기록했다."""
        t = self.o.Tracker()
        t.feed(["속전속결", "바다의 영혼", "그림자 질주"])
        t.click(0, sure=False)   # 253.0 직전 위치가 카드 밖 → 지금 위치(0번 카드)로 짐작
        t.click(1)               # 253.6
        t.click(2)               # 254.2
        t.click(2)               # 254.4
        for _ in range(self.o.Tracker.CLOSE_AFTER):
            t.feed(None)
        self.assertEqual(t.state["picked"], "속전속결")

    def test_caitlyn_guess_then_later_click(self):
        """2026-11-16 케이틀린 431초 재현: 세 이름을 다 맞게 읽었고, 먼저 온 짐작(1번 '아티스트 보호')이 정답이다.
        1.9초 뒤 2번 칸 클릭이 들어와 예전 규칙은 '순수주의자 - 마법사'로 기록했다 (OCR 오인식이 아니다)."""
        t = self.o.Tracker()
        t.feed(["빙글빙글", "아티스트 보호", "순수주의자 - 마법사"])
        t.click(1, sure=False)
        t.click(2)
        for _ in range(self.o.Tracker.CLOSE_AFTER):
            t.feed(None)
        self.assertEqual(t.state["picked"], "아티스트 보호")

    def test_released_click_off_card_guesses_previous_card(self):
        # 바루스 판: 한 발에 두 놈(가운데)을 누르고 마우스를 화면 맨 아래로 → 직전 위치로 가운데 카드
        a = self.o.Reader.__new__(self.o.Reader)
        a.tracker = self.o.Tracker()
        a.tracker.feed(["탭 댄서", "한 발에 두 놈", "신성한 눈덩이"], {"xs": [0.2868, 0.4997, 0.7125], "nameY": 0.4019})
        got = []
        a._rec = lambda kind, data, **k: got.append(data)
        a._changed = lambda: None
        a._click_at((0, 0, 2520, 1575), (1575, 1573, 1260, 720))
        # 2026-11-08 부터 뗀 클릭의 직전 위치 카드는 짐작이 아니라 확실한 클릭 (아지르·퀸 판, 아래 두 테스트)
        self.assertEqual(got[-1]["slot"], 1)
        self.assertEqual(got[-1]["tap"], [0.5, 0.457], "뗀 클릭은 직전 위치도 기록")
        for _ in range(3):
            a.tracker.feed(None)
        self.assertEqual(a.tracker.state["picked"], "한 발에 두 놈")

    def _click_reader(self, offers, pos):
        a = self.o.Reader.__new__(self.o.Reader)
        a.tracker = self.o.Tracker()
        a.tracker.feed(offers, pos)
        got = []
        a._rec = lambda kind, data, **k: got.append(data)
        a._changed = lambda: None
        return a, got

    def test_released_click_uses_previous_card_over_current_card(self):
        # 2026-11-08 아지르 판: 보석 건틀릿(왼쪽)을 고르고 마우스를 가운데 카드로 옮긴 뒤에 확인돼 '궁극의 각성'으로 기록,
        # 경기 결과는 보석 건틀릿. 기록의 직전 위치(tap 0.279)는 왼쪽 카드였다 (2026-11-01 라이즈 판도 같은 증상)
        a, got = self._click_reader(["보석 건틀릿", "궁극의 각성", "능력치!"], {"xs": [0.2868, 0.5, 0.7247], "nameY": 0.4401})
        r = (0, 0, 2520, 1575)
        a._click_at(r, (round(0.427 * 2520), round(0.575 * 1575), round(0.279 * 2520), round(0.551 * 1575)))
        self.assertEqual(got[-1]["slot"], 0, "뗀 클릭은 직전 위치의 카드")
        for _ in range(3):
            a.tracker.feed(None)
        self.assertEqual(a.tracker.state["picked"], "보석 건틀릿")

    def test_click_after_released_pick_does_not_override(self):
        # 2026-11-08 퀸 판: 부식(왼쪽)을 누르고 뗀 뒤 확인(직전 위치 왼쪽 카드) → 카드가 닫힌 뒤 화면 가운데를 누른 클릭이
        # 확실한 클릭으로 이겨 '확률적 방어'로 기록, 경기 결과는 부식
        a, got = self._click_reader(["부식", "확률적 방어", "채널 고정"], {"xs": [0.2872, 0.5, 0.7125], "nameY": 0.4019})
        r = (0, 0, 2520, 1575)
        a._click_at(r, (round(0.807 * 2520), round(0.804 * 1575), round(0.301 * 2520), round(0.474 * 1575)))
        a._click_at(r, (round(0.423 * 2520), round(0.383 * 1575)))
        for _ in range(3):
            a.tracker.feed(None)
        self.assertEqual(a.tracker.state["picked"], "부식")

    PENTA = {"GoH_PentakillAug_Q": "헤비", "GoH_PentakillAug_W": "파워", "GoH_PentakillAug_E": "스래시",
             "GoH_PentakillAug_R": "둠", "Quest_UltraHydra": "궁극의 히드라"}

    def test_pentakill_blank_card_is_remaining_member(self):
        # 2026-11-08 쉬바나·사미라 판: 마지막 펜타킬 선택 '파워 / 스래시 / ?' — 한 글자 이름 '둠'은 윈도우 글자 인식이 못 읽는다.
        # 같은 묶음(헤비·파워·스래시·둠)에서 보인 두 장과 이미 고른 헤비를 빼면 남는 건 둠 하나
        a = self.o.Reader.__new__(self.o.Reader)
        a.tracker = self.o.Tracker()
        a._id_names = self.PENTA
        a._picked_names = {"궁극의 히드라", "헤비"}
        self.assertEqual(a.set_fill(["파워", "스래시", None]), ["파워", "스래시", "둠"])
        # 남는 게 둘 이상이면 정하지 않는다 (처음 펜타킬 선택에서 한 장을 못 읽은 경우)
        a._picked_names = set()
        self.assertEqual(a.set_fill(["파워", "스래시", None]), ["파워", "스래시", None])
        # 묶음이 아닌 증강이 섞였으면 그대로
        a._picked_names = {"헤비"}
        self.assertEqual(a.set_fill(["파워", "궁극의 히드라", None]), ["파워", "궁극의 히드라", None])
        # 새로고침을 기다리는 칸은 채우지 않는다
        a.tracker._reroll_wait = {2}
        self.assertEqual(a.set_fill(["파워", "스래시", None]), ["파워", "스래시", None])

    def test_matcher_reads_one_letter_name_exactly(self):
        m = self.o.Matcher(["둠", "헤비", "궁극의 히드라"])
        self.assertEqual(m.match("둠"), ("둠", 1.0))
        self.assertEqual(m.match("듬")[0], None, "한 글자는 정확히 같을 때만")

    def test_reader_rests_while_spectating(self):
        a = self.o.Reader.__new__(self.o.Reader)
        a.live_fn = lambda: {"inGame": True, "spectator": True}
        self.assertTrue(a.spectating())
        a.live_fn = lambda: {"inGame": True, "spectator": False}
        self.assertFalse(a.spectating())
        a.live_fn = None
        self.assertFalse(a.spectating())

    def test_released_click_on_used_reroll_is_card(self):
        # 2026-11-10 퀸 판: 2번 칸 새로고침(327.2초) 뒤 새로 뜬 '불을 밝혀'를 눌렀는데, 이미 뗀 클릭의 직전 위치가
        # 새로고침 버튼 자리라 새로고침을 또 누른 것으로 봐서 이름을 지웠다 → 고른 증강 못 정함 (경기 결과는 불을 밝혀).
        # 칸마다 새로고침은 한 번뿐이라 쓴 버튼 자리는 새로고침이 아니다 → 지금 위치 카드로
        pos = {"xs": [0.2872, 0.4993, 0.7125], "nameY": 0.4019}
        a, got = self._click_reader(["아티스트 보호", "대지의 영혼", "속전속결"], pos)
        r = (0, 0, 2520, 1575)
        a._reread_n = a._frag_n = 0
        a._click_at(r, (round(0.514 * 2520), round(0.714 * 1575)))
        a._click_at(r, (round(0.722 * 2520), round(0.704 * 1575)))
        a.tracker.feed(["아티스트 보호", None, "불을 밝혀"], {"xs": [0.2872, 0.4998, 0.7125], "nameY": 0.4019})
        a._click_at(r, (round(0.722 * 2520), round(0.549 * 1575), round(0.684 * 2520), round(0.7 * 1575)))
        self.assertNotIn("reroll", got[-1], "쓴 새로고침 버튼은 새로고침이 아니다")
        self.assertEqual(a.tracker.state["offers"][2], "불을 밝혀")
        a._click_at(r, (round(0.971 * 2520), round(0.768 * 1575)))
        for _ in range(3):
            a.tracker.feed(None)
        self.assertEqual(a.tracker.state["picked"], "불을 밝혀")

    def test_tooltip_title_does_not_move_cards(self):
        # 2026-10-24 빅토르 판: 왕관의 무게 설명 창 제목이 가운데에서 읽혀 선택지·카드 위치가 틀어졌고, 왕관의 무게 클릭이 빈칸으로
        t = self.o.Tracker()
        full = ["극악무도", "부메랑 투척", "왕관의 무게"]
        pos = {"xs": [0.2868, 0.5, 0.7125], "nameY": 0.4019}
        t.feed(full, pos)
        seq = t.state["seq"]
        t.feed(["극악무도", "왕관의 무게", None], {"xs": [0.2806, 0.3819, 0.4833], "nameY": 0.3986})
        self.assertEqual((t.state["seq"], t.state["offers"], t.state["pos"]), (seq, full, pos), "설명 창 읽기는 무시")
        t.click(self.o.card_at(t.state["pos"], 0.718, 0.61))
        t.click(self.o.card_at(t.state["pos"], 0.523, 0.315))  # 설명 창 위를 누른 두 번째 클릭은 무시 (처음 누른 카드)
        t.feed(None)
        t.feed(None)
        self.assertEqual(t.state["picked"], "왕관의 무게")

    def test_tracker_click_then_new_screen_is_a_pick(self):
        # 2026-10-22 하이머딩거 판: 유레카를 누르고 3초 뒤 닫힘 없이 다른 선택 화면이 바로 떴다 → 유레카를 고른 것으로
        t = self.o.Tracker()
        t.feed(["궁극의 각성", "결투의 대가", "유레카"])
        t.click(2)
        t.feed(["가속 추구", "신난다!", "소환술사"])
        self.assertEqual(t.state["picked"], "유레카")
        self.assertEqual(t.state["pickedFrom"], ["궁극의 각성", "결투의 대가", "유레카"])
        self.assertEqual(t.state["offers"], ["가속 추구", "신난다!", "소환술사"])
        # 새 화면에서 고르면 그것도 따로 센다
        n = t.state["pickSeq"]
        t.click(2)
        t.feed(None)
        t.feed(None)
        self.assertEqual(t.state["picked"], "소환술사")
        self.assertEqual(t.state["pickSeq"], n + 1)

    def test_pick_then_next_screen_with_one_unread_name(self):
        # 2026-10-28 바드 판: 죽지 않아를 누르고 1초 뒤 다음 선택 화면이 바로 떴는데 가운데 이름을 못 읽어 고른 것을 잃었다
        t = self.o.Tracker()
        t.feed(["굶주린 속박", "자비의 일격", "죽지 않아"])
        t.click(2)
        t.feed(["최첨단 발명가", None, "광휘의 검 업그레이드"])
        self.assertEqual((t.state["picked"], t.state["pickSeq"]), ("죽지 않아", 1))
        self.assertEqual(t.state["offers"], ["최첨단 발명가", None, "광휘의 검 업그레이드"])
        t.feed(["최첨단 발명가", "축소 엔진", "광휘의 검 업그레이드"])
        self.assertEqual(t.state["pickSeq"], 1, "같은 화면 이름이 채워진 건 또 고른 게 아니다")

    def test_tracker_new_screen_without_click_is_not_a_pick(self):
        # 누르지 않았는데 세 칸이 다 바뀌면(새로고침 3번 등) 고른 것으로 세지 않는다
        t = self.o.Tracker()
        t.feed(["궁극의 각성", "결투의 대가", "유레카"])
        t.feed(["가속 추구", "신난다!", "소환술사"])
        self.assertIsNone(t.state["picked"])
        self.assertEqual(t.state["pickSeq"], 0)

    def test_tracker_first_card_click_is_the_pick(self):
        # 2026-10-17 카이사 판: 광휘의 검 클릭 → 0.6초 뒤 사라지는 옆 카드(빵과 치즈) 클릭 → 빵과 치즈로 알렸다
        t = self.o.Tracker()
        t.feed(["광휘의 검 업그레이드", "빵과 치즈", "마도사의 주스 상자"])
        t.click(0)
        t.click(None)
        t.click(1)
        t.feed(None)
        t.feed(None)
        self.assertEqual(t.state["picked"], "광휘의 검 업그레이드")

    def test_tracker_reroll_resets_click_and_unknown(self):
        t = self.o.Tracker()
        t.feed(["눈 폭발", "강타자", "정신 변환"])
        t.click(1)
        t.feed(["눈 폭발", "탱크 엔진", "정신 변환"])  # 새로고침 → 새 선택지, 앞 클릭 무효
        self.assertEqual(t.state["seq"], 2)
        t.click(None)  # 카드 밖 클릭
        now = [1000.0]
        orig = self.o.time.time
        self.o.time.time = lambda: now[0]
        try:
            t.feed(None)
            t.feed(None)
            self.assertEqual(t.state["pickSeq"], 0, "클릭 없이 닫히면 바로 정하지 않는다 (화면만 내렸을 수 있다)")
            self.assertIsNone(t.state["offers"], "카드 표시는 지운다")
            now[0] += t.REOPEN_WAIT
            t.feed(None)
        finally:
            self.o.time.time = orig
        self.assertEqual(t.state["pickSeq"], 1)
        self.assertIsNone(t.state["picked"])  # 클릭을 못 봤으면 정하지 않는다
        self.assertEqual(t.state["pickedFrom"], ["눈 폭발", "탱크 엔진", "정신 변환"])

    def test_tracker_screen_hidden_then_reopened(self):
        # 2026-10-17 우르곳 판: 첫 선택 화면이 8초 만에 사라졌다 2초 뒤 같은 선택지로 다시 떴다 → '못 정함'을 먼저 알렸다
        t = self.o.Tracker()
        offers = ["강타자", "도주 계획", "불을 밝혀"]
        t.feed(offers)
        t.feed(None)
        t.feed(None)
        t.feed(offers)
        self.assertEqual(t.state["pickSeq"], 0, "같은 선택지가 다시 뜨면 이어서")
        self.assertEqual(t.state["offers"], offers)
        t.click(2)
        t.feed(None)
        t.feed(None)
        self.assertEqual((t.state["picked"], t.state["pickSeq"]), ("불을 밝혀", 1))
        # 다른 선택지(다음 선택 화면)가 뜨면 앞 것은 그때 못 정함으로
        t.feed(["궁극기 봇", "한 발에 두 놈", "열의"])
        t.feed(None)
        t.feed(None)
        t.feed(["검을 뽑아라", "판도라의 상자", "보석 건틀릿"])
        self.assertEqual((t.state["picked"], t.state["pickSeq"], t.state["pickedFrom"]), (None, 2, ["궁극기 봇", "한 발에 두 놈", "열의"]))

    def test_reopened_screen_with_one_unread_name_continues(self):
        # 숨겼다 다시 뜬 같은 선택 화면을 처음에 한 칸 못 읽어도 이어서 본다 (우르곳 판 규칙과 같은 뜻).
        # 예전엔 빈칸 하나를 다른 선택지로 보고 '못 정함'을 먼저 알린 뒤, 실제로 고르면 고른 것이 하나 더 생겼다
        t = self.o.Tracker()
        offers = ["강타자", "도주 계획", "불을 밝혀"]
        t.feed(offers)
        t.feed(None)
        t.feed(None)
        t.feed(["강타자", None, "불을 밝혀"])
        self.assertEqual(t.state["pickSeq"], 0, "같은 선택지가 한 칸 빈 채 다시 떠도 이어서")
        t.feed(offers)
        t.click(2)
        t.feed(None)
        t.feed(None)
        self.assertEqual((t.state["picked"], t.state["pickSeq"]), ("불을 밝혀", 1))

    def test_pick_after_reroll_then_next_screen_with_one_unread_name(self):
        # 새로고침한 칸의 새 이름을 읽기 전에 다른 카드를 누르고 다음 화면이 바로 뜬 경우 (바드 판 규칙 + 새로고침).
        # 새로고침 대기 중인 칸이 다음 화면에서 빈칸으로 읽혀 '새로고침 중'으로 보고 고른 것을 잃었다
        t = self.o.Tracker()
        t.feed(["굶주린 속박", "자비의 일격", "죽지 않아"])
        t.reroll(1)
        t.click(0)
        t.feed(["최첨단 발명가", None, "광휘의 검 업그레이드"])
        self.assertEqual((t.state["picked"], t.state["pickSeq"]), ("굶주린 속박", 1))
        self.assertEqual(t.state["rerolled"], [False, False, False], "다음 화면은 새로고침을 새로")

    def test_clicks_during_read_are_kept(self):
        # 2026-10-18 아우렐리온 솔 판: 글자를 읽는 동안 누른 가운데 카드 클릭이 빠지고, 닫히는 중 누른 오른쪽 카드가 고른 것이 됐다
        # → 클릭은 따로 모아 두었다가 누른 차례대로 넣는다 (먼저 누른 카드 = 고른 증강)
        import collections
        import augocr
        r = augocr.Reader(lambda: None, lambda: [])
        r._rec = lambda *a, **k: None
        r.tracker.feed(["마법 미사일", "환영 무기", "최첨단 발명가"])
        r.tracker.state["pos"] = {"xs": [0.2906, 0.5035, 0.717], "nameY": 0.4019}
        r._clickw = type("W", (), {"clicks": collections.deque([(504, 324), (686, 324)])})()
        r._drain_clicks((0, 0, 1000, 1000))
        r.tracker.feed(None)
        r.tracker.feed(None)
        self.assertEqual(r.tracker.state["picked"], "환영 무기")

    def test_hud_found_names_do_not_feed_the_tie_breaker(self):
        """증강 칸이 스스로 알아낸 이름은 다음 다툼의 기준('아는 것')으로 쓰지 않는다 (v0.1.96 P1 보완).
        쓰면 한 번 잘못 읽은 것이 그대로 굳어, 안전망이어야 할 증강 칸이 오인식을 되먹인다"""
        import augocr
        r = augocr.Reader(lambda: None, lambda: [])
        r._rec = lambda *a, **k: None
        r._after_pick({"pickSeq": 0}, {"pickSeq": 1, "picked": "마법 미사일", "pickedFrom": ["마법 미사일", "환영 무기", "최첨단 발명가"]})
        self.assertIn("마법 미사일", r._clicked_names, "선택 화면에서 고른 것은 기준에 넣는다")
        r._picked_names.add("거인")  # 증강 칸으로 알아낸 이름 (예: 넓혀 찾기·고치기)
        self.assertNotIn("거인", r._clicked_names, "증강 칸이 알아낸 이름은 기준에 안 들어간다")
        # 틀린 클릭이 증강 칸으로 고쳐지면 기준에서도 빠진다
        r._clicked_names.add("핏빛 코발트")
        r._unverified = [{"click": "핏빛 코발트", "from": ["핏빛 코발트", "치명적인 공격"]}]
        r._fix = None
        by = {n: i for i, n in r.id_names().items()}
        if "치명적인 공격" in by and "핏빛 코발트" in by:
            r._settle_unverified([by["치명적인 공격"]])
            self.assertNotIn("핏빛 코발트", r._clicked_names, "고쳐진 틀린 클릭은 기준에서 뺀다")

    def test_pending_augment_level_keeps_reading(self):
        # 2026-10-19 지적: 3번째 증강 선택지 표시가 늦었다. 11레벨에 오르고 20초가 지나면 6초에 한 번만 읽었다
        # → 증강 레벨(7·11·15)에 올랐고 그 증강을 아직 안 골랐으면 계속 서둘러 읽는다. 고르면 그친다
        import augocr
        r = augocr.Reader(lambda: None, lambda: [])
        live = {"inGame": True, "level": 10}
        r.live_fn = lambda: live
        t = 1000.0
        r.urgent(t)
        r._picked_names = {"a", "b"}
        self.assertFalse(r.urgent(t + 100), "증강 레벨이 아니면 평소대로")
        live["level"] = 11
        self.assertTrue(r.urgent(t + 101))
        self.assertTrue(r.urgent(t + 160), "레벨 오르고 20초가 지나도 아직 안 골랐으면")
        r._picked_names.add("c")
        self.assertFalse(r.urgent(t + 161), "고르면 그친다")
        r._picked_names.discard("c")
        self.assertFalse(r.urgent(t + 101 + augocr.PENDING_FOR + 1), "끝내 못 보면 정해진 시간 뒤엔 놓는다")
        live["level"] = 12
        self.assertTrue(r.urgent(t + 2000))
        self.assertFalse(r.urgent(t + 2000 + augocr.FAST_AFTER_LEVEL + 1), "증강 레벨이 아닌 레벨업은 20초만")


class UpdateData(unittest.TestCase):
    """데이터 받기는 별도 프로그램에서 (창이 '응답 없음'이 되지 않게), 진행은 기록 파일로 본다"""

    def test_runs_in_child_and_reports_progress(self):
        d = pathlib.Path(tempfile.mkdtemp())
        orig_user_dir, orig_popen = desktop.user_dir, desktop.subprocess.Popen
        started = []

        class FakeProc:
            returncode = None

            def poll(self):
                return self.returncode

        proc = FakeProc()
        desktop.user_dir = lambda: d
        desktop.subprocess.Popen = lambda cmd, **kw: started.append(cmd) or proc
        try:
            api = desktop.Api(desktop.Settings())
            self.assertTrue(api.update_data()["running"])
            self.assertIn("--update-data", started[0])
            self.assertTrue(api.update_data()["running"])
            self.assertEqual(len(started), 1, "받는 중에 다시 눌러도 한 번만")
            (d / "logs" / "update.log").write_text("패치 버전: 16.20\n  [건너뜀] x\n아이콘 512개 받는 중...\n", encoding="utf-8")
            st = api.update_status()
            self.assertEqual((st["running"], st["step"]), (True, "아이콘 512개 받는 중"))
            proc.returncode = 0
            self.assertEqual(api.update_status()["ok"], True)
        finally:
            desktop.user_dir, desktop.subprocess.Popen = orig_user_dir, orig_popen


class DataFolder(unittest.TestCase):
    """윈도우 데이터 폴더는 프로그램 폴더 안 data (예전 %APPDATA%\\AramAugment 는 옮기고 지운다)"""

    def test_move_old_data(self):
        old, new = pathlib.Path(tempfile.mkdtemp()) / "AramAugment", pathlib.Path(tempfile.mkdtemp()) / "data"
        (old / "logs").mkdir(parents=True)
        (old / "logs" / "game_1.json").write_text("old", encoding="utf-8")
        (old / "logs" / "diag.log").write_text("old", encoding="utf-8")
        (old / "settings.json").write_text('{"on_top": true}', encoding="utf-8")
        (old / "web").mkdir()
        (old / "web" / "data.json").write_text("{}", encoding="utf-8")
        (new / "logs").mkdir(parents=True)
        (new / "logs" / "diag.log").write_text("new", encoding="utf-8")
        desktop.move_old_data(old, new)
        self.assertFalse(old.exists(), "예전 폴더는 지운다")
        self.assertEqual((new / "settings.json").read_text(encoding="utf-8"), '{"on_top": true}')
        self.assertEqual((new / "logs" / "game_1.json").read_text(encoding="utf-8"), "old")
        self.assertEqual((new / "logs" / "diag.log").read_text(encoding="utf-8"), "new", "새 위치에 있는 건 덮어쓰지 않는다")
        self.assertTrue((new / "web" / "data.json").exists())


class LiveEnemies(unittest.TestCase):
    def test_enemies_from_other_team(self):
        raw = json.loads((ROOT / "tests" / "data" / "live_missfortune_4s.json").read_text(encoding="utf-8"))
        st = desktop.parse_live(raw)
        self.assertEqual(st["champion"], "MissFortune")
        self.assertEqual(sorted(st["enemies"]), ["Chogath", "Jax", "Lissandra", "Nidalee", "Velkoz"])  # 내 팀(CHAOS)이 아닌 ORDER

    def test_ally_builds_exclude_me(self):
        """F11: 아군이 산 아이템·레벨·보이는 증강도 넘긴다. 나는 빠진다 (내 피해를 아군 몫으로 두 번 세지 않게)"""
        raw = json.loads((ROOT / "tests" / "data" / "live_missfortune_4s.json").read_text(encoding="utf-8"))
        st = desktop.parse_live(raw)
        ids = [b["champion"] for b in st["allyBuilds"]]
        self.assertNotIn("MissFortune", ids, "내가 아군 목록에 들어가면 안 된다")
        self.assertEqual(sorted(ids), sorted(c for c in st["allies"] if c != "MissFortune"))
        for b in st["allyBuilds"]:
            self.assertIn("level", b)
            self.assertIsInstance(b["items"], list)
            self.assertIsInstance(b["augments"], list)

    def test_ally_builds_empty_without_team(self):
        """아군 정보가 없는 데이터(관전·혼자)에서도 빈 목록이면 된다 (지어내지 않는다)"""
        st = desktop.parse_live(self.SPECTATE)
        self.assertEqual(st["allyBuilds"], [])

    SPECTATE = {"activePlayer": {"error": "Spectator mode doesn't currently support this feature"},
                "allPlayers": [{"rawChampionName": "game_character_displayname_Ahri", "team": "ORDER"},
                               {"rawChampionName": "game_character_displayname_Braum", "team": "CHAOS"}],
                "gameData": {"gameMode": "KIWI", "gameTime": 7.5}}

    def test_spectator_mode(self):
        # 2026-11-09 아리 판 직후: 관전·리플레이를 한 판으로 보고 19분 동안 증강 인식·기록을 돌렸다 (챔피언 unknown)
        st = desktop.parse_live(self.SPECTATE)
        self.assertTrue(st["spectator"])
        self.assertIsNone(st["champion"])
        raw = json.loads((ROOT / "tests" / "data" / "live_missfortune_4s.json").read_text(encoding="utf-8"))
        self.assertFalse(desktop.parse_live(raw)["spectator"])

    def test_spectator_does_not_start_game_record(self):
        w = desktop.LiveWatcher.__new__(desktop.LiveWatcher)
        w._game_key, w._last_snap, w.record = None, 0, True
        w.log_dir = pathlib.Path(tempfile.mkdtemp()) / "logs"
        started = []
        w.on_new_game = started.append
        w.snapshot(self.SPECTATE, desktop.parse_live(self.SPECTATE))
        self.assertEqual(started, [], "관전은 새 판으로 시작하지 않는다")
        self.assertFalse(w.log_dir.exists(), "게임 정보 기록도 남기지 않는다")

    def test_champion_with_character_name_format(self):
        # 2026-11-01 세라핀 판: 세라핀만 rawChampionName 이 'Character_Seraphine_Name' 이라 내 챔피언을 못 알아봤다
        raw = json.loads((ROOT / "tests" / "data" / "live_missfortune_4s.json").read_text(encoding="utf-8"))
        me = raw["activePlayer"].get("riotId") or raw["activePlayer"].get("summonerName")
        mine = next(p for p in raw["allPlayers"] if me in (p.get("riotId"), p.get("summonerName")))
        mine["rawChampionName"] = "Character_Seraphine_Name"
        foe = next(p for p in raw["allPlayers"] if p.get("team") != mine.get("team"))
        foe["rawChampionName"] = "Character_Seraphine_Name"
        st = desktop.parse_live(raw)
        self.assertEqual(st["champion"], "Seraphine")
        self.assertIn("Seraphine", st["enemies"])

    def test_enemy_builds(self):
        # 적이 산 아이템·레벨 (Tab 점수판 정보): 적 수만큼, 챔피언 순서 그대로
        raw = json.loads((ROOT / "tests" / "data" / "live_missfortune_4s.json").read_text(encoding="utf-8"))
        foe = next(p for p in raw["allPlayers"] if p.get("team") == "ORDER")
        foe["items"] = [{"itemID": 3075}, {"itemID": 3047}]
        st = desktop.parse_live(raw)
        self.assertEqual([b["champion"] for b in st["enemyBuilds"]], st["enemies"])
        b = next(b for b in st["enemyBuilds"] if b["items"])
        self.assertEqual(b["items"], ["3075", "3047"])
        self.assertIn("level", b)

    def test_enemy_spell_augments(self):
        # 소환사 주문을 주는 증강은 공식 데이터에 보인다 (2026-10-15 베인 판 실제 값)
        raw = json.loads((ROOT / "tests" / "data" / "live_missfortune_4s.json").read_text(encoding="utf-8"))
        foes = [p for p in raw["allPlayers"] if p.get("team") == "ORDER"]
        foes[0]["summonerSpells"] = {"summonerSpellOne": {"displayName": "급속 성장", "rawDisplayName": "GeneratedTip_Spell_Augment_GrowthSpurt_DisplayName"},
                                     "summonerSpellTwo": {"displayName": "점멸", "rawDisplayName": "GeneratedTip_SummonerSpell_Augment_ARAM_FlashySpell_DisplayName"}}
        foes[1]["summonerSpells"] = {"summonerSpellOne": {"displayName": "점멸", "rawDisplayName": "GeneratedTip_SummonerSpell_SummonerFlash_DisplayName"}}
        st = desktop.parse_live(raw)
        got = {b["champion"]: b["augments"] for b in st["enemyBuilds"]}
        self.assertIn(["GrowthSpurt", "ARAM_FlashySpell"], got.values())
        self.assertEqual(sum(1 for v in got.values() if v), 1, "보통 주문은 증강이 아님")



try:
    import numpy  # noqa: F401
    import PIL  # noqa: F401
    HAS_IMG = True
except ImportError:
    HAS_IMG = False


@unittest.skipUnless(HAS_IMG, "numpy·Pillow 없음 (윈도우 빌드에만 들어감)")
class HudIcons(unittest.TestCase):
    """증강 칸 아이콘 읽기: 실제 게임 화면(2026-10-14 나피리 판)에서 고른 증강을 찾는다"""

    @classmethod
    def setUpClass(cls):
        import hudicons
        cls.h = hudicons
        cls.names = {a["id"]: a["name"] for a in json.loads((ROOT / "web" / "data.json").read_text(encoding="utf-8"))["augments"]}
        cls.tpl = hudicons.Templates(str(ROOT / "web" / "icons" / "augment"), cls.names)

    def test_misses_tell_why_nothing_was_found(self):
        """못 찾았을 때 '가장 닮았던 것'을 돌려준다 (v0.1.96 P1 로그).
        14판에서 증강 칸 확인이 한 번도 안 됐는데 기록에 아무것도 안 남아 까닭을 가릴 수 없었다"""
        import numpy as np
        rgb = np.full((200, 400, 3), 30, dtype=np.uint8)  # 아무것도 없는 화면
        miss = []
        hits = self.h.find_icons(self.tpl, rgb, 48, misses=miss)
        self.assertEqual(hits, [])
        for m in miss:  # (증강 묶음, 점수, 2등과의 차)
            self.assertEqual(len(m), 3)
            self.assertLessEqual(m[1], 1.0)

    def test_placeholder_icons_are_left_out(self):
        """받아 두지 못해 자리표시 덩어리가 들어간 아이콘은 비교 대상에서 뺀다 (v0.1.96 P1).
        세 장이 27개 증강을 덮고 있었고, 게임 칸 그림과 닮지 않았는데 배경과는 0.86~0.87 로 닮아
        크기 고르기를 가로채고 엉뚱한 증강을 확인으로 올렸다"""
        import os
        d = ROOT / "web" / "icons" / "augment"
        self.assertTrue(self.tpl.skipped, "자리표시 아이콘을 하나도 못 걸렀어요")
        for aid in self.tpl.skipped:
            path = next(str(d / f"{aid}{e}") for e in (".webp", ".png") if (d / f"{aid}{e}").exists())
            self.assertLess(os.path.getsize(path), self.h.BLANK_BYTES)
        kept = {a for g in self.tpl.groups for a in g}
        self.assertFalse(kept & set(self.tpl.skipped), "뺀 아이콘이 묶음에 남았어요")
        self.assertGreater(len(kept), 150, "멀쩡한 아이콘까지 빠졌어요")

    def test_position_is_refined_when_size_is_off(self):
        """물어본 크기가 몇 % 엇나가도 자리를 1~2픽셀 안으로 다듬는다 (v0.1.96 P1).
        성긴 격자(위치 크기/24 · 크기 7%)로만 보면 엇나간 채로 끝나 점수가 깎였다 —
        저장된 화면에서 코그모 0.832·자헨 0.866 으로 문턱(0.90)을 못 넘던 까닭"""
        import numpy as np
        from PIL import Image
        by = {n: i for i, n in self.names.items()}
        ic = Image.open(ROOT / "web" / "icons" / "augment" / f"{by['골드 강탈']}.webp").convert("RGBA")
        rng = np.random.default_rng(7)
        im = Image.fromarray(rng.integers(20, 60, (260, 420, 3)).astype(np.uint8))
        flat = Image.new("RGBA", (61, 61), (0, 0, 0, 255))
        flat.alpha_composite(ic.resize((61, 61), Image.BILINEAR))
        im.paste(flat.convert("RGB"), (117, 79))
        hits = self.h.find_icons(self.tpl, np.asarray(im), 64)  # 참값보다 5% 큰 크기로 물어본다
        self.assertEqual([self.names[a] for a in hits[0][0]], ["골드 강탈"])
        self.assertLess(abs(hits[0][2] - 117), 2.5)
        self.assertLess(abs(hits[0][3] - 79), 2.5)

    def test_grid_line_tells_the_stats_panel_from_the_augment_grid(self):
        """증강 칸 자리에 능력치 창이 떠 있으면 찾기를 건너뛴다 (v0.1.96 P2).
        저장된 화면 15장 중 12장이 이 경우였고, 그 12장에서 13가지 크기를 다 훑느라 1.3초씩 그냥 썼다"""
        import numpy as np
        g = self.h
        H, box = 1000, (0.12, 0.70, 0.75, 1.0)
        w, h = int(1600 * (box[2] - box[0])), int(H * (box[3] - box[1]))
        x0, x1 = int((g.PANEL[0] - box[0]) * 1600), int((g.PANEL[2] - box[0]) * 1600)
        y0, y1 = int((g.PANEL[1] - box[1]) * H), int((g.PANEL[3] - box[1]) * H)
        rng = np.random.default_rng(7)
        # 격자: 고르게 결이 있는 어두운 판에 가운데 가로 칸선 하나
        grid = (20 + rng.integers(0, 25, (h, w, 3))).astype(np.uint8)
        grid[(y0 + y1) // 2:(y0 + y1) // 2 + 2, x0:x1] = 210
        # 능력치 창: 같은 판에 글자처럼 밝은 조각이 들쭉날쭉 (가운데에 쏠린 줄이 없다)
        stats = (40 + rng.integers(0, 25, (h, w, 3))).astype(np.uint8)
        tw = (x1 - x0) // 8  # 글자는 줄 전체가 아니라 짧은 토막이다 (숫자 두세 자)
        for yy in (y0 + 5, y0 + 19, y0 + 31, y0 + 44, y0 + 58, y1 - 34, y1 - 19, y1 - 7):
            for xx in (x0 + 6, x0 + (x1 - x0) // 2):
                stats[yy:yy + 4, xx:xx + tw] = rng.integers(150, 230)
        self.assertGreater(g.grid_line(np, grid, H, box), g.GRID_LINE, "칸선이 보이면 찾는다")
        self.assertLess(g.grid_line(np, stats, H, box), g.GRID_LINE, "능력치 창이면 건너뛴다")
        narrow = grid[:, : int(w * (0.25 - 0.12) / (box[2] - box[0]))]  # 격자 자리가 다 안 들어오는 그림이면 재지 않는다
        self.assertEqual(g.grid_line(np, narrow, H, (0.12, 0.70, 0.25, 1.0)), 0.0)

    def test_real_hud_capture(self):
        import numpy as np
        from PIL import Image
        img = np.asarray(Image.open(ROOT / "tests" / "data" / "hud_naafiri_goldrend_endlesshunt.png").convert("RGB"))
        r = self.h.HudReader(self.tpl)
        r.scan(img, 1359)
        groups = r.scan(img, 1359)
        named = [sorted(self.names[i] for i in g) for g in groups]
        self.assertEqual(named, [["골드 강탈"], ["돌진", "앙파상"]])
        import augocr
        ids, unsure = augocr.resolve_groups(groups, self.names, {"방출 역장", "초월 의식", "앙파상", "골드 강탈"})
        self.assertEqual([self.names[i] for i in ids], ["골드 강탈", "앙파상"], "같은 그림 묶음은 선택지에 떴던 이름으로")
        self.assertEqual(unsure, [])
        ids, unsure = augocr.resolve_groups(groups, self.names, set())
        self.assertEqual(unsure, [["돌진", "앙파상"]], "선택지를 못 봤으면 못 정함")

    def test_known_pick_wins_a_near_tie(self):
        """칸에서 엎치락뒤치락하는 그림은, 이미 확인한 증강 쪽을 쓴다 (v0.1.96 P1).
        2026-11-29 볼리베어 판: 증강 칸에 '장갑 충격'이 떠 있는데 '거인'(원본끼리 0.9603)이 더 높게 나와
        고르지도 않은 거인을 '고른 증강'으로 올렸고, 그 뒤 14개 대조 칸에서 체력이 947~1,227 과대 계산됐다"""
        import numpy as np
        from PIL import Image
        by = {n: i for i, n in self.names.items()}
        tpl = self.h.Templates(str(ROOT / "web" / "icons" / "augment"),
                               {by["거인"]: "거인", by["장갑 충격"]: "장갑 충격", by["미친 과학자"]: "미친 과학자"})
        self.assertEqual(len(tpl.groups), 3, "셋은 서로 다른 묶음이어야 이 시험이 뜻이 있다")
        ic = Image.open(ROOT / "web" / "icons" / "augment" / f"{by['장갑 충격']}.webp").convert("RGBA")
        rng = np.random.default_rng(3)
        im = Image.fromarray(rng.integers(18, 50, (200, 360, 3)).astype(np.uint8))
        flat = Image.new("RGBA", (60, 60), (0, 0, 0, 255))
        flat.alpha_composite(ic.resize((60, 60), Image.BILINEAR))
        im.paste(flat.convert("RGB"), (90, 70))
        alts = {}
        hits = self.h.find_icons(tpl, np.asarray(im), 60, alts=alts)
        self.assertTrue(hits)
        self.assertIn(hits[0][0], alts, "1등 옆에서 다툰 그림을 같이 돌려줘야 한다")
        r = self.h.HudReader(tpl)
        r.size = 0.06
        r.scan(np.asarray(im), 1000, (0, 0), {by["장갑 충격"]})
        got = r.scan(np.asarray(im), 1000, (0, 0), {by["장갑 충격"]})
        self.assertEqual([[self.names[a] for a in g] for g in got], [["장갑 충격"]])

    def test_tier_icons_grouped(self):
        # 2026-10-24 코르키 판: 상급 조준경 부착을 골랐는데 증강 칸에서 '조준경 부착'(흑백 0.989)으로 읽어 계산이 바뀌었다.
        # 칸에서 구별 안 되는 그림은 한 묶음 → 선택지에 둘 다 떴으면(글자를 덜 읽음) 클릭으로 고른 것으로
        by = {n: i for i, n in self.names.items()}
        g = next(g for g in self.tpl.groups if by["상급 조준경 부착"] in g)
        self.assertIn(by["조준경 부착"], g)
        import augocr
        offered = {"조준경 부착", "상급 조준경 부착", "되풀이"}
        ids, unsure = augocr.resolve_groups([g], self.names, offered)
        self.assertEqual((ids, len(unsure)), ([], 1), "클릭을 모르면 못 정함")
        ids, unsure = augocr.resolve_groups([g], self.names, offered, picked={"양손잡이", "상급 조준경 부착"})
        self.assertEqual([self.names[i] for i in ids], ["상급 조준경 부착"])
        self.assertEqual(unsure, [])

    def test_board_layout_rows(self):
        # 점수판 줄: 게임 창 높이 기준 첫 줄 28.7% · 간격 7.05% (2026-10-19 1680x1050 스크린샷 · 2520x1575 기록)
        h = self.h
        self.assertEqual([h.board_row(y, 1050) for y in (322, 357, 400, 470, 545, 620, 652)], [0, 0, 1, 2, 3, 4, 4])
        self.assertIsNone(h.board_row(280, 1050))
        self.assertIsNone(h.board_row(700, 1050))
        (s1, l), (s2, r) = h.board_bands(1680, 1050)
        self.assertEqual((s1, s2), ("ally", "enemy"))
        self.assertTrue(l[0] <= 185 and l[2] >= 305 and r[0] <= 1410 and r[2] >= 1540, (l, r))  # 양옆 패널이 들어간다

    def test_board_real_panels(self):
        # 실제 Tab 점수판 양옆 패널 (2026-10-24 스몰더 판 14:21, 1680x1050, 이름 없는 부분만). 적 = 오른쪽 패널 줄 순서대로.
        # 정답(전적): 스몰더 파워·벌이다!!!·지옥의 전도체·취약·핏빛 코발트(컬러 그림) / 진 헤비·바늘에 실 끼우기·한 발에 두 놈·마법 미사일·보석 팔찌
        # 베이가 헤비·노련한 저격수·보석 건틀릿·전환: 프리즘(컬러)·고반동. 적 1·2번째 줄은 오른쪽 위 퀘스트 창이 가린다.
        # 예전(패널 전체에서 후보 몇 자리만 찾기)엔 이 그림에서 6칸만 찾았다 → 정해진 칸 격자
        import numpy as np
        from PIL import Image
        h = 1050
        bands = []
        for side, (x0, y0, x1, y1) in self.h.board_bands(1680, h):
            bands.append((side, np.asarray(Image.open(ROOT / "tests" / "data" / f"board_{side}.png").convert("RGB")), (x0, y0)))
        br = self.h.BoardReader(self.tpl)
        enemies = ["Nocturne", "Teemo", "Jhin", "Tryndamere", "Veigar"]
        br.scan(bands, h, enemies)
        got = br.scan(bands, h, enemies)
        named = {c: [sorted(self.names[a] for a in g) for g in v] for c, v in got.items()}
        self.assertIn(["노련한 저격수"], named.get("Veigar", []))
        self.assertIn(["보석 건틀릿"], named.get("Veigar", []))
        self.assertTrue(any("바늘에 실 끼우기" in g for g in named.get("Jhin", [])), named)
        emblem = {"스래시", "파워", "헤비"}  # 모두 같은 그림 (첫 증강: 헤비·파워·스래시·둠)
        for c in ("Nocturne", "Teemo"):
            self.assertTrue(all(emblem <= set(g) for g in named.get(c, [])), f"퀘스트 창이 가린 줄에 엉뚱한 증강 없음: {named.get(c)}")
        ally = {}
        for side, row, g, *_ in br.last["augs"]:
            if side == "ally":
                ally.setdefault(row, []).append(sorted(self.names[a] for a in g))
        self.assertIn(["벌이다!!!"], ally.get(0, []))
        self.assertIn(["지옥의 전도체"], ally.get(0, []))
        self.assertFalse(any("빵과 버터" in g for g in ally.get(0, [])), "컬러 그림(핏빛 코발트) 칸은 읽지 않는다")
        enemy_got = {g for v in got.values() for g in v}
        self.assertFalse(any(self.names[a] == "벌이다!!!" for g in enemy_got for a in g), "왼쪽(아군) 패널 아이콘은 적에게 안 붙는다")
        # 레드팀으로 할 때는 블루팀(왼쪽 패널)이 적 (2026-10-25 아크샨 판: 왼쪽에 정확히 읽힌 적 증강을 아군으로 버렸다)
        red = self.h.BoardReader(self.tpl)
        foes = ["Smolder", "Malzahar", "Lulu", "Shaco", "Thresh"]
        red.scan(bands, h, foes, mine_left=False)
        got = red.scan(bands, h, foes, mine_left=False)
        named = {c: [sorted(self.names[a] for a in g) for g in v] for c, v in got.items()}
        self.assertIn(["벌이다!!!"], named.get("Smolder", []))
        self.assertNotIn("Veigar", named)

    def test_tab_triggers_board_read(self):
        # Tab 을 누르고 있으면 점수판을 읽는다. 적을 모르거나 직전에 읽었거나, 잠깐만 눌렀으면 안 읽는다
        import augocr
        r = augocr.Reader(lambda: None, lambda: [])
        r.icon_dir = "x"
        self.assertFalse(r._board_ready(), "설정에서 켜야 읽는다 (기본 꺼짐)")
        r.board_on = True
        live = {"inGame": True, "enemies": ["Jinx"]}
        r.live_fn = lambda: live
        r.tracker.feed(["극악무도", "부메랑 투척", "왕관의 무게"])
        self.assertFalse(r._board_ready(), "증강 선택 화면 중엔 안 읽는다 (2026-10-24 빅토르 판: 첫 카드가 밀림)")
        r.tracker.feed(None)
        r.tracker.feed(None)
        self.assertTrue(r._board_ready())

        class Key:
            def __init__(self, held=True):
                self.keys, self.down = [augocr.BOARD_KEY], held

            def pressed(self, vk):
                if vk in self.keys:
                    self.keys.remove(vk)
                    return True
                return False

            def held(self, vk):
                return self.down

            def clicked(self):
                return None
        r.wait_shop_keys(Key(), time.time() + 1)
        self.assertTrue(r._board_now)
        r._board_now = False
        r.wait_shop_keys(Key(held=False), time.time() + 0.4)
        self.assertFalse(r._board_now, "잠깐 누른 Tab 은 무시")
        r._board_at = time.time()
        r.wait_shop_keys(Key(), time.time() + 0.3)
        self.assertFalse(r._board_now, "BOARD_GAP 안에는 다시 안 읽는다")
        r._board_at = 0.0
        live["enemies"] = []
        r.wait_shop_keys(Key(), time.time() + 0.3)
        self.assertFalse(r._board_now, "적을 모르면 안 읽는다")
        live["enemies"] = ["Jinx"]
        r.enemy_augs = {"Jinx": ["a", "b", "c", "d", "e", "f"]}
        self.assertFalse(r._board_ready(), "적 증강을 다 찾았으면 그만")
        r.enemy_augs = {}
        r.board = types.SimpleNamespace(reset=lambda: None)
        r.new_game()
        self.assertEqual(r.state["enemyAugs"], {})

    def test_recover_when_offers_misread(self):
        # 선택지 이름을 잘못(덜) 읽어 고른 증강(골드 강탈)이 비교 대상에 없었다 → 넓혀 찾기로 채운다
        old = self.h.REGION
        self.h.REGION = (0, 0, 1, 1)
        try:
            r, rect = self._hud_reader("hud_naafiri_goldrend_endlesshunt.png", ["강타자", "정신 변환"], None)
            r._verify["unsure"] = True
            r._hud_job(rect, 0)  # 그 판 선택지(강타자·정신 변환)하고만 → 못 찾음
            self.assertIsNone(r._fix)
            r._verify["tries"] = 0
            import threading as _t
            orig = _t.Thread
            _t.Thread = lambda target, args, **k: type("T", (), {"start": lambda self: target(*args)})()
            try:
                r._hud_at = 0
                r._hud_tick(rect)  # 확인 실패 → 넓혀 찾기 시작 + 한 번
                r._hud_at = 0
                r._hud_tick(rect)
            finally:
                _t.Thread = orig
            self.assertEqual(r._fix and r._fix[0], "골드 강탈")
            # 그림이 같은 묶음(돌진/앙파상)은 넓혀 찾기로 정하지 않는다
        finally:
            self.h.REGION = old

    def test_size_hint(self):
        # 지난 게임 크기부터 찾는다: 맞으면 그 크기로 바로, 틀렸으면(해상도·HUD 크기 바뀜) 여러 크기로 다시
        import numpy as np
        from PIL import Image
        img = np.asarray(Image.open(ROOT / "tests" / "data" / "hud_naafiri_goldrend_endlesshunt.png").convert("RGB"))
        base = self.h.HudReader(self.tpl)
        base.scan(img, 1359)
        want = base.scan(img, 1359)
        for hint in (base.size, 0.2):
            r = self.h.HudReader(self.tpl)
            r.hint = hint
            r.scan(img, 1359)
            self.assertEqual(r.scan(img, 1359), want, f"hint {hint}")
            self.assertEqual(r.size, base.size)

    def test_real_false_positives(self):
        # v0.1.15 실제 게임에서 바닥 타일·보라 단색을 증강으로 읽은 조각 (점수 7.4 · 2.6 이 나왔다) → 아무것도 아니어야
        import numpy as np
        from PIL import Image
        for f in ("hud_false_floor.png", "hud_false_purple.png"):
            img = np.asarray(Image.open(ROOT / "tests" / "data" / f).convert("RGB"))
            r = self.h.HudReader(self.tpl)
            r.scan(img, 1400)
            self.assertEqual(r.scan(img, 1400), [], f)
            self.assertTrue(all(-1 <= sc <= 1 for _, sc, _, _ in r.last), "점수는 -1~1")
        import augocr
        jonya = next(i for i, n in self.names.items() if n == "존야 업그레이드")
        ids, _ = augocr.resolve_groups([(jonya,)], self.names, {"광신자", "도취"}, [0.99])
        self.assertEqual(ids, [], "그 판 선택 화면에 없던 증강은 인정하지 않는다")
        ids, _ = augocr.resolve_groups([(jonya,)], self.names, set(), [0.9])
        self.assertEqual(ids, [], "선택 화면을 못 봤으면 아주 확실할 때만")

    def test_empty_screen_finds_nothing(self):
        import numpy as np
        rng = np.random.default_rng(0)
        img = (rng.random((300, 900, 3)) * 70 + 25).astype("uint8")
        r = self.h.HudReader(self.tpl)
        r.scan(img, 900)
        self.assertEqual(r.scan(img, 900), [])

    def _hud_reader(self, fixture, offers, click):
        """Reader: 증강 칸은 그 판 선택 화면에 떴던 증강하고만 비교한다 (가짜 화면 캡처)"""
        import numpy as np
        from PIL import Image
        import augocr
        img = np.asarray(Image.open(ROOT / "tests" / "data" / fixture).convert("RGB"))
        H, W = 1359, img.shape[1]
        canvas = np.zeros((H, W, 4), np.uint8)
        canvas[: img.shape[0], :, :3] = img[..., ::-1]  # BGRA

        class Cap:
            def grab(self, x, y, w, h, *a):
                return canvas[y:y + h, x:x + w].tobytes()

        r = augocr.Reader(lambda: None, lambda: [])
        r.icon_dir = str(ROOT / "web" / "icons" / "augment")
        r._id_names = self.names
        r._hud_cap = Cap()
        r.offered = set(offers)
        r._verify = {"from": offers, "click": click, "until": time.time() + 30}
        return r, (0, 0, W, H)

    def test_hud_fixes_wrong_click(self):
        # 클릭 짐작(강타자)이 틀렸으면 증강 칸 그림(골드 강탈)으로 고친다
        old = self.h.REGION
        self.h.REGION = (0, 0, 1, 1)
        try:
            r, rect = self._hud_reader("hud_naafiri_goldrend_endlesshunt.png", ["강타자", "골드 강탈", "정신 변환"], "강타자")
            r._hud_job(rect, r._game_n if hasattr(r, "_game_n") else 0)
            r._hud_job(rect, getattr(r, "_game_n", 0))  # 연속 2번 보여야 인정
            self.assertEqual(r._fix, ("골드 강탈", ["강타자", "골드 강탈", "정신 변환"], "강타자"))
            self.assertEqual(len(r.hud.tpl.groups), 3, "그 판에 뜬 증강하고만 비교 (215개 전부 X)")
            r.apply_fix()
            st = r.tracker.state
            self.assertEqual((st["picked"], st["replaces"], st["by"], st["pickSeq"]), ("골드 강탈", "강타자", "hud", 1))
            self.assertIsNone(r._verify)
            # 바닥 타일 조각: 아무것도 아니어야 (엉뚱하게 고치지 않는다)
            r, rect = self._hud_reader("hud_false_floor.png", ["광신자", "도취", "존야 업그레이드"], "광신자")
            r._hud_job(rect, 0)
            r._hud_job(rect, 0)
            self.assertIsNone(r._fix)
        finally:
            self.h.REGION = old

    def test_recover_keeps_known_slots(self):
        # 2026-10-15 베인 판: 증강 칸은 고른 순서대로 찬다. 넓혀 찾기(증강 전체와 비교)가 이미 정한 칸을
        # 그림이 같은 다른 증강(시작부터 끝까지 → 포로 쇄도)으로 읽어, 맞게 짐작한 부메랑 투척을 틀리게 '고쳤다'
        import augocr
        r = augocr.Reader(lambda: None, lambda: [])
        r._id_names = {"V": "취약", "FB": "시작부터 끝까지", "OK": "부메랑 투척", "ED": "끝없는 학살",
                       "UH": "궁극의 히드라", "PC": "포로 쇄도", "SH": "작은 도움"}
        r.offered = {"취약", "시작부터 끝까지", "부메랑 투척", "작은 도움"}
        r._apply_hud([("V",), ("FB",)], {("V",): 0.90, ("FB",): 0.93}, [], [], {("V",): (32, 5), ("FB",): (32, 6)})
        self.assertEqual(r.hud_ids, ["V", "FB"])
        r._picked_names = {"취약", "시작부터 끝까지", "부메랑 투척"}
        r._recover = {"from": ["작은 도움", "부메랑 투척"], "click": "부메랑 투척", "tries": 3, "known": {"V", "FB"}}
        wide = [("UH",), ("PC",), ("OK", "ED")]
        r._apply_hud(wide, {("UH",): 0.924, ("PC",): 0.957, ("OK", "ED"): 0.923}, [], [],
                     {("UH",): (32, 5), ("PC",): (32, 6), ("OK", "ED"): (32, 7)})
        self.assertIsNone(r._fix, "맞게 짐작한 것을 고치지 않는다")
        self.assertIsNone(r._recover, "새 칸에 짐작한 증강 그림이 있으면 확인 끝")
        self.assertEqual(r.hud_ids, ["V", "FB", "OK"], "정해진 칸은 그대로, 새 칸은 선택지에 떴던 이름으로")

    def test_confirmed_slot_kept_when_hidden(self):
        # 정한 칸이 이번 회차에 안 보이거나(상점·죽음 화면) 자리가 조금 흔들려도 고른 증강에서 빠지지 않는다 (2026-10-23 점검)
        import augocr
        r = augocr.Reader(lambda: None, lambda: [])
        r._id_names = {"V": "취약", "FB": "시작부터 끝까지"}
        r.offered = {"취약", "시작부터 끝까지"}
        r._apply_hud([("V",), ("FB",)], {("V",): 0.95, ("FB",): 0.95}, [], [], {("V",): (32.0, 5.0), ("FB",): (32.0, 6.0)})
        self.assertEqual(r.hud_ids, ["V", "FB"])
        r._apply_hud([("V",), ("FB",)], {("V",): 0.95}, [], [], {("V",): (32.1, 4.6)})  # FB 안 보임 · V 는 반올림 경계를 넘게 흔들림
        self.assertEqual(r.hud_ids, ["V", "FB"])

    def test_shop_window_image_when_found(self):
        # 상점 창 안 아이템에 표시하려면 실제 상점 모습이 필요하다 → 알아봤을 때 가운데 넓게 한 장 (한 판 최대 SHOP_IMGS, 간격 SHOP_IMG_GAP)
        import augocr

        class Cap:
            def grab(self, x, y, w, h, tw=None, th=None):
                return b"\0" * ((tw or w) * (th or h) * 4)

        class Ocr:
            def words(self, img, tw, th):
                return [("판매", 300, 20, 40, 15), ("되돌리기", 420, 20, 70, 15)]

        class Rec:
            def image(self, kind, img, w, h):
                return f"{kind}.png"
        r = augocr.Reader(lambda: None, lambda: [])
        r.rec, r._changed = Rec(), lambda: None
        got = []
        r._rec = lambda k, d, **kw: got.append((k, d))
        for i in range(6):
            r.scan_shop_only(Cap(), Ocr(), (0, 0, 2520, 1575))
            if i == 2:
                r.shop = None  # 닫았다 다시 연다
        shops = [d for k, d in got if k == "shop"]
        self.assertEqual(shops[0]["image"], "shop.png")
        self.assertEqual(shops[0]["window"], [2520, 1575])
        self.assertNotIn("image", shops[1], "곧바로 다시 열면 또 찍지 않는다")

    @unittest.skipUnless(HAS_IMG, "numpy·Pillow 필요")
    def test_locate_items_synthetic(self):
        # 상점처럼 아이템 아이콘을 격자로 깐 그림: 있는 것은 그 자리를 높은 점수로, 없는 것은 낮은 점수로
        import os
        import numpy as np
        import hudicons
        from PIL import Image
        d = ROOT / "web" / "icons" / "item"
        others = sorted(f[:-5] for f in os.listdir(d) if f.endswith(".webp"))[:24]
        bg = Image.new("RGB", (700, 400), (20, 30, 40))
        for k, iid in enumerate(others):
            if iid in ("3031", "3089"):
                iid = others[0]
            if k == 9:
                iid = "3031"
            bg.paste(Image.open(d / f"{iid}.webp").convert("RGB").resize((48, 48)), (40 + (k % 8) * 70, 40 + (k // 8) * 70))
        res = hudicons.locate_items({i: str(d / f"{i}.webp") for i in ("3031", "3089")}, np.asarray(bg), [44, 48, 53])
        self.assertGreaterEqual(res["3031"]["score"], hudicons.SHOP_SURE)
        self.assertLessEqual(abs(res["3031"]["x"] - 110) + abs(res["3031"]["y"] - 110), 6)
        self.assertLess(res["3089"]["score"], hudicons.SHOP_SURE, "상점에 없는 아이템")

    @unittest.skipUnless(HAS_IMG, "numpy·Pillow 필요")
    def test_shop_items_located_and_logged(self):
        # 시험: 상점 그림에서 추천 아이템 자리를 찾아 기록만 한다 (화면 표시는 아직). 지금은 꺼 둠(SHOP_FIND) → 켰을 때 동작만 본다
        import augocr
        self.addCleanup(setattr, augocr, "SHOP_FIND", augocr.SHOP_FIND)
        augocr.SHOP_FIND = True

        class Cap:
            def grab(self, x, y, w, h, tw=None, th=None):
                return b"\0" * ((tw or w) * (th or h) * 4)

        class Ocr:
            def words(self, img, tw, th):
                return [("판매", 300, 20, 40, 15), ("되돌리기", 420, 20, 70, 15)]

        class Rec:
            def image(self, kind, img, w, h):
                return f"{kind}.png"
        r = augocr.Reader(lambda: None, lambda: [])
        r.rec, r._changed = Rec(), lambda: None
        r.icon_dir = str(ROOT / "web" / "icons" / "augment")
        r.shop_targets = ["3031", "6672"]
        got = []
        r._rec = lambda k, d, **kw: got.append((k, d))
        for _ in range(augocr.SHOP_EVERY):
            r.scan_shop_only(Cap(), Ocr(), (0, 0, 1280, 800))
        for _ in range(200):
            if not getattr(r, "_shop_find_busy", False):
                break
            time.sleep(0.05)
        ev = [d for k, d in got if k == "shopfind"]
        self.assertEqual(len(ev), 1)
        self.assertEqual(ev[0]["want"], ["3031", "6672"])
        self.assertEqual(ev[0]["sure"], [], "빈 화면에선 확신하지 않는다")

    def test_timer_text(self):
        import overlay
        f = ("X", -20, "bold")
        self.assertEqual(overlay.timer_text(12, f), ("12", f, "#ffffff"))
        self.assertEqual(overlay.timer_text(3, f)[2], "#ffd54f", "곧 발동이면 노랑")
        text, f2, _ = overlay.timer_text(65, f)
        self.assertEqual(text, "1:05")
        self.assertLess(abs(f2[1]), 20, "세 자리부터 글자를 줄인다")

    def test_shop_find_dropped_when_game_changes(self):
        # 찾는 동안 새 게임이 시작되면 지난 게임 그림의 결과는 버린다 (새 게임 기록에 안 섞이게)
        import augocr
        import hudicons
        r = augocr.Reader(lambda: None, lambda: [])
        r.icon_dir = str(ROOT / "web" / "icons" / "augment")
        r.shop_targets = ["3031"]
        got = []
        r._rec = lambda k, d, **kw: got.append((k, d))
        real = hudicons.locate_items

        def slow(*a, **kw):
            r._game_n = getattr(r, "_game_n", 0) + 1  # 찾는 중에 새 게임
            return real(*a, **kw)
        hudicons.locate_items = slow
        try:
            r._find_shop_items(b"\0" * (64 * 48 * 4), 64, 48, 48, "shop.png")
            for _ in range(200):
                if not getattr(r, "_shop_find_busy", False):
                    break
                time.sleep(0.05)
        finally:
            hudicons.locate_items = real
        self.assertEqual([k for k, d in got if k == "shopfind"], [])
        self.assertFalse(r._shop_find_busy)

    def test_hud_reads_less_when_settled(self):
        # 증강 칸 읽기는 가장 무겁다 → 고른 걸 다 찾았으면 드물게, 4개 다 찾았으면 안 읽는다 (새로 고르면 그때)
        import augocr
        r = augocr.Reader(lambda: None, lambda: [])
        r.offered = {"a"}
        r._picked_names = {"취약", "치명적 리듬"}
        r.hud_ids = ["A1"]
        self.assertEqual(r._hud_wait(), augocr.HUD_EVERY, "고른 것 중 못 찾은 게 있음")
        r.hud_ids = ["A1", "A2"]
        self.assertEqual(r._hud_wait(), augocr.HUD_SETTLED)
        r.hud_ids = ["A1", "A2", "A3", "A4"]
        self.assertEqual(r._hud_wait(), float("inf"))
        self.assertEqual(r._hud_wait(soon=True), 2, "막 골랐으면 바로 확인")
        # 여러 번 읽고도 하나도 못 찾았으면 (평소 능력치 창) 주기 읽기를 멈춘다. 고른 직후 확인은 그대로
        r.hud_ids, r._hud_runs = [], augocr.HUD_GIVE_UP - 1
        self.assertEqual(r._hud_wait(), augocr.HUD_EVERY)
        r._hud_runs = augocr.HUD_GIVE_UP
        self.assertEqual(r._hud_wait(), float("inf"), "2026-10-18 세나 판: 44번 읽고 0개")
        self.assertEqual(r._hud_wait(soon=True), 2)

    def test_verify_fix_drops_wrong_click_name(self):
        # 증강 칸 확인이 클릭 짐작을 고치면 틀린 클릭 이름은 고른 것에서 뺀다 (늦은 확인 _settle_unverified 와 같게).
        # 남아 있으면 고른 수가 하나 많게 세져 다음 증강 레벨을 '이미 고름'으로 보고, 증강 칸 다시 읽기도 드물어졌다
        import augocr
        r = augocr.Reader(lambda: None, lambda: [])
        r._changed = lambda: None
        r._rec = lambda *a, **k: None
        r._id_names = {"X": "강타자", "Y": "골드 강탈", "Z": "정신 변환"}
        r.offered = {"강타자", "골드 강탈", "정신 변환"}
        r._picked_names = {"강타자"}
        r._verify = {"from": ["강타자", "골드 강탈", "정신 변환"], "click": "강타자", "until": time.time() + 30, "tries": 3}
        r._apply_hud([("Y",)], {("Y",): .97}, [], [], {("Y",): (5.0, 32.0)})
        self.assertEqual(r._fix, ("골드 강탈", ["강타자", "골드 강탈", "정신 변환"], "강타자"))
        self.assertEqual(r._picked_names, {"골드 강탈"})

    def test_no_verify_when_hud_blind(self):
        # 이번 판 증강 칸이 안 보이면 고른 뒤 확인·넓혀 찾기를 안 돌린다 (2026-10-19 아크샨 판 2520x1575:
        # 증강 칸 19번 평균 3.0초 · 넓혀 찾기 3번 평균 8.1초, 하나도 못 찾음. 고른 증강은 경기 결과로 '모두 맞음')
        import augocr
        r = augocr.Reader(lambda: None, lambda: [])
        r.icon_dir = "x"
        r._changed = lambda: None
        before = {"pickSeq": 0}
        after = {"pickSeq": 1, "picked": "부식", "pickedFrom": [None, "부식", "도주 계획"]}
        r._hud_runs = augocr.HUD_GIVE_UP
        self.assertTrue(r.hud_blind())
        r._after_pick(before, after)
        self.assertIsNone(r._verify)
        self.assertFalse(getattr(r, "_hud_soon", False), "고른 직후 다시 읽기도 안 한다")
        self.assertEqual(r._counts.get("확인 건너뜀"), 1)
        r._hud_runs = 0
        self.assertFalse(r.hud_blind(), "아직 덜 찾아봤으면 평소처럼")
        r._after_pick(before, {**after, "pickSeq": 2})
        self.assertIsNotNone(r._verify)

    def test_shop_top_band_skipped_after_bottom_works(self):
        # 아래 버튼 줄로 상점을 알아본 창 크기에서는 위쪽 띠(큰 그림)를 따로 읽지 않는다
        import augocr
        reads = []

        class Cap:
            def grab(self, x, y, w, h, tw=None, th=None):
                reads.append(y)
                return b"\0" * ((tw or w) * (th or h) * 4)

        class Ocr:
            words_ = [("판매", 300, 20, 40, 15), ("되돌리기", 420, 20, 70, 15)]

            def words(self, img, tw, th):
                return self.words_
        r = augocr.Reader(lambda: None, lambda: [])
        r._changed = lambda: None
        o = Ocr()
        for _ in range(augocr.SHOP_EVERY):  # SHOP_EVERY 번에 한 번 읽는다
            r.scan_shop_only(Cap(), o, (0, 0, 2520, 1575))  # 열림 → 아래 줄로 알아봄
        self.assertTrue(r.shop)
        o.words_ = []
        reads.clear()
        for _ in range(8):
            r.scan_shop_only(Cap(), o, (0, 0, 2520, 1575))
        top_y = int(1575 * augocr.SHOP_BAND[0])
        self.assertNotIn(top_y, reads, "위쪽 띠는 안 읽음")
        self.assertTrue(reads, "아래 줄은 계속 읽음")

    def test_shop_key_reads_shop_right_away(self):
        # 2026-10-17 우르곳 판: 2초 간격 읽기 사이에 상점을 열고 닫아 못 알아봤다 → P·ESC·클릭을 보면 바로 읽는다
        import augocr
        r = augocr.Reader(lambda: None, lambda: [])
        r._changed = lambda: None

        class Mouse:
            def __init__(self, keys=(), clicks=0):
                self.keys, self.clicks = list(keys), clicks

            def pressed(self, vk):
                if vk in self.keys:
                    self.keys.remove(vk)
                    return True
                return False

            def clicked(self):
                if self.clicks:
                    self.clicks -= 1
                    return (1, 1)
                return None
        t0 = time.time()
        r.wait_shop_keys(Mouse(keys=[0x50]), time.time() + 5)
        self.assertLess(time.time() - t0, 1.5, "P 를 보면 2초를 다 기다리지 않는다")
        self.assertTrue(r._shop_now)
        reads = []

        class Cap:
            def grab(self, x, y, w, h, tw=None, th=None):
                reads.append(y)
                return b"\0" * ((tw or w) * (th or h) * 4)

        class Ocr:
            def words(self, img, tw, th):
                return [("되돌리기", 420, 20, 70, 15)]
        r._shop_n = 0  # SHOP_EVERY 번에 한 번 차례가 아니어도
        r.scan_shop_only(Cap(), Ocr(), (0, 0, 2520, 1575))
        self.assertTrue(r.shop, "바로 읽어서 상점을 알아본다")
        self.assertFalse(r._shop_now)
        r._shop_click_at = time.time()
        r.wait_shop_keys(Mouse(clicks=1), time.time() + 0.3)
        self.assertFalse(r._shop_now, "클릭은 SHOP_CLICK_GAP 에 한 번만")
        r._shop_click_at = 0.0
        r.shop = None
        r.wait_shop_keys(Mouse(clicks=1), time.time() + 0.3)
        self.assertFalse(r._shop_now, "상점이 닫혀 있을 때 클릭으로는 안 읽는다 (사미라 판: 싸울 때 클릭마다 215번)")
        r.shop = {"left": 0.4}
        r.wait_shop_keys(Mouse(clicks=1), time.time() + 0.3)
        self.assertTrue(r._shop_now, "열려 있을 때 클릭(닫기)은 바로 읽는다")

    def test_shop_seen_just_before_purchase_counts(self):
        # 사고 바로 닫으면 산 직후 읽기 땐 이미 닫혀 있다 → 직전에 알아봤으면 알아본 것 (사미라 판 5번 중 4번이 이 경우)
        import augocr
        r = augocr.Reader(lambda: None, lambda: [])
        r._changed = lambda: None
        got = []
        r._rec = lambda k, d=None, **kw: got.append(k)
        r.rec = types.SimpleNamespace(image=lambda *a: "x.png")

        class Cap:
            def grab(self, x, y, w, h, tw=None, th=None):
                return b"\0" * ((tw or w) * (th or h) * 4)

        class Ocr:
            def words(self, img, tw, th):
                return []
        r._shop_seen_at = time.time() - 3
        r._shop_probe = time.time()
        r.scan_shop_only(Cap(), Ocr(), (0, 0, 2520, 1575))
        self.assertNotIn("shopmiss", got)
        self.assertEqual(r.perf_summary()["횟수"].get("산 직후 알아봄"), 1)
        r._shop_seen_at = time.time() - augocr.SHOP_SEEN_FOR - 1
        r._shop_probe = time.time()
        r.scan_shop_only(Cap(), Ocr(), (0, 0, 2520, 1575))
        self.assertIn("shopmiss", got, "오래전에 본 것은 못 알아본 것")

    def test_generic_icon_augment_not_verified(self):
        # 믿음직한 무기: 게임 데이터 아이콘은 공용 그림, 게임 증강 칸엔 챔피언 무기 그림 → 그림으로 확인하지 않는다
        import augocr
        r = augocr.Reader(lambda: None, lambda: [])
        r.no_icon = {"믿음직한 무기"}
        r.icon_dir = "/없음"
        got = []
        r._rec = lambda k, d=None, **kw: got.append((k, d))
        r.tracker.feed(["믿음직한 무기", "폭격기", "불여우"])
        r.tracker.click(0)
        before = dict(r.tracker.state)
        r.tracker.feed(None)
        r.tracker.feed(None)
        r._after_pick(before, r.tracker.state)
        self.assertIsNone(r._verify)
        self.assertEqual([d["result"] for k, d in got if k == "verify"], ["공용 아이콘이라 확인 안 함"])

    def test_auto_protect_when_slow(self):
        # 느려지면 진단용 그림부터 줄이고(자동 보호), 다시 빨라지면 끈다. 증강 선택 읽기는 건드리지 않는다
        import augocr
        r = augocr.Reader(lambda: None, lambda: [])
        got = []
        r._rec = lambda k, d, **kw: got.append((k, d))
        for _ in range(augocr.SLOW_N):
            r._watch_load(augocr.SLOW_MS * 2)
        self.assertTrue(r.protect)
        self.assertEqual(got[-1][0], "protect")
        for _ in range(augocr.SLOW_N):
            r._watch_load(augocr.SLOW_MS * 0.6)
        self.assertTrue(r.protect, "조금 나아진 정도로는 바로 끄지 않는다 (깜박이지 않게)")
        for _ in range(augocr.SLOW_N):
            r._watch_load(10)
        self.assertFalse(r.protect)
        self.assertEqual(r.perf_summary()["횟수"], {"보호 켬": 1, "보호 끔": 1})

    def test_shop_probe_only_after_purchase(self):
        # 2026-10-15 베인 판: 그림 3번 중 1번은 물약을 마셔 아이템이 사라진 때 (상점과 무관) → 골드가 줄었을 때만
        import augocr
        r = augocr.Reader(lambda: None, lambda: [])
        live = {"items": ["3051", "2003"], "gold": 100}
        r.live_fn = lambda: live
        r._watch_inventory()
        live = {"items": ["3051"], "gold": 100}
        r._watch_inventory()
        self.assertFalse(r._shop_probe, "물약을 마심")
        live = {"items": ["3051", "1036"], "gold": 50}
        r._watch_inventory()
        self.assertTrue(r._shop_probe, "샀음")

    def test_late_hud_fixes_unverified_click(self):
        # 2026-10-15 케일 판: 클릭 짐작(극악무도)의 확인 시간이 끝난 뒤에야 증강 칸에 실제로 고른 것(광휘의 검 업그레이드)이 잡혔다.
        # 확인을 못 한 짐작은 기억해 두고, 그 선택지 중 다른 것이 증강 칸에 나타나면 그걸로 고친다
        import augocr
        r = augocr.Reader(lambda: None, lambda: [])
        by = {n: i for i, n in self.names.items()}
        frm = ["극악무도", "광휘의 검 업그레이드", "영혼의 정화"]
        r._id_names = self.names
        r._picked_names = {"극악무도"}
        r._unverified = [{"from": frm, "click": "극악무도"}]
        r._apply_hud([], {}, [], [])
        self.assertIsNone(r._fix, "증강 칸에 아직 없으면 그대로")
        r._apply_hud([], {}, [by["광휘의 검 업그레이드"]], [])
        self.assertEqual(r._fix, ("광휘의 검 업그레이드", frm, "극악무도"))
        self.assertEqual(r._unverified, [])
        # 짐작한 것이 나중에 나타나면 맞은 것: 고치지 않는다
        r._fix, r._unverified = None, [{"from": frm, "click": "극악무도"}]
        r._apply_hud([], {}, [by["극악무도"]], [])
        self.assertIsNone(r._fix)
        self.assertEqual(r._unverified, [])

    def test_short_name_one_letter_off(self):
        import augocr
        m = augocr.Matcher([a for a in self.names.values()])
        self.assertEqual(m.match("양파상")[0], "앙파상")  # 실제 diag.log 에 남은 글자


class ShopBox(unittest.TestCase):
    """게임 화면 상자는 상점 창이 열려 있을 때만, 상점 옆에 (평소엔 게임을 가리지 않게)"""

    def test_overlay_record_reasons_and_timers(self):
        # 기록: 카드 이유 문장과 증강 쿨타임(고른 시각·발동 시각·체력)을 남긴다. 같은 내용은 한 번만
        class Rec:
            def __init__(self):
                self.ev = []

            def event(self, kind, data=None, dedupe=False):
                if dedupe and self.ev and [e for e in self.ev if e[0] == kind][-1:] == [(kind, data)]:
                    return
                self.ev.append((kind, data))
        api = desktop.Api.__new__(desktop.Api)
        api._ov, api._rec, api._reader = None, Rec(), None
        payload = {"cards": [{"name": "퀸카", "label": "추천", "reason": "🔗 강한 연계 · 이유"}, None, None],
                   "hud": [], "timers": [{"name": "도주 계획", "kind": "hp", "base": 1000.4, "readyAt": 1080.6, "trigHp": 33}]}
        api.set_overlay(payload)
        api.set_overlay(payload)
        kinds = [k for k, _ in api._rec.ev]
        self.assertEqual(kinds, ["shown", "timers"], "같은 내용은 한 번만")
        self.assertEqual(api._rec.ev[0][1]["reasons"][0], "🔗 강한 연계 · 이유")
        self.assertEqual(api._rec.ev[1][1]["timers"][0], {"name": "도주 계획", "kind": "hp", "picked": 1000, "readyAt": 1081, "hp": 33})

    def test_stall_and_resource_record(self):
        # 게임 중 감시가 한참 늦게 돌아오면 '멈춤'으로, 30초마다 자원을 기록한다 (2026-10-15 '중간에 컴퓨터가 멈춤')
        class Rec:
            active = True

            def __init__(self):
                self.ev = []

            def event(self, kind, data=None, dedupe=False):
                self.ev.append((kind, data))
        w = desktop.LiveWatcher.__new__(desktop.LiveWatcher)
        w.rec, w.state = Rec(), {"inGame": True}
        samples = iter([{"cpu": 10.0, "mem": 60}, {"cpu": 25.0, "mem": 61, "sysMem": 70}, {"cpu": 26.0}])
        old = desktop.resource_sample
        desktop.resource_sample = lambda: next(samples)
        try:
            w.watch_resources(1000.0, 3.2)
            w.watch_resources(1030.0, 3.1)
            w.watch_resources(1048.0, 18.0)
        finally:
            desktop.resource_sample = old
        self.assertEqual(w.rec.ev[0], ("res", {"cores": 0.5, "mem": 61, "sysMem": 70}))
        self.assertEqual(w.rec.ev[1], ("stall", {"gap": 18.0, "res": {"cpu": 26.0}}))
        self.assertEqual(len(w.rec.ev), 2, "30초가 안 지났으면 자원 기록은 건너뛴다")
        w.state = {"inGame": False}
        w.watch_resources(1100.0, 60.0)
        self.assertEqual(len(w.rec.ev), 2, "게임 밖에선 기록하지 않는다")

    def test_box_when_dead_or_start(self):
        # 상점 창을 못 알아봐도 죽어 있을 땐 한 줄 요약을 띄운다 (2026-10-15 케일 판: 상점 인식 0번 → 상자가 한 번도 안 뜸).
        # 죽음만으로 상세를 띄우면 죽음 정보가 가려졌다 (2026-10-19 외부 테스터, 안정화 기획서 UX-04)
        import overlay

        class Ov:
            def update(self, p):
                self.p = p

        class Reader:
            state = {"shop": None}
        api = desktop.Api.__new__(desktop.Api)
        api._ov, api._rec, api._reader = Ov(), None, Reader()
        api._settings = {}
        api.set_overlay({"cards": [None] * 3, "hud": ["다음 구매: 리치베인", "적 회복 많음 → 치유 감소"], "box": "dead"})
        items = overlay.layout(api._ov.p, 1920, 1080)
        self.assertEqual([k for k, *_ in items], ["hud"])
        self.assertEqual(items[0][3][0], ["다음 구매: 리치베인", "적 회복 많음 → 치유 감소"], "보통(기본): 다음 구매 + 적 대응 1줄")
        self.assertEqual(items[0][2], int(1080 * overlay.DEAD_Y), "죽음 정보 창 밑으로")
        api.set_overlay({"cards": [None] * 3, "hud": ["다음 구매: 리치베인"], "box": None})
        self.assertEqual(overlay.layout(api._ov.p, 1920, 1080), [], "평소엔 안 띄운다")

    def test_timers_redraw_alone(self):
        # 쿨타임은 1초마다 숫자가 바뀐다 → 그 부분만 지우고 다시 그릴 수 있게 전부 "timers" 태그로 그린다
        import overlay

        class C:
            def __init__(self):
                self.tags = []

            def _add(self, *a, **kw):
                self.tags.append(kw.get("tags"))

            create_text = create_rectangle = create_image = _add
        c = C()
        overlay.draw_timers(c, [("PromQueen", "퀸카", 25, 20, False), ("X", "도주 계획", 0, 0, True)], 10, 10, 1080, None)
        self.assertTrue(c.tags)
        self.assertEqual(set(c.tags), {"timers"})
        self.assertEqual(c.timer_images, [], "쿨타임 그림은 따로 붙잡는다 (다시 그릴 때 쌓이지 않게)")

    def test_overlay_perf_summary(self):
        import overlay
        o = overlay.Overlay()
        o._perf_add("그리기", time.time() - 0.01)
        sm = o.perf_summary()
        self.assertEqual(sm["그리기"]["n"], 1)
        self.assertGreaterEqual(sm["그리기"]["max"], 5)
        self.assertEqual(o.perf_summary(), {}, "부르면 비운다")

    def test_timer_icons(self):
        # 증강 쿨타임 아이콘: 표시 창이 스스로 센다. 자동 주기는 고른 시각 기준, 체력 발동은 다시 쓸 수 있는 시각 기준 (모두 예상)
        import overlay
        now = 1000.0
        timers = [{"id": "PromQueen", "name": "퀸카", "kind": "auto", "period": 35, "base": now - 10},
                  {"id": "EscapePlan", "name": "도주 계획", "kind": "hp", "cd": 75, "below": 0.35, "readyAt": now + 40.2},
                  {"id": "ARAM_DawnbringersResolve", "name": "빛의 인도자 결의", "kind": "hp", "cd": 45, "below": 0.5, "readyAt": 0}]
        st = overlay.timer_state(timers, now)
        self.assertEqual([(n, secs, ready) for _, n, secs, _, ready in st],
                         [("퀸카", 25, False), ("도주 계획", 41, False), ("빛의 인도자 결의", 0, True)])
        self.assertEqual(st[0][3], round(overlay.TIMER_STEPS * 25 / 35), "덮개 = 남은 비율")
        self.assertEqual(overlay.timer_state([], now), [])
        items = overlay.layout({"timers": timers}, 1920, 1080)
        self.assertEqual([k for k, *_ in items], ["timers"], "쿨타임만 있어도 표시 창이 뜬다 (아이콘 크기만큼)")
        # 게임을 가리지 않는 크기: 1080p 32px, 창 모드(작은 창)는 작게, 큰 화면도 40px 까지만
        self.assertEqual(overlay.timer_size(1080), 32)
        self.assertEqual(overlay.timer_size(600), 24)
        self.assertEqual(overlay.timer_size(2160), 40)

    def test_timer_image(self):
        # 덮개: 남은 만큼 어둡고 12시부터 시계 방향으로 걷힌다. 아이콘 파일이 없어도 그림은 만든다
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("Pillow 없음")
        import overlay
        icon = Path(__file__).resolve().parent.parent / "web" / "icons" / "augment" / "PromQueen.webp"
        full = overlay.timer_image(str(icon), 32, overlay.TIMER_STEPS)
        clear = overlay.timer_image(str(icon), 32, 0)
        quarter = overlay.timer_image(str(icon), 32, overlay.TIMER_STEPS * 3 // 4)  # 1/4 지남 → 오른쪽 위만 밝다
        lum = lambda im, xy: sum(im.getpixel(xy))
        self.assertLess(lum(full, (24, 8)), lum(clear, (24, 8)))
        self.assertEqual(lum(quarter, (24, 8)), lum(clear, (24, 8)), "오른쪽 위(지난 부분)는 걷힘")
        self.assertEqual(lum(quarter, (8, 24)), lum(full, (8, 24)), "왼쪽 아래(남은 부분)는 덮여 있다")
        self.assertEqual(overlay.timer_image("없는파일.webp", 32, 0).size, (32, 32))

    def test_find_shop_and_layout(self):
        import augocr
        import overlay
        W, H = 1600, 900
        words = [("추천", 560, 170, 40, 20), ("모든", 700, 170, 40, 20), ("아이템", 745, 170, 60, 20),
                 ("아이템", 880, 170, 60, 20), ("세트", 945, 170, 40, 20)]
        shop = augocr.find_shop(words, W, H)
        self.assertAlmostEqual(shop["left"], 560 / W, places=3)
        self.assertIsNone(augocr.find_shop([("모든", 700, 170, 40, 20), ("공격", 760, 170, 40, 20)], W, H))
        self.assertIsNotNone(augocr.find_shop([("Recommended", 560, 170, 90, 20), ("All", 700, 170, 30, 20), ("Items", 735, 170, 50, 20),
                                               ("Item", 880, 170, 40, 20), ("Sets", 925, 170, 40, 20)], W, H))
        # 2026-10-15 베인 판 (2520x1575): 상점 아래쪽 버튼 줄 '판매 · 되돌리기 · 1400'
        bottom = augocr.find_shop([("판매", 1000, 1278, 70, 30), ("되돌리기", 1230, 1278, 120, 30), ("1400", 1420, 1278, 60, 30)], 2520, 1575)
        self.assertIsNotNone(bottom)
        self.assertAlmostEqual(bottom["top"], 1278 / 1575, places=3)
        self.assertIsNone(augocr.find_shop([("판매", 1000, 1278, 70, 30)], 2520, 1575), "판매 한 단어만으론 아님")
        # 2026-10-17 카이사 판 놓친 상점 3번: 판매는 흐려서 못 읽고, 탭은 '보든 아이e'·'아이템 서로'로 읽혔다
        self.assertIsNotNone(augocr.find_shop([("되돌리기", 1230, 1278, 120, 30), ("204", 1420, 1278, 60, 30)], 2520, 1575))
        self.assertIsNotNone(augocr.find_shop([("보든", 700, 300, 40, 20), ("아이e", 745, 300, 60, 20), ("상위", 1300, 300, 40, 20),
                                               ("아이템", 1345, 300, 60, 20)], 2520, 1575))
        self.assertIsNone(augocr.find_shop([("산", 10, 100, 20, 20), ("아이템.", 35, 100, 60, 20), ("크라겐", 100, 100, 60, 20)], 2520, 1575),
                          "우리 상자의 '산 아이템' 글자는 상점 아님")
        payload = {"cards": [None] * 3, "hud": ["다음 구매: 크라켄 학살자"]}
        self.assertEqual(overlay.layout(payload, W, H), [], "상점이 안 열려 있으면 상자를 띄우지 않는다")
        items = overlay.layout({**payload, "shop": shop}, W, H)
        kind, x, y, (lines, anchor) = items[0]
        self.assertEqual((kind, anchor, x), ("hud", "nw", overlay.BOX_X), "왼쪽 위 고정")
        moved = overlay.layout({**payload, "shop": {**shop, "left": 0.51, "right": 0.72}}, W, H)
        self.assertEqual(moved[0][1:3], items[0][1:3], "상점 위치가 달라져도 상자는 안 움직인다")


class GameLog(unittest.TestCase):
    """한 판 기록: 폴더 하나에 순서별 기록·화면 조각, 끝나면 zip, 최근 몇 판만"""

    def test_record_one_game(self):
        import zipfile
        import gamelog
        base = pathlib.Path(tempfile.mkdtemp())
        rec = gamelog.GameRecorder(base, keep=2, max_images=2)
        rec.event("ignored", {"x": 1})  # 게임 전에는 안 남는다
        rec.start("Naafiri", {"enemies": ["Lux"]})
        rec.event("offers", {"read": ["양파상"], "offers": ["메아리 시전", None, None]})
        rec.event("shown", {"box": ["다음 구매: 크라켄"]}, dedupe=True)
        rec.event("shown", {"box": ["다음 구매: 크라켄"]}, dedupe=True)  # 같은 내용은 한 번만
        bgra = bytes([10, 20, 30, 255]) * (4 * 3)
        if HAS_IMG:
            self.assertEqual(rec.image("card", bgra, 4, 3), "card_01.png")
            rec.image("card", bgra, 4, 3)
            self.assertIsNone(rec.image("card", bgra, 4, 3), "한 판 그림 한도")
        folder = rec.dir
        rec.finish()
        ev = json.loads((folder / "events.json").read_text(encoding="utf-8"))
        self.assertEqual([e["kind"] for e in ev], ["start", "offers", "shown", "end"])
        self.assertEqual(ev[0]["enemies"], ["Lux"])
        names = zipfile.ZipFile(str(folder) + ".zip").namelist()
        self.assertIn(f"{folder.name}/events.json", names)
        for i in range(3):  # 최근 2판만 남는다
            time.sleep(1.05)
            rec.start(f"C{i}")
            rec.finish()
        self.assertEqual(len([p for p in base.iterdir() if p.is_dir()]), 2)
        self.assertEqual(len(list(base.glob("*.zip"))), 4, "zip 은 폴더보다 오래 둔다 (v0.1.96 P4)")

    def test_folder_goes_only_when_the_zip_is_whole(self):
        """끝난 판은 폴더와 zip 이 같은 내용을 두 벌 갖는다 → zip 이 멀쩡할 때만 폴더를 지운다 (v0.1.96 P4).
        예전엔 최근 몇 판을 넘으면 폴더와 zip 을 함께 지워 기록이 통째로 사라졌다"""
        import gamelog
        base = pathlib.Path(tempfile.mkdtemp())
        rec = gamelog.GameRecorder(base, keep=1)
        for i in range(2):
            time.sleep(1.05)
            rec.start(f"C{i}")
            rec.event("offers", {"read": ["양파상"]})
            rec.finish()
        old = sorted(p for p in base.iterdir() if p.is_dir())[0]
        self.assertTrue(gamelog.GameRecorder.zip_ok(old, pathlib.Path(str(old) + ".zip")))
        # zip 을 망가뜨리면 폴더를 안 지운다
        pathlib.Path(str(old) + ".zip").write_bytes(b"not a zip")
        self.assertFalse(gamelog.GameRecorder.zip_ok(old, pathlib.Path(str(old) + ".zip")))
        time.sleep(1.05)
        rec.start("C2")
        rec.finish()
        self.assertTrue(old.exists(), "zip 이 깨졌으면 폴더를 남긴다")
        # 멀쩡한 zip 을 다시 만들어 주면 그때 지운다
        import zipfile
        with zipfile.ZipFile(str(old) + ".zip", "w") as z:
            for f in old.iterdir():
                z.write(f, f"{old.name}/{f.name}")
        time.sleep(1.05)
        rec.start("C3")
        rec.finish()
        self.assertFalse(old.exists(), "zip 이 멀쩡하면 폴더만 지운다")
        self.assertTrue(pathlib.Path(str(old) + ".zip").exists(), "zip 은 남는다")


    def test_tidy_by_end_of_game(self):
        # 경기 결과의 증강과 고른 증강이 모두 같으면 맞게 읽은 그림(카드·상점)만 지운다. 틀리면 그대로 둔다
        import zipfile
        import gamelog
        for eog, match in ((["무한 반복", "취약"], True), (["무한 반복", "도취"], False)):
            base = pathlib.Path(tempfile.mkdtemp())
            rec = gamelog.GameRecorder(base)
            rec.start("Tristana")
            rec.event("picked", {"picked": "무한 반복"})
            rec.event("picked", {"picked": "취약"})
            folder = rec.dir
            for n in ("card_01.png", "shop_02.png", "shopmiss_03.png", "hudarea_04.png"):
                (folder / n).write_bytes(b"x")
            rec.finish()
            self.assertEqual(rec.last_dir, folder)
            self.assertEqual(gamelog.tidy(folder, eog), (match, 2 if match else 0))
            left = sorted(p.name for p in folder.glob("*.png"))
            self.assertEqual(left, ["hudarea_04.png", "shopmiss_03.png"] if match else ["card_01.png", "hudarea_04.png", "shop_02.png", "shopmiss_03.png"])
            ev = json.loads((folder / "events.json").read_text(encoding="utf-8"))
            self.assertEqual((ev[-1]["kind"], ev[-1]["match"]), ("eog", match))
            names = zipfile.ZipFile(str(folder) + ".zip").namelist()
            self.assertEqual(f"{folder.name}/card_01.png" in names, not match)
        self.assertIsNone(gamelog.tidy(base / "없음", ["취약"]))

    def test_tidy_ignores_pick_order(self):
        # 펜타킬 판은 경기 결과에서 펜타킬 증강이 앞쪽 칸에 온다 (2026-11-08 쉬바나: 고른 순서 궁극의 히드라 → 헤비, 결과는 헤비 → 궁극의 히드라)
        import gamelog
        base = pathlib.Path(tempfile.mkdtemp())
        rec = gamelog.GameRecorder(base)
        rec.start("Shyvana")
        rec.event("picked", {"picked": "궁극의 히드라"})
        rec.event("picked", {"picked": "헤비"})
        folder = rec.dir
        rec.finish()
        self.assertEqual(gamelog.tidy(folder, ["헤비", "궁극의 히드라"]), (True, 0))

    def test_augment_self_heal_not_support_tag(self):
        """자기 회복·보호막 증강에는 '회복·보호막'(HEALSHIELD) 태그를 달지 않는다 — 아이템과 같은 규칙.
        2026-11-16 파이크 판: '바다의 영혼'(자기 체력·마나 재생)이 이 태그 때문에 구원을 1순위로 끌어올렸다"""
        import build_data as B
        ally = B.augment_tags("아군에게 사용하는 체력 회복 및 보호막 효과가 30% 증가합니다.", [])
        self.assertIn("HEALSHIELD", ally, "아군을 돕는 증강은 그대로")
        own = B.augment_tags("적에게 피해를 입힌 후 높은 체력 및 마나 재생 효과를 얻는 바다의 영혼을 획득합니다.", [])
        self.assertNotIn("HEALSHIELD", own, "자기 재생은 서포터 태그가 아니다")
        self.assertIn("MANA", own, "다른 태그는 그대로")
        shield = B.augment_tags("전투에서 벗어나면 잠시 동안 보호막을 획득합니다.", [])
        self.assertNotIn("HEALSHIELD", shield, "자기 보호막도 마찬가지")

    def test_tidy_marks_slot_shortfall(self):
        """경기 결과 증강 칸은 6개가 끝이라, 7개를 고른 판은 기록이 맞아도 '다름'이 됐다 (2026-11-15 미스 포츈 판).
        칸이 꽉 찼고 기록에만 있는 증강이 있으면 '칸 모자람'으로 나눈다 (그림은 '다름'과 똑같이 남긴다)"""
        import gamelog
        base = pathlib.Path(tempfile.mkdtemp())
        rec = gamelog.GameRecorder(base)
        rec.start("MissFortune")
        for n in ("전부 다 무너뜨려", "헤비", "조준경 부착", "과충전", "환영 무기", "스래시"):
            rec.event("picked", {"picked": n})
        folder = rec.dir
        (folder / "card_01.png").write_bytes(b"x")
        rec.finish()
        eog = ["헤비", "전부 다 무너뜨려", "조준경 부착", "과충전", "환영 무기"]  # 표시용 칸(3176)이 한 칸을 써서 5개만 남음
        self.assertEqual(gamelog.tidy(folder, eog, slots=6), (False, 0))
        ev = json.loads((folder / "events.json").read_text(encoding="utf-8"))
        self.assertEqual(ev[-1]["kind"], "eog")
        self.assertFalse(ev[-1]["match"])
        self.assertTrue(ev[-1]["shortfall"], "칸 모자람")
        self.assertEqual(ev[-1]["onlyInLog"], ["스래시"])
        self.assertEqual(sorted(p.name for p in folder.glob("*.png")), ["card_01.png"], "그림은 남긴다")

    def test_tidy_real_mismatch_is_not_shortfall(self):
        """경기 결과에만 있는 증강이 있으면 칸이 꽉 찼어도 진짜 '다름'이다"""
        import gamelog
        base = pathlib.Path(tempfile.mkdtemp())
        rec = gamelog.GameRecorder(base)
        rec.start("Lux")
        for n in ("취약", "도취"):
            rec.event("picked", {"picked": n})
        folder = rec.dir
        rec.finish()
        self.assertEqual(gamelog.tidy(folder, ["취약", "무한 반복"], slots=6), (False, 0))
        ev = json.loads((folder / "events.json").read_text(encoding="utf-8"))
        self.assertFalse(ev[-1].get("shortfall"), "경기 결과에만 있는 증강(무한 반복)이 있다")
        # 칸이 남았는데 기록에만 있으면 그것도 진짜 다름 (감지 실패)
        self.assertEqual(gamelog.tidy(folder, ["취약"], slots=3), (False, 0))
        ev = json.loads((folder / "events.json").read_text(encoding="utf-8"))
        self.assertFalse(ev[-1].get("shortfall"), "칸이 남아 있으면 칸 모자람이 아니다")

    def test_eog_slots_counts_filled(self):
        self.assertEqual(desktop.eog_aug_slots({"playerAugment%d" % i: v for i, v in enumerate([3176, 3170, 3116, 1170, 2123, 1029], 1)}), 6)
        self.assertEqual(desktop.eog_aug_slots({"playerAugment1": 1390, "playerAugment2": 0}), 1)
        self.assertEqual(desktop.eog_aug_slots({}), 0)

    def test_eog_names_skip_pentakill_display_augment(self):
        # 2026-11-08 쉬바나·사미라 판: 경기 결과 첫 칸이 3176 (GoH_PentakillAug_Generic, 이름 없는 펜타킬 표시용) →
        # 모르는 번호라 대조를 통째로 건너뛰어 'eog' 기록이 빠졌다
        names = {3170: "헤비", 2141: "궁극의 히드라"}
        stats = {"playerAugment1": 3176, "playerAugment2": 3170, "playerAugment3": 2141, "playerAugment4": 0}
        self.assertEqual(desktop.eog_aug_names(stats, names.get, {3176: "GoH_PentakillAug_Generic"}), ["헤비", "궁극의 히드라"])
        self.assertEqual(desktop.eog_aug_names(stats, names.get, {}), ["헤비", "궁극의 히드라"], "번호표를 못 읽어도")
        self.assertIsNone(desktop.eog_aug_names({"playerAugment1": 9999}, names.get, {}), "정말 모르는 번호면 판정하지 않음")

    def test_eog_before_game_end(self):
        # 경기 결과가 판 끝 처리보다 먼저 와도 (2026-10-18 세나 판: 4초 먼저) 판을 끝낼 때 맞춰 본다
        import gamelog
        base = pathlib.Path(tempfile.mkdtemp())
        rec = gamelog.GameRecorder(base)
        rec.start("Senna")
        rec.event("picked", {"picked": "양손잡이"})
        folder = rec.dir
        (folder / "card_01.png").write_bytes(b"x")
        self.assertIsNone(rec.end_of_game(["양손잡이"]), "아직 기록 중")
        self.assertEqual(rec.finish(), (True, 1))
        self.assertEqual(list(folder.glob("card_*.png")), [])
        self.assertIsNone(rec.end_of_game(["양손잡이"]), "한 판에 한 번만")
        # 보통 순서 (판 끝 → 결과)
        rec.start("Senna")
        rec.event("picked", {"picked": "취약"})
        self.assertIsNone(rec.finish())
        self.assertEqual(rec.end_of_game(["부식"]), (False, 0))

    def test_eog_numbers_in_data(self):
        # 경기 결과의 증강 번호 → 이름 (2026-10-17 트리스타나 판 eog: 1388·1092·2016·1046)
        augs = json.loads((ROOT / "web" / "data.json").read_text(encoding="utf-8"))["augments"]
        by = {a["num"]: a["name"] for a in augs if a.get("num")}
        self.assertEqual([by[n] for n in (1388, 1092, 2016, 1046)], ["무한 반복", "취약", "도취", "지옥불 영혼"])
        src = pathlib.Path(desktop.__file__).read_text(encoding="utf-8")
        self.assertIn("lw.on_eog = on_eog", src)

    def test_shop_text_is_not_augment_text(self):
        # 이름 줄에 잡힌 상점 글자는 못 맞춘 증강 글자가 아니다. 증강 설명 줄은 상점 글자로 보지 않는다
        import augocr
        for t in ("체작할 아이템 선및", "2650", "공격력 75", "활률 25%"):
            self.assertTrue(augocr.SHOP_TEXT.search(t), t)
        for t in ("징수의", "아이팀 핓 지속 피해 효과에 지영다가", "공격력이 20% 증가할니다.", "` 치명하 활률이 25% 증가할니다."):
            self.assertFalse(augocr.SHOP_TEXT.search(t), t)

    def test_perf_line_with_counts(self):
        # 처리 시간 줄에 '횟수'(n 없는 칸)가 있어도 오류 없이 (2026-10-17: KeyError 로 게임 연동이 멈췄다)
        line = desktop.perf_line({"이름 줄": {"n": 3, "avg": 40, "p95": 70, "max": 90}, "횟수": {"상점 키": 21}})
        self.assertIn("이름 줄 3번 평균 40", line)
        self.assertIn("횟수 {'상점 키': 21}", line)

    def test_watcher_survives_game_end_error(self):
        # 판 끝 처리가 실패해도 게임은 끝난 것으로 두고 감시 스레드는 계속 돈다
        w = desktop.LiveWatcher.__new__(desktop.LiveWatcher)
        w.state, w._fails, w._game_key = {"inGame": True}, 2, "x"
        def boom():
            raise KeyError("n")
        w.on_game_end = boom
        orig = desktop._local.open
        desktop._local.open = lambda *a, **k: (_ for _ in ()).throw(OSError("끊김"))
        try:
            with self.assertRaises(KeyError):
                w.poll()
        finally:
            desktop._local.open = orig
        self.assertEqual(w.state, {"inGame": False})
        src = pathlib.Path(desktop.__file__).read_text(encoding="utf-8")
        self.assertIn("self.state = {\"inGame\": False, \"error\"", src)

    def test_slow_live_logged_in_game(self):
        # 게임 화면이 멈춘 때와 맞춰 보려고 게임 정보 응답이 늦은 시각을 남긴다 (2026-11-01 '아무 때나 자주 멈춤')
        got = []
        class Rec:
            active = True
            def event(self, kind, data=None, dedupe=False):
                got.append((kind, data))
        w = desktop.LiveWatcher.__new__(desktop.LiveWatcher)
        w.rec, w.state = Rec(), {"inGame": True, "gameTime": 312.4}
        w._slow_live(time.time() - 0.8)
        w._slow_live(time.time() - 0.05)  # 평소 응답은 남기지 않는다
        w.state = {"inGame": False}
        w._slow_live(time.time() - 3)  # 게임 밖(끝나며 끊김)은 남기지 않는다
        self.assertEqual(len(got), 1)
        self.assertEqual(got[0][0], "slow")
        self.assertEqual(got[0][1]["what"], "게임 정보")
        self.assertEqual(got[0][1]["gameTime"], 312)
        self.assertGreaterEqual(got[0][1]["ms"], 800)

    def test_slow_grab_logged(self):
        # 화면 잡기가 느린 순간만 기록한다 (평소 20ms 안팎)
        import ctypes, types
        import augocr
        got = []
        class Rec:
            def event(self, kind, data=None, dedupe=False):
                got.append((kind, data))
        rd = augocr.Reader.__new__(augocr.Reader)
        rd.rec = Rec()
        cap = augocr._Capture.__new__(augocr._Capture)
        cap.ct = ctypes
        delay = [0.0]
        def blit(*a):
            time.sleep(delay[0])
        noop = lambda *a: 1
        cap.u = types.SimpleNamespace(GetDC=noop, ReleaseDC=noop)
        cap.g = types.SimpleNamespace(CreateCompatibleDC=noop, CreateCompatibleBitmap=noop, SelectObject=noop,
                                      BitBlt=blit, StretchBlt=blit, SetStretchBltMode=noop, GetDIBits=noop,
                                      DeleteObject=noop, DeleteDC=noop)
        cap.on_slow = rd._slow_grab
        cap.grab(0, 0, 4, 2)
        self.assertEqual(got, [])
        delay[0] = (augocr.SLOW_GRAB_MS + 50) / 1000
        cap.grab(0, 0, 4, 2)
        self.assertEqual(len(got), 1)
        self.assertEqual(got[0][0], "slow")
        self.assertEqual(got[0][1]["what"], "화면 잡기")
        self.assertEqual(got[0][1]["size"], [4, 2])

class LowResource(unittest.TestCase):
    def test_one_mode_low_resource(self):
        # 모드는 하나: 게임 중 CPU 상한이 게임 밖보다 낮고, 화면 엔진은 저사양 옵션
        self.assertFalse(hasattr(desktop, "light_mode"))
        self.assertLess(desktop.CPU_CAP["game"], desktop.CPU_CAP["idle"])
        self.assertIn("--disable-gpu", desktop.WEBVIEW2_ARGS)

    def test_child_priority_safe(self):
        # 화면 엔진 우선순위 바꾸기: 윈도우가 아니면 아무것도 안 하고 0, 게임 시작·끝에 연결돼 있다
        if sys.platform != "win32":
            self.assertEqual(desktop.child_priority(True), 0)
        from pathlib import Path
        src = Path(desktop.__file__).read_text(encoding="utf-8")
        self.assertIn("child_priority(True)", src)
        self.assertIn("child_priority(False)", src)


class LocalWad(unittest.TestCase):
    """tools/local_wad.py: 커뮤니티드래곤 대조. 직접 만든 작은 파일로 본다."""

    def setUp(self):
        try:
            import xxhash  # noqa: F401
            import zstandard  # noqa: F401
        except ImportError:
            self.skipTest("xxhash·zstandard 없음")
        sys.path.insert(0, str(ROOT / "tools"))
        import local_wad
        self.L = local_wad
        self.names = local_wad.Names.__new__(local_wad.Names)
        self.names.fnv = {}

    def make_bin(self, value=1.5):
        import struct
        L, P = self.L, struct.pack

        def field(name, t, raw):
            return P("<IB", L.fnv1a(name), t) + raw

        inner = field("x", L.S32, P("<i", 7))
        mtx = P("<16f", *[1.0 if i % 5 == 0 else 0.0 for i in range(16)])
        fields = [
            field("mValue", L.F32, P("<f", value)),
            field("name", L.STRING, P("<H", 3) + b"abc"),
            field("ids", L.LIST, P("<BII", L.U32, 12, 2) + P("<II", 1, 2)),
            field("bones", L.MAP, P("<BBII", L.U32, L.STRING, 7, 1) + P("<I", 60) + P("<H", 1) + b"x"),
            field("transform", L.MTX44, mtx),
            field("sub", L.EMBED, P("<IIH", L.fnv1a("Inner"), 4 + 2 + len(inner), 1) + inner),
            field("nothing", L.POINTER, P("<I", 0)),
            field("ref", L.LINK, P("<I", L.fnv1a("Test/Other"))),
        ]
        body = P("<IH", L.fnv1a("Test/Entry"), len(fields)) + b"".join(fields)
        return b"PROP" + P("<III", 3, 0, 1) + P("<I", L.fnv1a("TestClass")) + P("<I", len(body)) + body

    CD = {"Test/Entry": {"mValue": 1.5, "name": "abc", "ids": [1, 2], "bones": {"60": "x"},
                         "transform": [[1.0, 0.0, 0.0, 0.0], [0.0, 1.0, 0.0, 0.0], [0.0, 0.0, 1.0, 0.0], [0.0, 0.0, 0.0, 1.0]],
                         "sub": {"x": 7, "__type": "Inner"}, "ref": "Test/Other", "__type": "TestClass"},
          "__linked": []}

    def test_wad_and_bin_match_cdragon(self):
        import struct
        import zstandard
        L = self.L
        data = self.make_bin()
        comp = zstandard.ZstdCompressor().compress(data)
        head = b"RW\x03\x04" + b"\0" * 256 + b"\0" * 8 + struct.pack("<I", 1)
        off = len(head) + 32
        toc = struct.pack("<QIIIBBHQ", L.xxh64("data/test.bin"), off, len(comp), len(data), 3, 0, 0, 0)
        d = pathlib.Path(tempfile.mkdtemp())
        (d / "t.wad.client").write_bytes(head + toc + comp)
        w = L.Wad(d / "t.wad.client")
        self.assertTrue(w.has("DATA/Test.bin"))  # 경로는 대소문자 무시
        entries = L.parse_bin(w.read("data/test.bin"))
        self.assertEqual(L.compare(entries, self.CD, self.names), [])
        named = L.named(entries, self.names)
        self.assertEqual(named["{%08x}" % L.fnv1a("Test/Entry")]["{%08x}" % L.fnv1a("bones")], {"60": "x"})

    def test_compare_finds_difference(self):
        L = self.L
        diffs = L.compare(L.parse_bin(self.make_bin(2.25)), self.CD, self.names)
        self.assertEqual(len(diffs), 1)
        self.assertIn("2.25 ≠ 1.5", diffs[0])
        cd = copy.deepcopy(self.CD)
        cd["Test/New"] = {"__type": "TestClass"}
        self.assertIn("항목이 게임 파일에 없음", L.compare(L.parse_bin(self.make_bin()), cd, self.names)[-1])


class OfficialItems(unittest.TestCase):
    """라이엇 공식 추천 아이템 (챔피언 데이터 ItemRecommendationOverrideSet): 칼바람 우선, 없으면 일반 게임"""

    def test_aram_first_then_classic(self):
        def ov(map_id, mode, ranges):
            return {"mOverrideContexts": [{"mMapID": map_id, "mModeNameStringId": mode}],
                    "mRecItemRanges": [{"items": [f"Items/{i}" for i in r]} for r in ranges]}
        b = {"{1}": {"__type": "ItemRecommendationOverrideSet", "mOverrides": [
            ov(11, "CLASSIC", [["6631"], ["3047"]]), ov(30, "cherry", [["223177"]]),
            ov(12, "ARAM", [["6655", "6653"], ["3020"], ["4645", "Items/Bad"], []])]},
             "{2}": {"__type": "SpellObject"}}
        self.assertEqual(B.official_items(b), {"mode": "ARAM", "ranges": [["6655", "6653"], ["3020"], ["4645"]]})
        del b["{1}"]["mOverrides"][2]
        self.assertEqual(B.official_items(b)["mode"], "CLASSIC")
        self.assertIsNone(B.official_items({"{2}": {"__type": "SpellObject"}}))


class MatchHistory(unittest.TestCase):
    """클라이언트 전적: 이름·계정을 버리고 10명 증강·아이템·승패만, 점수판에서 읽은 적 증강과 정답 대조"""

    GAME = {"gameId": 7, "gameMode": "KIWI", "gameVersion": "16.20", "gameDuration": 900, "gameCreation": 1,
            "participantIdentities": [{"participantId": 1, "player": {"puuid": "me-puuid", "gameName": "나", "summonerName": "나"}},
                                      {"participantId": 2, "player": {"puuid": "x", "gameName": "적", "summonerName": "적"}}],
            "participants": [
                {"participantId": 1, "teamId": 100, "championId": 222,
                 "stats": {"win": True, "playerAugment1": 1205, "playerAugment2": 0, "item0": 3031, "item1": 0, "kills": 3}},
                {"participantId": 2, "teamId": 200, "championId": 67,
                 "stats": {"win": False, "playerAugment1": 1141, "playerAugment2": 1002, "playerAugment3": 1205, "item0": 3153}}]}

    def test_redact_match_drops_identity(self):
        m = lcu.redact_match(self.GAME, "me-puuid")
        s = json.dumps(m, ensure_ascii=False)
        for bad in ("puuid", "나", "적", "gameName", "summonerName"):
            self.assertNotIn(bad, s)
        self.assertEqual([p["me"] for p in m["players"]], [True, False])
        self.assertEqual(m["players"][0]["augments"], [1205])
        self.assertEqual(m["players"][0]["items"], [3031])
        self.assertEqual(m["players"][1]["augments"], [1141, 1002, 1205])
        self.assertFalse(any(p["me"] for p in lcu.redact_match(self.GAME, None)["players"]), "내 puuid 를 모르면 표시 안 함")

    def test_board_check(self):
        m = lcu.redact_match(self.GAME, "me-puuid")
        nums = {1205: "ARAM_ADAPt", 1141: "ARAM_AllForYou", 1002: "ARAM_ApexInventor"}
        res = desktop.board_check({"vayne": ["ARAM_AllForYou", "Wrong"]}, m, {222: "Jinx", 67: "Vayne"}, nums)
        self.assertEqual(res, {"right": 1, "wrong": [["Vayne", "Wrong"]], "missed": 2, "truth": 3}, "적 팀만, 챔피언 id 대소문자 무시")
        self.assertIsNone(desktop.board_check({}, lcu.redact_match(self.GAME, None), {}, nums), "내 칸을 모르면 판정 안 함")

    def test_fetch_match_after_game(self):
        # 경기 결과(eog)를 받은 판은 전적 상세를 기다렸다가 on_match. 기록이 꺼져 있으면 파일은 안 남긴다
        d = pathlib.Path(tempfile.mkdtemp())
        w = desktop.LcuWatcher(d)
        w.record = False
        got = []
        w.on_match = got.append
        game = self.GAME

        class Fake:
            calls = 0

            def req(self, method, path, body=None):
                return Measure.EOG

            def match(self, gid):
                Fake.calls += 1
                if Fake.calls == 1:
                    return {"players": []}  # 아직 안 올라옴
                return lcu.redact_match(game, "me-puuid")
        w.client = Fake()
        w.save_eog()
        self.assertEqual(w._match_wait[0], 123)
        w.fetch_match()
        self.assertEqual(got, [], "아직 안 올라왔으면 다음에 다시")
        w.fetch_match()
        self.assertEqual(len(got), 1)
        self.assertIsNone(w._match_wait)
        self.assertEqual(list(d.glob("*.json")), [], "기록이 꺼져 있으면 파일 없음")
        w._match_wait = (5, time.time() - desktop.MATCH_WAIT - 1)
        w.fetch_match()
        self.assertIsNone(w._match_wait, "너무 오래 기다리면 그만")


class ItemAttackCount(unittest.TestCase):
    """크라켄 학살자: '세 번째 기본 공격마다'(한글 숫자)를 평타마다로, 최대값을 평소 값으로 쓰던 것 (게임 데이터 근거로만 고친다)"""

    SPELL = {"mSpellCalculations": {"MaximumDamage": {"mMultiplier": {"mDataValue": "MaxAmpNumber"}, "mModifiedGameCalculation": "DamageAmount"}}}

    def test_kraken(self):
        e = {"kind": "physical", "name": "MaximumDamage", "base": [0], "lvl": [262.5, 350], "trigger": {"type": "onhit", "from": "적중 시"}}
        B.fix_attack_count(e, self.SPELL, {"AttackCount": 3.0, "MaxAmpNumber": 1.75})
        self.assertEqual(e["trigger"]["type"], "attacks")
        self.assertEqual(e["trigger"]["n"], 3)
        self.assertEqual(e["lvl"], [150.0, 200.0])
        self.assertEqual(e["name"], "DamageAmount")
        self.assertIn("1.75", e["assume"])

    def test_untouched_without_data(self):
        # 구인수의 격노검처럼 AttackCount 가 없으면 적중 시 그대로 (설명에 '세 번째'가 있어도)
        e = {"kind": "magic", "name": "OnHitDamage", "base": [30], "trigger": {"type": "onhit"}}
        B.fix_attack_count(e, {"mSpellCalculations": {}}, {"OnHitDamage": 30})
        self.assertEqual(e, {"kind": "magic", "name": "OnHitDamage", "base": [30], "trigger": {"type": "onhit"}})

    def test_data_json_kraken(self):
        d = json.loads((ROOT / "web" / "data.json").read_text(encoding="utf-8"))
        it = next(i for i in d["items"] if i["id"] == "6672")
        tr = it["effects"][0]["trigger"]
        self.assertEqual((tr["type"], tr.get("n")), ("attacks", 3), "받은 데이터에도 반영")


class OverlayStates(unittest.TestCase):
    """안정화 기획서 3장 상태별 표시: 증강 선택 > 상점 열림 > 죽음 > 전투 (2026-10-19 외부 테스터 제보 UX-01·04·05·06)"""

    HUD = ["다음 구매: 리치베인 > 공허의 지팡이", "적 회복 많음 → 치유 감소", "산 아이템: 루덴의 메아리 ✅"]
    CARDS = [{"name": "무한 반복", "label": "애매", "tier": "C", "reason": "x"}, None, None]
    TIMERS = [{"id": "x", "name": "퀸카", "kind": "auto", "period": 30, "base": 0}]

    def test_picking_shows_cards_only(self):
        import overlay
        p = {"cards": self.CARDS, "hud": self.HUD, "shop": {"left": 0.2}, "timers": self.TIMERS,
             "swap": {"sell": "1", "buy": "2"}}
        self.assertEqual([k for k, *_ in overlay.layout(p, 1920, 1080)], ["card"], "증강 선택 중엔 카드 평가만 (상자·바꾸기·쿨타임 숨김)")
        self.assertEqual([k for k, *_ in overlay.layout({**p, "cards": [None] * 3}, 1920, 1080)], ["hud", "swap", "timers"])

    def test_box_limits_and_presets(self):
        import overlay
        long = ["적 회복 많음 " + "가" * 80] + [f"줄 {i}" for i in range(12)]  # '→' 없는 정보 줄은 자른다
        items = overlay.layout({"hud": long, "shop": {"left": 0.2}}, 1920, 1080)
        lines = items[0][3][0]
        self.assertEqual(len(lines), overlay.HUD_MAX_LINES)
        self.assertTrue(lines[0].endswith("…") and len(lines[0]) == overlay.HUD_MAX_CHARS)
        # 오른쪽 가운데: 죽어 있을 때(상점 닫힘)는 오른쪽, 상점이 열려 있으면 상점 창과 겹쳐 왼쪽 위로 (피드백 #19)
        r = overlay.layout({"hud": self.HUD, "shop": "dead", "dead": True, "boxPos": "right-middle"}, 1920, 1080)[0]
        self.assertEqual((r[1], r[2], r[3][1]), (1920 - 16, int(1080 * 0.30), "ne"))
        r = overlay.layout({"hud": self.HUD, "shop": {"left": 0.2}, "boxPos": "right-middle"}, 1920, 1080)[0]
        self.assertEqual((r[1], r[3][1]), (overlay.BOX_X, "nw"))
        d = overlay.layout({"hud": self.HUD, "shop": {"left": 0.2}, "boxPos": "없는 자리"}, 1920, 1080)[0]
        self.assertEqual((d[1], d[3][1]), (overlay.BOX_X, "nw"), "모르는 자리면 기본(왼쪽 위)")


class CardsAndBox0150(unittest.TestCase):
    """2026-10-19 퀸 판(v0.1.49): 첫 선택지 이름 하나를 못 읽음 · 닫힌 뒤 카드가 남음 · 죽었을 때 상자가 '나오다 마는' 모양"""

    def test_reread_missing_card_name(self):
        import augocr
        r = augocr.Reader(lambda: None, lambda: [])
        m = augocr.Matcher(["궁극의 각성", "최상급 조준경 부착", "주문 분산"])
        grabs = []

        class Cap:
            def grab(self, x, y, w, h, tw=None, th=None):
                grabs.append((x, y, w, h, tw, th))
                return b""

        class Ocr:
            def words(self, img, w, h):
                return [("주문", 10, 5, 40, 20), ("분산", 60, 5, 40, 20), ("피해량", 30, 60, 50, 15)]
        gw, gh = 2520, 1575
        offers = [("궁극의 각성", 0.291 * gw, 0.40 * gh), ("최상급 조준경 부착", 0.504 * gw, 0.40 * gh)]
        got = r.reread_cards(Cap(), Ocr(), (0, 0, gw, gh), offers, m, {"궁극의 각성": 1.0, "최상급 조준경 부착": 1.0})
        self.assertEqual([n for n, *_ in got], ["궁극의 각성", "최상급 조준경 부착", "주문 분산"])
        self.assertEqual(len(grabs), 1, "못 읽은 칸 하나만")
        self.assertEqual(grabs[0][4], grabs[0][2] * 2, "2배로 키워 읽는다")
        self.assertEqual(r._counts.get("이름 다시 읽어 찾음"), 1)

    def test_reread_budget_not_spent_before_screen(self):
        """선택 화면 전 조각 글자(0~1개)로 다시 읽어도 화면이 뜬 뒤 빈 칸 다시 읽기 횟수는 남는다 (피드백 #7)"""
        import augocr
        r = augocr.Reader(lambda: None, lambda: [])
        r.selection_likely = lambda: True
        m = augocr.Matcher(["궁극의 각성", "최상급 조준경 부착", "주문 분산"])

        class Cap:
            def grab(self, *a):
                return b""

        class Ocr:
            def words(self, img, w, h):
                return [("주문", 10, 5, 40, 20), ("분산", 60, 5, 40, 20)]
        gw, gh = 1440, 900
        for _ in range(5):  # 조각 하나만 읽힌 회차 (증강 레벨을 찍고 고르기 전)
            r._verified = set()
            r.reread_cards(Cap(), Ocr(), (0, 0, gw, gh), [("궁극의 각성", 0.29 * gw, 0.41 * gh)], m, {"궁극의 각성": 0.8})
        self.assertEqual(r._reread_n, 0, "화면 전 조각으로는 횟수를 안 쓴다")
        offers = [("궁극의 각성", 0.291 * gw, 0.41 * gh), ("최상급 조준경 부착", 0.504 * gw, 0.41 * gh)]
        got = r.reread_cards(Cap(), Ocr(), (0, 0, gw, gh), offers, m, {"궁극의 각성": 1.0, "최상급 조준경 부착": 1.0})
        self.assertEqual(len(got), 3)

    def test_press_below_cards_only_guesses_the_same_column(self):
        """누른 자리가 선택 화면 판 안인데 카드가 아니면, 손을 옮긴 '지금 자리'로 옆 칸을 고르지 않는다 (v0.1.96 P1).
        2026-11-29 자헨 판: 2번·3번 카드 사이 틈 아래(0.705, 0.742)를 누르고 손을 3번 카드 쪽으로 옮겼는데
        그것이 3번 클릭이 되어, 1.5초 뒤 실제로 누른 2번 카드(화염 낙인)가 '처음 온 클릭'에 졌다.
        2026-11-29 판테온 판처럼 누른 자리와 지금 자리가 같은 칸이면 그대로 짐작한다"""
        import augocr
        pos = {"xs": [0.3931, 0.6062, 0.8194], "nameY": 0.4019}
        slot, rr, guess, weak = augocr.click_target(pos, (0.821, 0.594), (0.705, 0.742), [True, True, False])
        self.assertEqual((slot, rr, guess), (None, None, None), "틈을 누르고 옆 칸으로 옮긴 것은 근거가 아니다")
        self.assertTrue(weak)
        pos2 = {"xs": [0.29, 0.50, 0.71], "nameY": 0.4019}
        slot, rr, guess, weak = augocr.click_target(pos2, (0.737, 0.562), (0.711, 0.678), [True, True, True])
        self.assertEqual((slot, rr, guess, weak), (None, None, 2, False), "같은 칸 아래를 눌렀으면 그 칸으로 짐작")
        slot, rr, guess, weak = augocr.click_target(pos2, (0.50, 0.45), (0.50, 0.45), [False, False, False])
        self.assertEqual((slot, rr, guess, weak), (1, None, None, False), "카드를 바로 누른 것은 그대로 확실")
        slot, rr, guess, weak = augocr.click_target(pos2, (0.71, 0.71), (0.71, 0.71), [False, False, False])
        self.assertEqual((slot, rr, guess, weak), (None, 2, None, False), "새로고침 버튼은 그대로 새로고침")

    def test_reroll_click_marks_slot_and_clears_old_name(self):
        """새로고침 버튼 클릭 → 그 칸 '새로고침 씀', 새 이름을 읽기 전엔 옛 카드 평가를 남기지 않는다 (피드백 #7·#9)"""
        import augocr
        t = augocr.Tracker()
        pos = {"xs": [0.29, 0.50, 0.71], "nameY": 0.41}
        t.feed(["가", "나", "다"], pos)
        self.assertEqual(augocr.reroll_at(pos, 0.71, 0.71), 2, "1440×900 영상의 새로고침 버튼 높이")
        self.assertIsNone(augocr.reroll_at(pos, 0.71, 0.50), "카드 몸통은 새로고침 아님")
        seq = t.state["seq"]
        t.reroll(2)
        self.assertEqual(t.state["rerolled"], [False, False, True])
        self.assertEqual(t.state["offers"], ["가", "나", None], "누르는 즉시 옛 이름 '다'를 지운다")
        self.assertGreater(t.state["seq"], seq)
        t.feed(["가", "나", "다"], pos)  # 새로고침 연출 중 옛 카드가 다시 읽힘
        self.assertEqual(t.state["offers"], ["가", "나", None], "연출 중 옛 이름은 무시")
        t.feed(["가", "나", None], pos)  # 새 카드 이름을 아직 못 읽음
        self.assertEqual(t.state["offers"], ["가", "나", None])
        t.feed(["가", "나", "라"], pos)
        self.assertEqual(t.state["offers"], ["가", "나", "라"])
        self.assertEqual(t.state["rerolled"], [False, False, True], "같은 선택 화면에선 그대로")
        # 설명 창이 가린 칸(새로고침 안 함)은 예전처럼 같은 선택지로
        seq = t.state["seq"]
        t.feed([None, "나", "라"], pos)
        self.assertEqual(t.state["seq"], seq)
        # 닫히면 새로
        t.feed(None)
        t.feed(None)
        self.assertEqual(t.state["rerolled"], [False, False, False])

    def test_reroll_all_then_pick_unread_slot_is_unknown(self):
        """2026-10-20 v0.1.55 신드라 판: 세 칸 다 새로고침 → 새 이름 1개('처형 시간')만 읽힘 → 첫 칸 클릭.
        예전엔 옛 이름 '마법 명사수'로 골랐다고 기록했다. 이제 읽힌 칸은 채우고, 못 읽은 칸을 고르면 '못 정함'"""
        import augocr
        t = augocr.Tracker()
        pos = {"xs": [0.29, 0.50, 0.71], "nameY": 0.41}
        t.feed(["마법 명사수", "신난다!", "범람"], pos)
        for i in (1, 2, 0):
            t.reroll(i)
        self.assertEqual(t.state["offers"], [None, None, None])
        self.assertTrue(t.update_slot(1, "처형 시간"), "이름 하나만 읽혀도 빈 칸이면 채운다")
        self.assertFalse(t.update_slot(0, "마법 명사수"), "연출 중 옛 이름으로는 안 채운다")
        self.assertEqual(t.state["offers"], [None, "처형 시간", None])
        t.click(0)
        t.feed(None)
        t.feed(None)
        self.assertEqual(t.state["pickSeq"], 1)
        self.assertIsNone(t.state["picked"], "새 이름을 못 읽은 칸은 옛 이름으로 고르지 않는다")
        # 읽힌 칸을 골랐으면 그 이름
        t = augocr.Tracker()
        t.feed(["마법 명사수", "신난다!", "범람"], pos)
        t.reroll(1)
        t.update_slot(1, "처형 시간")
        t.click(1)
        t.feed(None)
        t.feed(None)
        self.assertEqual(t.state["picked"], "처형 시간")

    def test_shop_button_click(self):
        """닫힌 상점: 아래 골드 버튼 클릭이면 바로 상점을 읽는다 (피드백 #10). 게임 창 1440×900 이 화면 (240, 90) 에"""
        import augocr
        rect = (240, 90, 1440, 900)
        self.assertTrue(augocr.shop_button_at(rect, (240 + int(1440 * 0.62), 90 + int(900 * 0.98))))
        self.assertFalse(augocr.shop_button_at(rect, (240 + 720, 90 + 450)), "화면 가운데 클릭은 아님")

    def test_dead_box_shows_next_buy_and_buy_now(self):
        import overlay
        hud = ["다음 구매: 삼위일체(만드는 중) > 크라켄 학살자 > 몰락한 왕의 검", "💰 지금 탐식의 망치 (1100G)",
               "적 구성 추정: 마법 45% · 물리 55%", "고른 증강: 최상급 조준경 부착"]
        items = overlay.layout({"hud": hud, "shop": "dead"}, 2520, 1575)
        self.assertEqual(items[0][3][0], hud[:2], "다음 구매 + 지금 살 것 (적 조언 등은 상점 창에서)")
        self.assertEqual(overlay.hud_fit(hud)[0], hud[0], "다음 구매 줄은 자르지 않는다 (아이템마다 나눠 그린다)")
        self.assertEqual([t for t, _ in overlay.hud_lines(hud[:1])][-1], "3. 몰락한 왕의 검")

    def test_no_cards_without_position_after_close(self):
        import overlay

        class Ov:
            preview = False

            def update(self, p):
                self.p = p

        class Reader:
            state = {"shop": None, "offers": None, "pos": None}
        api = desktop.Api.__new__(desktop.Api)
        api._ov, api._rec, api._reader, api._settings = Ov(), None, Reader(), {}
        api._cards, api._cards_seq = {"선택지": 0, "3장 읽음": 0, "라벨 3장": 0, "평가 없음": 0}, None
        api.set_overlay({"cards": [{"name": "검을 뽑아라", "label": "추천"}, None, None], "hud": []})
        self.assertEqual(api._ov.p["cards"], [None] * 3, "선택 화면이 닫혔으면 기본 위치에 카드를 그리지 않는다")
        self.assertEqual(overlay.layout(api._ov.p, 1920, 1080), [])


class BoxDetail(unittest.TestCase):
    """상자 '간단히/자세히' 설정 (2026-10-19 사용자 요청, 기본 간단히). 증강 선택 중 카드만은 둘 다 그대로"""

    HUD = ["다음 구매: 삼위일체 > 크라켄 학살자 > 몰락한 왕의 검", "💰 지금 탐식의 망치 (1100G)",
           "적 회복 많음 (코그모·아칼리) → 치유 감소: 필멸자의 운명 또는 처형인의 대검(부품 800G)", "고른 증강: 최상급 조준경 부착"]

    def test_dead_simple_vs_detail(self):
        import overlay
        simple = overlay.layout({"hud": self.HUD, "shop": "dead", "boxDetail": "simple"}, 1920, 1080)[0][3][0]
        auto = overlay.layout({"hud": self.HUD, "shop": "dead"}, 1920, 1080)[0][3][0]
        self.assertEqual(auto, overlay.hud_fit(self.HUD)[:3], "보통: 다음 구매 + 지금 살 것 + 가장 중요한 적 대응 1줄 (치유 감소)")
        detail = overlay.layout({"hud": self.HUD, "shop": "dead", "boxDetail": "detail"}, 1920, 1080)[0][3][0]
        self.assertEqual(simple, self.HUD[:2])
        self.assertEqual(detail, self.HUD, "자세히: 죽어 있을 때도 상세, 글자도 안 자른다")
        picking = overlay.layout({"hud": self.HUD, "shop": "dead", "boxDetail": "detail", "cards": [{"name": "x"}, None, None]}, 1920, 1080)
        self.assertEqual([k for k, *_ in picking], ["card"], "증강 고를 땐 자세히여도 카드만")

    def test_confirmation_lines_only_in_detail(self):
        """산 아이템·고른 증강은 '자세히'에서만 (v0.1.96 P5: 게임 시야 확보)"""
        import overlay
        hud = self.HUD[:3]
        more = ["산 아이템: 삼위일체 ✅", "고른 증강: 최상급 조준경 부착"]
        pay = {"hud": hud, "hudMore": more, "shop": "dead"}
        auto = overlay.layout({**pay}, 1920, 1080)[0][3][0]
        detail = overlay.layout({**pay, "boxDetail": "detail"}, 1920, 1080)[0][3][0]
        self.assertNotIn(more[0], auto, "평소에는 확인용 줄이 상자에 없다")
        self.assertNotIn(more[1], auto)
        self.assertEqual(detail, hud + more, "자세히에서는 뒤에 붙는다 (정보가 사라지지 않는다)")

    def test_setting_api(self):
        api = desktop.Api.__new__(desktop.Api)
        api._settings = desktop.Settings.__new__(desktop.Settings)
        api._settings.path, api._settings.v = None, {}
        api._settings.set = lambda **kw: api._settings.v.update(kw)
        api._settings.get = lambda k, d=None: api._settings.v.get(k, d)
        self.assertTrue(api.set_box_detail("detail"))
        self.assertFalse(api.set_box_detail("huge"))
        self.assertEqual(api._settings.get("box_detail"), "detail")


class CompactBox(unittest.TestCase):
    """죽어 있을 때 짧은 상자는 글자에 맞춰 작게 (큰 상자 크기를 이어받지 않는다, 2026-10-19 사용자 지적)"""

    def test_compact_box_fits_text(self):
        import overlay
        hud = ["다음 구매: 삼위일체 > 크라켄 학살자 > 몰락한 왕의 검", "💰 지금 탐식의 망치 (1100G)"] + [f"조언 {i}" for i in range(5)]
        rect = lambda c: [v for v in c.items.values() if len(v) == 4][0]
        c = FakeCanvas()
        overlay.draw(c, {"hud": hud, "shop": {"left": 0.2}}, 1920, 1080)
        big = rect(c)
        overlay.draw(c, {"hud": hud, "shop": "dead"}, 1920, 1080)
        small = rect(c)
        self.assertLess(small[2] - small[0], big[2] - big[0], "폭: 글자 폭만큼")
        self.assertLess(small[3] - small[1], big[3] - big[1], "높이: 앞서 본 큰 상자 높이를 이어받지 않는다")


class BoxNoObstruct(unittest.TestCase):
    """상자는 어떤 설정에서도 게임을 가리지 않는다 (2026-10-19 사용자): 아래 끝 한도 · 죽음 정보 창 피하기"""

    def test_detail_stops_at_bottom_limit(self):
        import overlay
        hud = ["다음 구매: 가 > 나 > 다"] + [f"조언 {i} → 무엇" for i in range(11)]
        c = FakeCanvas()
        overlay.draw(c, {"hud": hud, "shop": {"left": 0.2}, "boxDetail": "detail", "boxPos": "left-middle"}, 1920, 1080)
        texts = [v for v in c.items.values() if len(v) == 3]
        self.assertLessEqual(max(y for _, y, _ in texts), 1080 * overlay.BOX_MAX_BOTTOM, "채팅(60~77%) 위에서 멈춘다")
        self.assertEqual(texts[-1][2], "…", "넘는 줄은 … 로")
        rect = [v for v in c.items.values() if len(v) == 4][0]
        self.assertLessEqual(rect[3], 1080 * overlay.BOX_MAX_BOTTOM + 30)

    def test_remembered_height_stays_above_limit(self):
        # 살아서 상점을 열 때 기억한 큰 상자 높이를, 죽은 채 상점을 열 때(0.30 에서 시작) 그대로 쓰면 배경이 채팅까지 내려왔다 (2026-10-23 점검)
        import overlay
        hud = ["다음 구매: 가 > 나 > 다"] + [f"조언 {i} → 무엇" for i in range(11)]
        c = FakeCanvas()
        overlay.draw(c, {"hud": hud, "shop": {"left": 0.2}, "boxDetail": "detail"}, 1920, 1080)
        c2 = FakeCanvas()
        c2.hud_tall = c.hud_tall
        overlay.draw(c2, {"hud": hud, "shop": {"left": 0.2}, "dead": True, "boxDetail": "detail"}, 1920, 1080)
        rect = [v for v in c2.items.values() if len(v) == 4][0]
        self.assertLessEqual(rect[3], 1080 * overlay.BOX_MAX_BOTTOM + 8, "배경도 아래 끝 한도 안에")

    def test_dead_box_below_death_recap(self):
        import overlay
        for mode in ("auto", "simple", "detail"):
            it = overlay.layout({"hud": ["다음 구매: 가"], "shop": "dead", "boxDetail": mode}, 1920, 1080)[0]
            self.assertGreaterEqual(it[2], int(1080 * overlay.DEAD_Y), mode)
        shop = overlay.layout({"hud": ["다음 구매: 가"], "shop": {"left": 0.2}}, 1920, 1080)[0]
        self.assertEqual(shop[2], int(1080 * overlay.BOX_Y), "상점 창이 열렸을 땐 원래 자리")
        # 죽은 채 상점을 열어도 죽음 정보 창 밑 (2026-10-20 피드백 #19: 상점 인식 값이 먼저라 창을 덮었다)
        both = overlay.layout({"hud": ["다음 구매: 가"], "shop": {"left": 0.2}, "dead": True}, 1920, 1080)[0]
        self.assertGreaterEqual(both[2], int(1080 * overlay.DEAD_Y))

    def test_box_follows_live_state(self):
        """그릴 때의 상점·죽음으로 상자를 정한다 (피드백 #11: 상점을 닫거나 부활해도 화면이 다시 보낼 때까지 상자가 남았다)"""
        import overlay
        sent = {"hud": ["다음 구매: 가"], "shop": {"left": 0.3}, "box": "shop"}  # 보낼 땐 상점이 열려 있었다
        self.assertFalse(overlay.layout(overlay.with_live(sent, {"shop": None, "dead": False}), 1920, 1080), "닫히고 살아 있으면 상자 없음")
        dead = overlay.layout(overlay.with_live(sent, {"shop": None, "dead": True}), 1920, 1080)
        self.assertEqual(dead[0][0], "hud")
        self.assertTrue(overlay.layout(overlay.with_live({"hud": ["다음 구매: 가"]}, {"shop": {"left": 0.3}, "dead": False}), 1920, 1080),
                        "보낼 땐 닫혀 있었어도 지금 열려 있으면 띄운다")
        self.assertEqual(overlay.with_live({"shop": "preview"}, {"shop": None})["shop"], "preview", "미리 보기는 그대로")
        # 아이템을 산 직후(화면이 box="bought" 로 6초 보냄): 상점 글자 인식을 못 해도 상자를 띄운다 (2026-10-24 베이가 판)
        bought = {"hud": ["다음 구매: 가"], "box": "bought"}
        self.assertTrue(overlay.layout(overlay.with_live(bought, {"shop": None, "dead": False}), 1920, 1080), "산 직후 상자")
        self.assertFalse(overlay.layout(overlay.with_live({"hud": ["다음 구매: 가"], "box": None}, {"shop": None, "dead": False}), 1920, 1080),
                         "화면이 6초 뒤 지우면 상자 없음")
        # 오른쪽 가운데 자리는 상점이 열려 있으면 상점 창과 겹쳐 왼쪽 위로
        r = overlay.layout({"hud": ["다음 구매: 가"], "shop": {"left": 0.3}, "boxPos": "right-middle"}, 1440, 900)[0]
        self.assertLess(r[1], 1440 / 2)

    def test_hud_keeps_item_names(self):
        """살 아이템이 든 조언 줄은 자르지 않고, 컬러 이모지는 기호로 (피드백 #20)"""
        import overlay
        line = "적 마법 80% → 마법 저항 우선: 멜모셔스의 아귀 · 관통: 도미닉 경의 인사 · 세릴다의 원한"
        self.assertEqual(overlay.hud_fit([line]), [line])
        self.assertEqual(overlay.hud_text("산 아이템: 정수 약탈자 ✅"), "산 아이템: 정수 약탈자 ✔")



class OcrRetry(unittest.TestCase):
    """카드 이름 다시 읽기 조건 넓히기 (외부 의견 2026-10-19: 3개 중 2개 읽었을 때만이면 부족)"""

    NAMES = ["궁극의 각성", "최상급 조준경 부착", "주문 분산", "조준경 부착"]

    def reader(self, reads):
        import augocr
        r = augocr.Reader(lambda: None, lambda: [])
        grabs = []

        class Cap:
            def grab(self, x, y, w, h, tw=None, th=None):
                grabs.append(x)
                return b""

        class Ocr:
            def words(self, img, w, h):
                text = reads.get(len(grabs), "")
                return [(t, 10 * i, 5, 40, 20) for i, t in enumerate(text.split())]
        return r, Cap(), Ocr(), grabs, augocr.Matcher(self.NAMES)

    def test_one_read_rereads_two_slots(self):
        import augocr
        r, cap, ocr, grabs, m = self.reader({1: "궁극의 각성", 2: "주문 분산"})
        r.live_fn = lambda: {"gameTime": 12}  # 게임 시작 직후 첫 증강
        gw, gh = 2520, 1575
        got = r.reread_cards(cap, ocr, (0, 0, gw, gh), [("최상급 조준경 부착", 0.504 * gw, 0.40 * gh)], m, {"최상급 조준경 부착": 1.0})
        self.assertEqual([n for n, *_ in got], ["궁극의 각성", "최상급 조준경 부착", "주문 분산"])
        self.assertEqual(len(grabs), 2, "못 읽은 2칸만")
        pos = augocr.default_card_pos(gw, gh)
        self.assertAlmostEqual(pos["xs"][0], 0.291, 2)

    def test_zero_read_only_when_screen_likely(self):
        r, cap, ocr, grabs, m = self.reader({1: "궁극의 각성", 2: "최상급 조준경 부착", 3: "주문 분산"})
        words = [("주문", 1300, 630, 40, 20)]  # 이름 조각 (이름 줄 높이)
        got = r.reread_cards(cap, ocr, (0, 0, 2520, 1575), [], m, {}, words)
        self.assertEqual(got, [], "선택 화면이 떠 있지도 곧 뜰 때도 아니면 안 읽는다 (평소 조각 글자)")
        self.assertEqual(grabs, [])
        r.tracker._last = ["a", "b", "c"]  # 선택 화면이 떠 있었다
        got = r.reread_cards(cap, ocr, (0, 0, 2520, 1575), [], m, {}, words)
        self.assertEqual([n for n, *_ in got], ["궁극의 각성", "최상급 조준경 부착", "주문 분산"])

    def test_fuzzy_match_checked_once(self):
        r, cap, ocr, grabs, m = self.reader({1: "최상급 조준경 부착"})
        gw, gh = 2520, 1575
        offers = [("궁극의 각성", 0.291 * gw, 0.40 * gh), ("조준경 부착", 0.504 * gw, 0.40 * gh), ("주문 분산", 0.717 * gw, 0.40 * gh)]
        scores = {"궁극의 각성": 1.0, "조준경 부착": 0.9, "주문 분산": 1.0}
        got = r.reread_cards(cap, ocr, (0, 0, gw, gh), offers, m, scores)
        self.assertEqual([n for n, *_ in got], ["궁극의 각성", "최상급 조준경 부착", "주문 분산"], "비슷하게만 맞은 칸을 다시 읽어 고친다")
        self.assertEqual(r._counts.get("이름 다시 읽어 고침"), 1)
        r.reread_cards(cap, ocr, (0, 0, gw, gh), offers, m, scores)
        self.assertEqual(len(grabs), 1, "같은 선택지는 한 번만 확인")

    def test_tries_limited(self):
        import augocr
        r, cap, ocr, grabs, m = self.reader({})
        gw, gh = 2520, 1575
        offers = [("궁극의 각성", 0.291 * gw, 0.40 * gh), ("주문 분산", 0.717 * gw, 0.40 * gh)]
        for _ in range(6):
            r.reread_cards(cap, ocr, (0, 0, gw, gh), offers, m, {"궁극의 각성": 1.0, "주문 분산": 1.0})
        self.assertEqual(len(grabs), augocr.REREAD_TRIES, "선택 화면이 떠 있는 동안 정해진 횟수까지만")


class DisplaySettings(unittest.TestCase):
    """맨 위 '⚙ 표시 설정' (2026-10-20 사용자: 설정이 찾기 어렵다): 글자 크기 · 미리 보기 예시 상자"""

    def test_font_scale_keeps_bottom_limit(self):
        import overlay
        hud = ["다음 구매: 가 > 나 > 다"] + [f"조언 {i} → 무엇" for i in range(11)]
        for size in overlay.BOX_FONT_SCALE:
            c = FakeCanvas()
            overlay.draw(c, {"hud": hud, "shop": {"left": 0.2}, "boxDetail": "detail", "boxFont": size, "boxPos": "left-middle"}, 1920, 1080)
            texts = [v for v in c.items.values() if len(v) == 3]
            self.assertLessEqual(max(y for _, y, _ in texts), 1080 * overlay.BOX_MAX_BOTTOM, size)

    def test_preview_shows_sample_box(self):
        import overlay

        class Ov:
            preview = True

            def update(self, p):
                self.p = p

        class Reader:
            state = {"shop": None, "offers": None, "pos": None}
        api = desktop.Api.__new__(desktop.Api)
        api._ov, api._rec, api._reader, api._settings = Ov(), None, Reader(), {"box_font": "large", "box_pos": "right-middle"}
        api._cards, api._cards_seq = {"선택지": 0, "3장 읽음": 0, "라벨 3장": 0, "평가 없음": 0}, None
        api.set_overlay({"cards": [None] * 3, "hud": []})
        self.assertEqual(api._ov.p["shop"], "preview")
        self.assertEqual(api._ov.p["hud"], list(overlay.PREVIEW_HUD), "게임 밖이어도 예시 상자")
        self.assertEqual(api._ov.p["boxFont"], "large")
        items = overlay.layout(api._ov.p, 1920, 1080)
        self.assertEqual(items[0][3][1], "ne", "고른 자리(오른쪽 가운데)에")

    def test_set_box_font(self):
        api = desktop.Api.__new__(desktop.Api)
        store = {}
        api._settings = type("S", (), {"set": lambda self, **kw: store.update(kw), "get": lambda self, k, d=None: store.get(k, d)})()
        self.assertTrue(api.set_box_font("large"))
        self.assertFalse(api.set_box_font("huge"))
        self.assertEqual(store["box_font"], "large")


class LogJudge(unittest.TestCase):
    """한 판 기록 자동 판정 (tools/log_judge.py): 실게임 확인 항목을 기록 시각으로 해결/재현으로 나눈다"""
    def judge(self, events):
        sys.path.insert(0, str(ROOT / "tools"))
        import log_judge
        return {r["name"]: r for r in log_judge.judge(events)}

    def test_good_game(self):
        ev = [
            {"t": 0, "kind": "start"},
            {"t": 5, "kind": "offers", "offers": ["가", "나", "다"]},
            {"t": 5.5, "kind": "shown", "cards": ["가: 무난", "나: 추천", "다: 도전"], "box": []},
            {"t": 7, "kind": "click", "x": 0.71, "y": 0.71, "slot": None, "reroll": 2},
            {"t": 8, "kind": "offers", "offers": ["가", "나", "라"]},
            {"t": 8.4, "kind": "shown", "cards": ["가: 무난", "나: 추천", "라: 추천"], "box": []},
            {"t": 30, "kind": "shop", "open": True},
            {"t": 30.8, "kind": "drawn", "kinds": "상점 상자", "where": [0, 0.05, 0.25, 0.4]},
            {"t": 40, "kind": "shop", "open": False},
            {"t": 40.6, "kind": "drawn", "kinds": "", "where": None},
            {"t": 60, "kind": "dead", "dead": True},
            {"t": 61, "kind": "drawn", "kinds": "상점 상자", "where": [0, 0.3, 0.25, 0.45]},
            {"t": 75, "kind": "dead", "dead": False},
            {"t": 75.5, "kind": "drawn", "kinds": "", "where": None},
        ]
        r = self.judge(ev)
        for k in ("카드 3장 모두 평가 (#7)", "새로고침 후 옛 평가 지우기·'새로고침 씀' 반영 (#7 #9)", "처음 연 상점에 상자 (#10)",
                  "상점 닫으면 상자 바로 사라짐 (#11)", "부활하면 상자 바로 사라짐 (#11)", "죽어 있을 때 죽음 정보 창을 가리지 않음 (#19)"):
            self.assertEqual(r[k]["result"], "로그 기준 정상", (k, r[k]))

    def test_bad_game(self):
        ev = [
            {"t": 0, "kind": "start"},
            {"t": 5, "kind": "offers", "offers": ["가", "나", None]},
            {"t": 5.5, "kind": "shown", "cards": ["가: 무난", "나: 추천", None], "box": []},
            {"t": 7, "kind": "click", "x": 0.29, "y": 0.71, "slot": None, "reroll": 0},
            {"t": 8, "kind": "shown", "cards": ["가: 무난 · 새로고침?", "나: 추천", None], "box": []},
            {"t": 30, "kind": "shop", "open": True},
            {"t": 30.5, "kind": "drawn", "kinds": "상점 상자", "where": [0, 0.05, 0.25, 0.4]},
            {"t": 40, "kind": "shop", "open": False},
            {"t": 50, "kind": "drawn", "kinds": "", "where": None},
            {"t": 60, "kind": "dead", "dead": True},
            {"t": 61, "kind": "drawn", "kinds": "상점 상자", "where": [0.01, 0.08, 0.25, 0.4]},
        ]
        r = self.judge(ev)
        self.assertEqual(r["카드 3장 모두 평가 (#7)"]["result"], "재현 확인")
        self.assertEqual(r["새로고침 후 옛 평가 지우기·'새로고침 씀' 반영 (#7 #9)"]["result"], "재현 확인")
        self.assertEqual(r["상점 닫으면 상자 바로 사라짐 (#11)"]["result"], "재현 확인")
        self.assertIn("40초", r["상점 닫으면 상자 바로 사라짐 (#11)"]["why"])
        self.assertEqual(r["죽어 있을 때 죽음 정보 창을 가리지 않음 (#19)"]["result"], "재현 확인")

    def test_old_record_says_unknown(self):
        """그린 기록(drawn)·죽음 기록(dead)이 없는 예전 버전 기록은 '확인 못 함' (해결로 세지 않는다)"""
        r = self.judge([{"t": 0, "kind": "start"}, {"t": 3, "kind": "shop", "open": True}])
        self.assertEqual(r["상점 닫으면 상자 바로 사라짐 (#11)"]["result"], "확인 불가")
        self.assertEqual(r["죽어 있을 때 뜬 선택 화면 인식 (#8)"]["result"], "확인 불가")

    # ---- 기획서 v0.1.55 후속 6.3: 합성 기록 8가지
    def test_case1_three_cards(self):
        r = self.judge([{"t": 0, "kind": "start"}, {"t": 5, "kind": "offers", "offers": ["가", "나", "다"]},
                        {"t": 5.4, "kind": "shown", "cards": ["가: 무난", "나: 추천", "다: 도전"]}, {"t": 99, "kind": "end"}])
        self.assertEqual(r["카드 3장 모두 평가 (#7)"]["result"], "로그 기준 정상")

    def test_case2_one_card_missing(self):
        """새로고침과 상관없이 한 장을 끝내 못 읽음 → 재현 확인. 새로고침 직후 잠깐 2장은 문제로 세지 않는다"""
        r = self.judge([{"t": 5, "kind": "offers", "offers": ["가", "나", None]},
                        {"t": 5.4, "kind": "shown", "cards": ["가: 무난", "나: 추천", None]}, {"t": 99, "kind": "end"}])
        self.assertEqual(r["카드 3장 모두 평가 (#7)"]["result"], "재현 확인")
        self.assertIn("5초", r["카드 3장 모두 평가 (#7)"]["why"])
        r = self.judge([{"t": 5, "kind": "offers", "offers": ["가", "나", "다"]},
                        {"t": 5.4, "kind": "shown", "cards": ["가: 무난", "나: 추천", "다: 도전"]},
                        {"t": 7, "kind": "click", "slot": None, "reroll": 0},
                        {"t": 8, "kind": "offers", "offers": [None, "나", "다"]},
                        {"t": 8.2, "kind": "shown", "cards": [None, "나: 추천", "다: 도전"]}, {"t": 99, "kind": "end"}])
        self.assertEqual(r["카드 3장 모두 평가 (#7)"]["result"], "로그 기준 정상", "새로고침 중간(2026-10-20 신드라 381·568초)")

    def test_case3_shop_close_box_removed(self):
        r = self.judge([{"t": 30, "kind": "shop", "open": True}, {"t": 30.3, "kind": "drawn", "kinds": "상점 상자", "where": [0, 0.4, 0.2, 0.5]},
                        {"t": 40, "kind": "shop", "open": False}, {"t": 40.3, "kind": "drawn", "kinds": "", "where": None, "why": "표시할 내용 없음"},
                        {"t": 99, "kind": "end"}])
        self.assertEqual(r["상점 닫으면 상자 바로 사라짐 (#11)"]["result"], "로그 기준 정상")

    def test_case4_shop_close_box_stays(self):
        r = self.judge([{"t": 30, "kind": "shop", "open": True}, {"t": 30.3, "kind": "drawn", "kinds": "상점 상자", "where": [0, 0.4, 0.2, 0.5]},
                        {"t": 40, "kind": "shop", "open": False}, {"t": 45, "kind": "drawn", "kinds": "", "where": None},
                        {"t": 99, "kind": "end"}])
        self.assertEqual(r["상점 닫으면 상자 바로 사라짐 (#11)"]["result"], "재현 확인")
        self.assertIn("40초", r["상점 닫으면 상자 바로 사라짐 (#11)"]["why"])

    def test_case5_gold_delay_vs_error(self):
        """산 직후 BUY_SYNC_SEC 안의 옛 골드는 처리 지연 (문제 아님), 그 뒤에도 옛 골드면 오류"""
        base = [{"t": 1, "kind": "items", "items": [], "gold": 3000}, {"t": 20, "kind": "items", "items": ["3089"], "gold": 400}]
        late_ok = [{"t": 21, "kind": "shown", "box": ["💰 지금 마법공학 (1250G · 3,000G 기준)"]},
                   {"t": 23.5, "kind": "shown", "box": ["💰 지금 증폭의 고서 (400G · 400G 기준)"]}]
        r = self.judge(base + late_ok + [{"t": 99, "kind": "end"}])
        self.assertEqual(r["산 직후 골드·아이템 반영 (#12)"]["result"], "로그 기준 정상")
        late_bad = [{"t": 23.5, "kind": "shown", "box": ["💰 지금 마법공학 (1250G · 3,000G 기준)"]}]
        r = self.judge(base + late_bad + [{"t": 99, "kind": "end"}])
        self.assertEqual(r["산 직후 골드·아이템 반영 (#12)"]["result"], "재현 확인")

    def test_case6_record_cut(self):
        """기록이 중간에 끊김(end 없음) → 완결성 '확인 불가'. 죽음 뒤 게임 창이 뒤에 있어 안 그렸으면 '상자 없음'으로 세지 않는다"""
        r = self.judge([{"t": 0, "kind": "start"}, {"t": 10, "kind": "dead", "dead": True},
                        {"t": 10.1, "kind": "drawn", "kinds": "", "where": None, "why": "게임 창이 뒤에 있음"}])
        self.assertEqual(r["기록 완결성"]["result"], "확인 불가")
        self.assertEqual(r["죽어 있을 때 상자 (#10)"]["result"], "확인 불가")

    def test_case7_events_out_of_order(self):
        """기록 순서가 뒤바뀌어 있어도 시각으로 정렬해서 같은 판정"""
        ev = [{"t": 30, "kind": "shop", "open": True}, {"t": 30.3, "kind": "drawn", "kinds": "상점 상자", "where": [0, 0.4, 0.2, 0.5]},
              {"t": 40, "kind": "shop", "open": False}, {"t": 40.3, "kind": "drawn", "kinds": "", "where": None},
              {"t": 60, "kind": "dead", "dead": True}, {"t": 60.5, "kind": "drawn", "kinds": "상점 상자", "where": [0, 0.3, 0.2, 0.45]},
              {"t": 70, "kind": "dead", "dead": False}, {"t": 70.2, "kind": "drawn", "kinds": "", "where": None}, {"t": 99, "kind": "end"}]
        a = self.judge(ev)
        b = self.judge(list(reversed(ev)))
        self.assertEqual({k: v["result"] for k, v in a.items()}, {k: v["result"] for k, v in b.items()})
        self.assertEqual(b["부활하면 상자 바로 사라짐 (#11)"]["result"], "로그 기준 정상")

    def test_case8_needs_video(self):
        """눈으로 볼 항목은 기록이 아무리 정상이어도 '영상 확인 필요' (정상으로 올리지 않는다)"""
        r = self.judge([{"t": 5, "kind": "offers", "offers": ["가", "나", "다"]},
                        {"t": 5.4, "kind": "shown", "cards": ["가: 무난", "나: 추천", "다: 도전"]},
                        {"t": 5.4, "kind": "drawn", "kinds": "카드", "where": [0.2, 0.5, 0.8, 0.6]}, {"t": 99, "kind": "end"}])
        for k in ("카드 평가가 카드 설명을 가리지 않음 (#18)", "상단 버튼 위치 고정 (#21)", "⚙ 설정 창 닫기 (#22)", "증강 4개 뒤 추천 영역 전환 (#15)"):
            self.assertEqual(r[k]["result"], "영상 확인 필요", k)

    def test_revive_box_already_gone_and_dead_while_picking(self):
        """2026-10-20 신드라 판 오탐: 부활 때 이미 상자가 없음 → 정상, 죽은 채 선택 화면이 떠 카드를 그림 → 정상, 고른 증강 경기 결과 대조"""
        r = self.judge([{"t": 42, "kind": "dead", "dead": True}, {"t": 42.2, "kind": "drawn", "kinds": "상점 상자", "where": [0, 0.43, 0.17, 0.57]},
                        {"t": 48, "kind": "drawn", "kinds": "", "where": None},
                        {"t": 53, "kind": "dead", "dead": False},
                        {"t": 376.3, "kind": "dead", "dead": True}, {"t": 376.9, "kind": "drawn", "kinds": "카드", "where": [0.2, 0.54, 0.8, 0.64]},
                        {"t": 383.7, "kind": "picked", "picked": "불여우"},
                        {"t": 20.9, "kind": "picked", "picked": "마법 명사수"},
                        {"t": 1385, "kind": "eog", "augments": ["처형 시간", "불여우"]}, {"t": 1385, "kind": "end"}])
        self.assertEqual(r["부활하면 상자 바로 사라짐 (#11)"]["result"], "로그 기준 정상")
        self.assertEqual(r["죽어 있을 때 상자 (#10)"]["result"], "로그 기준 정상")
        self.assertEqual(r["고른 증강 인식 (경기 결과 대조)"]["result"], "재현 확인")
        self.assertIn("마법 명사수", r["고른 증강 인식 (경기 결과 대조)"]["why"])



class ReleaseCheck(unittest.TestCase):
    """태그 전 버전 확인 (tools/release_check.py, 2026-11-12 릴리스 PR 통합)"""
    def test_version_problems(self):
        sys.path.insert(0, str(ROOT / "tools"))
        import release_check as rc
        desk = 'APP_VERSION = "0.1.90"  # 태그와 같아야'
        md = "# 업데이트 내역\n\n## v0.1.90 — 새 것\n\n## v0.1.89 — 예전\n"
        self.assertEqual(rc.version_problems("v0.1.90", desk, md, "<h2>v0.1.90</h2>"), [])
        self.assertEqual(len(rc.version_problems("v0.1.91", desk, md, "<h2>v0.1.90</h2>")), 3)
        self.assertTrue(rc.version_problems("v0.1.90", desk, md, "<h2>v0.1.89</h2>"), "changelog.html 안 만듦")
        self.assertTrue(rc.version_problems("0.1.90", desk, md, ""), "태그 형식")
        # 개발 버전(-dev)은 정식 릴리스로 못 나간다고 그 말로 알려 준다 (v0.1.96 P5)
        dev = 'APP_VERSION = "0.1.96-dev1"  # 태그와 같아야'
        self.assertEqual(rc.version_problems("v0.1.96-dev1", dev, md, ""),
                         ["개발 버전이에요: v0.1.96-dev1 — 정식 릴리스 전에 desktop.py APP_VERSION 의 꼬리표를 떼세요"])
        # 지금 저장소의 세 곳은 서로 같아야 한다 (태그는 마지막 릴리스).
        # 개발 버전으로 올려 둔 동안은 '꼬리표를 떼라'는 한 줄만 나오는 게 맞다
        cur = "v" + rc.app_version((ROOT / "desktop.py").read_text(encoding="utf-8"))
        got = rc.version_problems(cur, (ROOT / "desktop.py").read_text(encoding="utf-8"),
                                  (ROOT / "업데이트내역.md").read_text(encoding="utf-8"),
                                  (ROOT / "web" / "changelog.html").read_text(encoding="utf-8"))
        if "-" in cur:
            self.assertEqual(len(got), 1, got)
            self.assertIn("개발 버전", got[0])
        else:
            self.assertEqual(got, [])


class ItemRuleScope(unittest.TestCase):
    """v0.1.93 P4-B 4단계: 아이템 규칙의 확인 문구(check)는 상점 설명 + 아이템 칸 설명 둘 다에서 찾는다"""
    def test_check_also_looks_at_passive_html(self):
        import json, re
        data = json.loads((ROOT / "web" / "data.json").read_text(encoding="utf-8"))
        it = next(i for i in data["items"] if i["name"] == "지평선의 초점")
        plain_desc = re.sub(r"<[^>]+>", "", it["desc"])
        plain_all = re.sub(r"<[^>]+>", "", (it.get("passiveHtml") or "") + it["desc"])
        self.assertNotIn("10%", plain_desc, "상점 설명에는 피해 증폭 수치가 없다")
        self.assertIn("10%", plain_all, "아이템 칸 설명에는 있다")
        self.assertEqual(it.get("passiveStats"), {"dmgDealtMult": 0.1, "_farMark": 600}, "그래도 규칙이 붙어야 한다")
        self.assertNotIn("미적용", (ROOT / "web" / "review.md").read_text(encoding="utf-8"))

    def test_spell_range_in_data(self):
        """'멀리서 맞히면' 조건 계산에 쓰는 스킬 사거리가 데이터에 있다"""
        import json
        data = json.loads((ROOT / "web" / "data.json").read_text(encoding="utf-8"))
        lux = next(c for c in data["champions"] if c["id"] == "Lux")
        self.assertEqual(next(s for s in lux["spells"] if s["slot"] == "Q")["range"], 1175)
        self.assertTrue(all("range" in s for c in data["champions"] for s in c["spells"]), "모든 스킬에 사거리")


class RulesBakedIntoData(unittest.TestCase):
    """rules.json 의 수치가 web/data.json 세 자리에 같게 구워졌나

    build_data.py 전체 실행과 tools/rules_patch.py(규칙값만 다시 굽기)가 같은 결과를 내야 한다.
    2026-11-26 두 경로를 대조해 보니 수치 세 자리는 같았지만 화면 '근거' 줄이 달랐다
    (rules_patch 가 calc 줄만 바꿔 '설명에 나온 수치' 줄이 빠졌다) → rules_patch 가 rule_basis 를 쓰게 고치고 이 테스트를 둔다.
    네트워크 없이 돈다 (이미 만들어진 data.json 과 rules.json 만 본다).
    """

    @classmethod
    def setUpClass(cls):
        cls.rules = json.loads((ROOT / "rules.json").read_text(encoding="utf-8"))
        cls.items = {i["name"]: i for i in DATA["items"]}
        cls.augs = {a["id"]: a for a in DATA["augments"]}

    @staticmethod
    def _plain(v):
        if isinstance(v, (int, float)):
            return True
        if isinstance(v, list):
            return all(RulesBakedIntoData._plain(x) for x in v)
        if isinstance(v, dict):
            if {"dv", "calc", "calc18", "calcRatio"} & set(v):
                return False
            return all(RulesBakedIntoData._plain(x) for x in v.values())
        return False

    def test_item_rules_match(self):
        import re as _re
        checked = 0
        for name, src in (self.rules.get("items") or {}).items():
            it = self.items.get(name)
            if it is None or not src.get("stats"):
                continue
            plain_desc = _re.sub(r"<[^>]+>", "", (it.get("passiveHtml") or "") + it["desc"])
            if src.get("check") and src["check"] not in plain_desc:
                continue  # build_data.py 가 미적용으로 두는 자리 (패치로 수치가 바뀐 경우)
            self.assertEqual(DATA["rules"]["items"].get(name), src, f"{name}: rules.items 가 rules.json 과 다름")
            self.assertEqual(it.get("passiveStats"), src["stats"], f"{name}: passiveStats 가 rules.json 과 다름")
            warn = []
            self.assertEqual(it.get("basisView"),
                             B.rule_basis(src, src["stats"], (it.get("passiveHtml") or "") + it["desc"], warn, name),
                             f"{name}: 화면 '근거' 줄이 전체 빌드 결과와 다름")
            checked += 1
        self.assertGreater(checked, 10, "확인한 아이템이 너무 적다")

    def test_augment_rules_match(self):
        checked = 0
        for aid, src in (self.rules.get("augments") or {}).items():
            aug = self.augs.get(aid)
            cur = (DATA["rules"]["augments"] or {}).get(aid) or {}
            st = src.get("stats") or {}
            if aug is None or not st or not self._plain(st):
                continue  # 게임 데이터 이름·계산식은 전체 빌드만 풀 수 있다
            self.assertEqual(cur.get("statsResolved"), st, f"{aid}: statsResolved 가 rules.json 과 다름")
            warn = []
            merged = dict(src)
            merged["statsResolved"] = st
            self.assertEqual(cur.get("basisView"), B.rule_basis(merged, st, aug["desc"], warn, aug["name"]),
                             f"{aid}: 화면 '근거' 줄이 전체 빌드 결과와 다름")
            checked += 1
        self.assertGreater(checked, 10, "확인한 증강이 너무 적다")


class OnlyOneCopyRuns(unittest.TestCase):
    """두 벌이 같이 돌면 화면 읽기가 서로를 깎는다 (2026-12-04 기록에서 실제로 났다)"""

    def test_second_copy_is_turned_away(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("ARAM_ALLOW_MULTI", None)
            self.assertTrue(desktop.take_the_only_slot(), "첫 벌은 자리를 잡아야 한다")
            self.assertFalse(desktop.take_the_only_slot(), "두 번째 벌은 돌려보내야 한다")

    def test_can_be_turned_off_on_purpose(self):
        with mock.patch.dict(os.environ, {"ARAM_ALLOW_MULTI": "1"}):
            self.assertTrue(desktop.take_the_only_slot())
            self.assertTrue(desktop.take_the_only_slot())
