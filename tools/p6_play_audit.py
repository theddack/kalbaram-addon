"""v0.1.95 실사용 검증(Phase 6): 실제 플레이 기록 전체를 훑어 항목별로 센다.

  python tools/p6_play_audit.py [로그폴더]          요약
  python tools/p6_play_audit.py [로그폴더] --aug    증강 인식이 어긋난 자리의 앞뒤 흐름
  python tools/p6_play_audit.py [로그폴더] --stat   능력치 대조(statcheck) 자세히
  python tools/p6_play_audit.py [로그폴더] --perf   느린 자리 자세히

기록은 게임 중에 애드온이 남긴 것이다. 계산 결과가 아니라 '실제로 무슨 일이 있었나'를 센다.
소환사 이름·채팅은 기록에 없고, 이 도구도 챔피언·시각·수치만 읽는다.
"""
import collections
import io
import json
import statistics
import sys
from pathlib import Path

DEFAULT = Path("E:/Downloads/06.Up/칼바람증강Addon/data/logs/games")
STAT_NAMES = {"HP": "체력", "AD": "공격력", "AP": "주문력", "AS": "공격 속도", "CRIT": "치명타",
              "ARMOR": "방어력", "MR": "마법 저항력", "HASTE": "스킬 가속", "MS": "이동 속도",
              "LETHALITY": "물리 관통력", "LS": "생명력 흡수"}
# 같다고 보는 범위: 게임 표시가 반올림이라 아주 작은 차이는 센다고 치지 않는다 (화면 경고와 같은 기준 5%)
TOL_PCT = 0.05
TOL_ABS = {"AS": 0.01, "CRIT": 0.01, "LS": 0.01, "MS": 1.0, "HASTE": 1.0}


def load(root):
    out = []
    for g in sorted(p for p in Path(root).iterdir() if p.is_dir() and (p / "events.json").exists()):
        ev = json.load(io.open(g / "events.json", encoding="utf-8"))
        out.append((g, ev))
    return out


def first(ev, kind):
    return next((x for x in ev if x.get("kind") == kind), {})


def augment_section(games, detail=False):
    """자리 기준과 묶음 기준을 따로 센다.

    자리 기준: 경기 결과 n번째 칸 ↔ 기록 n번째 칸. 한 칸만 밀려도 전부 어긋남으로 세어진다.
    묶음 기준: 그 판에서 고른 증강들의 모임끼리. 추천 계산은 묶음만 쓰므로 이쪽이 실제 영향이다
    (2026-12-07 스몰더 판: 네 개를 다 맞혔는데 한 칸 돌아가 자리 기준으로는 0/4 였다, v0.1.96 P0)."""
    print("\n## 1. 증강 선택 인식")
    ok = 0
    bad = []
    s_ok = s_wrong = s_miss = s_blank = 0  # 묶음 기준: 맞음 · 오인식 · 누락 · 미확정(빈칸)
    g_pos = g_set = g_rot = g_all = 0      # 판 단위: 자리까지 맞음 · 묶음이 맞음 · 자리만 밀림 · 맞춰 본 판
    for g, ev in games:
        eog = first(ev, "eog")
        if not eog:
            print(f"  {g.name}: 경기 결과가 없어 맞춰 볼 수 없음")
            continue
        real, rec = eog.get("augments") or [], eog.get("picked") or []
        g_all += 1
        n_bad0 = len(bad)
        for i in range(max(len(real), len(rec))):
            a = real[i] if i < len(real) else None
            b = rec[i] if i < len(rec) else None
            if a == b:
                ok += 1
            else:
                bad.append((g, ev, i, a, b))
        # 묶음 기준: 같은 이름을 몇 개나 짚었나 (빈칸은 '미확정'으로 따로 센다)
        left = collections.Counter(n for n in real if n)
        blank = sum(1 for n in rec if not n)
        hit = wrongs = 0
        for n in rec:
            if not n:
                continue
            if left[n] > 0:
                left[n] -= 1
                hit += 1
            else:
                wrongs += 1
        s_ok += hit
        s_wrong += wrongs
        s_blank += blank
        s_miss += max(0, sum(left.values()) - blank)  # 빈칸으로 설명되지 않는 누락
        if len(bad) == n_bad0:
            g_pos += 1
            g_set += 1
        elif wrongs == 0 and blank == 0 and sum(left.values()) == 0:
            g_set += 1
            g_rot += 1
            print(f"    {first(ev, 'start').get('champion'):12} 자리만 밀림 — 묶음은 다 맞음 (오인식이 아니다)")
    print(f"  [자리 기준] 실제 고른 증강 {ok + len(bad)}개 중 맞음 {ok} · 어긋남 {len(bad)}")
    wrong = [x for x in bad if x[4] is not None]
    miss = [x for x in bad if x[4] is None]
    print(f"    오인식(다른 증강으로 기록) {len(wrong)} · 누락(빈칸으로 기록) {len(miss)}")
    print(f"  [묶음 기준] 증강 {s_ok + s_wrong + s_miss + s_blank}개 중 맞음 {s_ok} · 오인식 {s_wrong} · 누락 {s_miss} · 미확정(빈칸) {s_blank}")
    print(f"  [판 단위] 맞춰 본 {g_all}판 중 자리까지 맞음 {g_pos} · 묶음이 맞음 {g_set} (그중 자리만 밀린 판 {g_rot})")
    for g, ev, i, a, b in bad:
        print(f"    {first(ev, 'start').get('champion'):12} {i+1}번  실제 '{a}' ↔ 기록 '{b}'")
    # 증강 칸 확인(verify)이 실제로 얼마나 도는지 + 못 돈 까닭 (hudskip·hudmiss)
    vr = collections.Counter()
    why = collections.Counter()
    for _, ev in games:
        for x in ev:
            k = x.get("kind")
            if k == "verify":
                vr[x.get("result")] += 1
            elif k == "hudskip":
                why[f"격자가 안 보여 건너뜀 (선 세기 {x.get('line')} < {x.get('need')})"] += 1
            elif k == "hudmiss":
                near = (x.get("near") or [[None, 0]])[0]
                why[f"아이콘이 문턱에 못 미침 (가장 닮은 것 {near[1]} < {x.get('need')})"] += 1
    print(f"  증강 칸 확인 결과: {dict(vr)}")
    if why:
        print(f"    증강 칸을 못 읽은 까닭: {dict(why)}")
    if detail:
        for g, ev, i, a, b in bad:
            print("\n" + "=" * 90)
            print(f"## {g.name} {i+1}번 자리 — 실제 '{a}' ↔ 기록 '{b}'")
            for x in ev:
                k = x.get("kind")
                if k not in ("offers", "click", "picked", "verify"):
                    continue
                t = f"{x.get('t'):8.1f}"
                if k == "offers":
                    print(f"{t} 선택지 {x.get('offers')}  ({x.get('image')})")
                    print(f"         읽은 글자: {(x.get('read') or [])[:4]}")
                elif k == "click":
                    print(f"{t} 클릭 ({x.get('x')}, {x.get('y')}) → 칸 {x.get('slot')} · 새로고침 {x.get('reroll')}")
                elif k == "picked":
                    print(f"{t} 고름 '{x.get('picked')}' ← {x.get('from')}")
                elif k == "verify":
                    print(f"{t} 증강 칸 확인 → {x.get('result')}")
    return bad


def stat_section(games, detail=False):
    print("\n## 2. 실제 능력치 정합성 (statcheck)")
    rows = []
    for g, ev in games:
        champ = first(ev, "start").get("champion")
        for x in ev:
            if x.get("kind") != "statcheck":
                continue
            for k, pair in (x.get("rows") or {}).items():
                if not isinstance(pair, list) or len(pair) != 2:
                    continue
                calc, real = pair
                if calc is None or real is None:
                    continue
                d = calc - real
                tol = max(TOL_ABS.get(k, 0.0), abs(real) * TOL_PCT)
                rows.append(dict(champ=champ, t=x.get("t"), level=x.get("level"), k=k,
                                 calc=calc, real=real, d=d, off=abs(d) > tol,
                                 items=len(x.get("items") or []), augs=len(x.get("augs") or [])))
    print(f"  대조한 칸 {len(rows)}개 (statcheck {sum(1 for _, ev in games for x in ev if x.get('kind') == 'statcheck')}번 × 능력치)")
    off = [r for r in rows if r["off"]]
    print(f"  어긋난 칸 {len(off)} ({len(off) / max(1, len(rows)) * 100:.1f}%)")
    by = collections.Counter(r["k"] for r in off)
    print(f"  {'능력치':12} {'대조':>6} {'어긋남':>6} {'평균 차이':>10} {'최대 차이':>10}")
    for k in sorted({r["k"] for r in rows}, key=lambda k: -by[k]):
        rr = [r for r in rows if r["k"] == k]
        oo = [r for r in rr if r["off"]]
        md = statistics.median([r["d"] for r in oo]) if oo else 0
        mx = max((r["d"] for r in oo), key=abs) if oo else 0
        print(f"  {STAT_NAMES.get(k, k):12} {len(rr):6} {len(oo):6} {md:10.2f} {mx:10.2f}")
    if detail:
        print("\n  어긋난 칸 (챔피언·시각·능력치·계산 ↔ 게임):")
        for r in sorted(off, key=lambda r: -abs(r["d"]))[:40]:
            print(f"    {r['champ']:12} {r['t']:7.1f}s Lv{r['level']:2} 아이템{r['items']} 증강{r['augs']}  "
                  f"{STAT_NAMES.get(r['k'], r['k']):10} 계산 {r['calc']:9.2f} ↔ 게임 {r['real']:9.2f}  차이 {r['d']:+.2f}")
    return rows, off


def team_section(games):
    print("\n## 3. 아군·상대 정보")
    en = al = 0
    en_changes = al_changes = 0
    last_en = last_al = None
    adv = collections.Counter()
    ally_dps = []
    for g, ev in games:
        last_en = last_al = None
        for x in ev:
            if x.get("kind") == "enemy":
                en += 1
                key = json.dumps(x.get("builds"), ensure_ascii=False, sort_keys=True)
                if key != last_en:
                    en_changes += 1
                    last_en = key
                for a in x.get("advice") or []:
                    adv[a.split(":")[0][:28]] += 1
            elif x.get("kind") == "ally":
                al += 1
                ms = x.get("members") or []
                key = json.dumps([(m.get("seen", {}).get("champ"), m.get("seen", {}).get("items")) for m in ms],
                                 ensure_ascii=False)
                if key != last_al:
                    al_changes += 1
                    last_al = key
                for m in ms:
                    c = m.get("calc") or {}
                    if c.get("dps"):
                        ally_dps.append(c["dps"])
    print(f"  상대 정보 {en}건 · 그중 구성·아이템이 바뀐 자리 {en_changes}")
    print(f"  아군 정보 {al}건 · 그중 구성·아이템이 바뀐 자리 {al_changes}")
    if ally_dps:
        print(f"  아군 초당 피해 추정: 중앙값 {statistics.median(ally_dps):.0f} · 최소 {min(ally_dps):.0f} · 최대 {max(ally_dps):.0f} ({len(ally_dps)}명분)")
    print("  상대 대응 조언 (앞부분 기준):")
    for a, n in adv.most_common(8):
        print(f"    {n:5}회  {a}")


def perf_section(games, detail=False):
    print("\n## 5. 성능")
    slow = []
    calc = []
    for g, ev in games:
        champ = first(ev, "start").get("champion")
        for x in ev:
            if x.get("kind") == "slowcalc":
                calc.append((champ, x.get("t"), x.get("ms"), x.get("src"), x.get("board"), x.get("protect")))
            elif x.get("kind") == "slow":
                slow.append((champ, x.get("t"), x.get("ms"), x.get("what")))
    print(f"  느린 추천 계산(slowcalc) {len(calc)}건")
    if calc:
        ms = [c[2] for c in calc]
        print(f"    평균 {statistics.mean(ms):.0f}ms · 중앙값 {statistics.median(ms):.0f}ms · 최대 {max(ms)}ms")
        by = collections.Counter(c[3] for c in calc)
        print("    왜 다시 계산했나:")
        for s, n in by.most_common(10):
            sub = [c[2] for c in calc if c[3] == s]
            print(f"      {n:5}회  {str(s):28} 평균 {statistics.mean(sub):6.0f}ms 최대 {max(sub):6}ms")
    print(f"  느린 다른 일(slow) {len(slow)}건")
    if slow:
        by = collections.Counter(s[3] for s in slow)
        for s, n in by.most_common(10):
            sub = [x[2] for x in slow if x[3] == s]
            print(f"      {n:5}회  {str(s):28} 평균 {statistics.mean(sub):6.0f}ms 최대 {max(sub):6}ms")
    # 판마다 남긴 perf 묶음
    agg = collections.defaultdict(list)
    for g, ev in games:
        p = first(ev, "perf")
        for k, v in (p.get("ms") or {}).items():
            if isinstance(v, dict) and v.get("n"):
                agg[k].append((v["n"], v.get("avg"), v.get("max")))
    print("  판마다 남긴 시간 (일 종류별 합계):")
    for k, vs in sorted(agg.items(), key=lambda kv: -sum(n for n, _, _ in kv[1])):
        n = sum(x[0] for x in vs)
        avg = sum(x[0] * (x[1] or 0) for x in vs) / max(1, n)
        print(f"    {k:14} {n:6}회 가중 평균 {avg:7.0f}ms 최대 {max((x[2] or 0) for x in vs):6}ms")
    if detail:
        print("\n  가장 느렸던 자리 20개:")
        for c in sorted(calc, key=lambda c: -(c[2] or 0))[:20]:
            print(f"    {c[0]:12} {c[1]:7.1f}s {c[2]:6}ms  {c[3]} (점수판 {c[4]} · 보호 {c[5]})")
    return calc, slow


def log_section(root, games):
    print("\n## 6. 로그 보관")
    root = Path(root)
    zips = sorted(p for p in root.iterdir() if p.suffix == ".zip")
    dirs = {g.name for g, _ in games}
    both = [z for z in zips if z.stem in dirs]
    print(f"  판 폴더 {len(dirs)}개 · ZIP {len(zips)}개 · 둘 다 있는 판 {len(both)}")
    size_dir = sum(f.stat().st_size for g, _ in games for f in g.rglob("*") if f.is_file())
    size_zip = sum(z.stat().st_size for z in zips)
    print(f"  폴더 합계 {size_dir / 1048576:.1f}MB · ZIP 합계 {size_zip / 1048576:.1f}MB (둘 다 두면 {(size_dir + size_zip) / 1048576:.1f}MB)")
    png = [f for g, _ in games for f in g.glob("*.png")]
    print(f"  그림 {len(png)}장 ({sum(f.stat().st_size for f in png) / 1048576:.1f}MB)")
    kinds = collections.Counter(f.name.split("_")[0] for f in png)
    print(f"    종류별: {dict(kinds.most_common())}")


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    flags = {a for a in sys.argv[1:] if a.startswith("--")}
    root = Path(args[0]) if args else DEFAULT
    games = load(root)
    vers = collections.Counter(first(ev, "start").get("version") for _, ev in games)
    total = sum(len(ev) for _, ev in games)
    print(f"판 {len(games)}개 · 이벤트 {total}건 · 버전 {dict(vers)}")
    print(f"{'판':32} {'챔피언':13} {'이벤트':>6} {'길이':>6}")
    for g, ev in games:
        end = first(ev, "end").get("t") or (ev[-1].get("t") if ev else 0)
        print(f"{g.name:32} {str(first(ev, 'start').get('champion')):13} {len(ev):6} {end/60:5.0f}분")
    augment_section(games, "--aug" in flags)
    stat_section(games, "--stat" in flags)
    team_section(games)
    perf_section(games, "--perf" in flags)
    log_section(root, games)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
