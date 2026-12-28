"""
複合形（4〜10枚形）トレーニングクイズ生成＆採点エンジン。
- Mode 2 (draw_drill):
    1. ukeire      : 受け入れ網羅クイズ（目標を達成するツモ牌を1〜9からすべて選択）
    2. draw_action : ツモ時最適対処クイズ（維持 or 切る牌を状況別で1つ選択）
    3. waits       : 分解・待ち牌当てクイズ（複数枚テンパイ形の待ち牌を1〜9からすべて選択）
- Mode 3 (compat_drill):
    1. compat_slim    : 他構成（確定雀頭あり vs ヘッドレス）に応じた1枚外し判断クイズ
    2. compat_compare : 他構成と最も相性が良い複合形を選ぶ2択比較クイズ
"""

import random
import uuid
from collections import OrderedDict
from typing import Any, Dict, List, Optional, Tuple

from backend.compound_shapes.analyzer import (
    SUIT_CHARS,
    SUIT_JA,
    add_tile,
    analyze_compound_shape,
    counts_to_digits,
    counts_to_tiles,
    find_waits_mentsu_only,
    find_waits_with_pair,
    make_tile_dict,
    parse_single_suit_shape,
    tile_label,
)
from backend.compound_shapes.catalog import COMPOUND_SHAPE_CATALOG

_CS_QUIZ_CACHE: "OrderedDict[str, Dict[str, Any]]" = OrderedDict()
_CS_QUIZ_CACHE_LIMIT = 200


def _mirror_digits(digits: str, mirror: bool) -> str:
    if not mirror:
        return digits
    nums = sorted(10 - int(ch) for ch in digits)
    return "".join(str(n) for n in nums)


def _pick_catalog_pool(length_filter: str = "all") -> List[Dict[str, Any]]:
    lf = (length_filter or "all").strip().lower()
    if lf in ("len4", "len5", "len6", "len7", "len8_10"):
        return [p for p in COMPOUND_SHAPE_CATALOG if p["category"] == lf]
    return list(COMPOUND_SHAPE_CATALOG)


def _build_ukeire_quiz(rng: random.Random, length_filter: str = "all") -> Optional[Dict[str, Any]]:
    """指定されたゴール（面子完成 / 良形テンパイ / 雀頭付き完成）を達成するツモ牌をすべて選ぶクイズ"""
    pool = _pick_catalog_pool(length_filter)
    rng.shuffle(pool)

    for item in pool:
        suit = rng.choice(SUIT_CHARS)
        mirror = rng.choice([False, True])
        digits = _mirror_digits(item["digits"], mirror)
        analysis = analyze_compound_shape(f"{digits}{suit}")
        uk = analysis["ukeire_summary"]
        n = analysis["tile_count"]

        candidates: List[Tuple[str, str, List[Dict[str, Any]], str]] = []
        if 2 <= len(uk["mentsu_complete_draws"]) <= 6:
            target_m = (n + 1) // 3 if (n + 1) % 3 == 0 else n // 3
            candidates.append((
                "mentsu_complete",
                f"1枚ツモって『{target_m}面子完成』（1枚切り含む）にできる牌をすべて選べ！",
                uk["mentsu_complete_draws"],
                f"{target_m}面子完成",
            ))
        if 2 <= len(uk["pair_complete_draws"]) <= 6:
            target_m = (n - 1) // 3
            candidates.append((
                "pair_complete",
                f"1枚ツモって『{target_m}面子＋1雀頭完成』（1枚切り含む）にできる牌をすべて選べ！",
                uk["pair_complete_draws"],
                f"{target_m}面子＋1雀頭完成",
            ))
        if 2 <= len(uk["good_tenpai_draws"]) <= 6:
            candidates.append((
                "good_tenpai",
                "1枚ツモって『良形テンパイ形（2面待ち以上・5枚以上）』にできる牌をすべて選べ！",
                uk["good_tenpai_draws"],
                "良形テンパイ形",
            ))

        if not candidates:
            continue

        goal_key, prompt_tail, goal_draws, goal_label = rng.choice(candidates)
        correct_nums = sorted(d["num"] for d in goal_draws)
        total_tiles = sum(d["remaining"] for d in goal_draws)
        draw_map = {r["draw"]: r for r in analysis["draw_rows"]}

        exp_lines = []
        for num in correct_nums:
            dr = draw_map.get(num)
            if not dr:
                continue
            route_desc = []
            if dr["keep"]:
                route_desc.append(f"維持: {dr['keep']['summary']}")
            for disc in dr["discards"][:2]:
                if (
                    (goal_key == "mentsu_complete" and disc["kind"] == "mentsu_complete")
                    or (goal_key == "pair_complete" and disc["kind"] == "mentsu_pair_complete")
                    or (goal_key == "good_tenpai" and disc["kind"] in ("pair_tenpai", "mentsu_tenpai"))
                ):
                    yk = f"【{'・'.join(disc['yaku'])}】" if disc["yaku"] else ""
                    route_desc.append(f"打{disc['discard_name']} → {disc['summary']}{yk}")
            exp_lines.append(f"・**{dr['draw_code']}（残{dr['remaining']}枚）**：{' ／ '.join(route_desc[:2])}")

        correct_str = "・".join(f"{x}{suit}" for x in correct_nums)
        explanation = (
            f"複合形 **{analysis['shape_code']}**（{item['name']}）で【{goal_label}】となるツモ牌は "
            f"**{correct_str}（計{len(correct_nums)}種 {total_tiles}枚）** です。\n"
            + "\n".join(exp_lines)
        )

        return {
            "mode": "draw_drill",
            "quiz_type": "ukeire",
            "input_kind": "multi_tile",
            "category_label": f"🧩 受け入れ網羅（{n}枚形・{goal_label}）",
            "shape_code": analysis["shape_code"],
            "shape_name": item["name"],
            "suit": suit,
            "tiles": analysis["tiles"],
            "drawn_tile": None,
            "prompt": f"複合形【{analysis['shape_code']}】を持っているとき、{prompt_tail}",
            "situation_badges": [f"{n}枚形", goal_label, "1〜9から複数選択"],
            "picker_tiles": [make_tile_dict(i, suit) for i in range(1, 10)],
            "correct_nums": correct_nums,
            "correct_label": f"{correct_str}（計{total_tiles}枚）",
            "explanation": explanation,
            "analyze_shape_code": analysis["shape_code"],
        }
    return None


def _build_draw_action_quiz(rng: random.Random, length_filter: str = "all") -> Optional[Dict[str, Any]]:
    """ある複合形に1枚ツモったときの最適対処（そのまま維持 or 切る牌）を状況別で選ぶクイズ"""
    pool = _pick_catalog_pool(length_filter)
    rng.shuffle(pool)

    for item in pool:
        suit = rng.choice(SUIT_CHARS)
        mirror = rng.choice([False, True])
        digits = _mirror_digits(item["digits"], mirror)
        analysis = analyze_compound_shape(f"{digits}{suit}")
        n = analysis["tile_count"]

        valid_draws = []
        for dr in analysis["draw_rows"]:
            # 維持と切りで明確な判断が分かれる、または一盃口確定・面子完成・多面張がはっきり決まるツモを優先
            if not dr["discards"] and not dr["keep"]:
                continue
            for cond_key in ("has_head", "headless"):
                best = dr["best_has_head"] if cond_key == "has_head" else dr["best_headless"]
                if not best:
                    continue
                # 候補の選択肢を組み立てる（維持 + 上位切り候補2〜3個）
                opts_raw = []
                if dr["keep"]:
                    opts_raw.append({
                        "choice_id": "keep",
                        "label": f"そのまま維持（{n + 1}枚）",
                        "tile": None,
                        "summary": dr["keep"]["summary"],
                        "badge": dr["keep"]["badge"],
                        "yaku": dr["keep"]["yaku"],
                        "kind": dr["keep"]["kind"],
                        "score": _cond_score(dr["keep"], cond_key),
                    })
                seen_d = set()
                for disc in dr["discards"][:3]:
                    if disc["discard"] in seen_d:
                        continue
                    seen_d.add(disc["discard"])
                    opts_raw.append({
                        "choice_id": f"cut_{disc['discard']}",
                        "label": f"打 {disc['discard_name']}（{disc['after_code']}）",
                        "tile": make_tile_dict(disc["discard"], suit),
                        "summary": disc["summary"],
                        "badge": disc["badge"],
                        "yaku": disc["yaku"],
                        "kind": disc["kind"],
                        "score": _cond_score(disc, cond_key),
                    })
                if len(opts_raw) < 2:
                    continue
                opts_raw.sort(key=lambda o: -o["score"])
                # 最善と次善に明確な差（>= 40）がある問題のみ採用（曖昧な同点問を排除）
                if opts_raw[0]["score"] - opts_raw[1]["score"] >= 40:
                    valid_draws.append((dr, cond_key, opts_raw))

        if not valid_draws:
            continue

        # 雀頭ありとヘッドレスで正解が切り替わる面白いツモを優先ピックアップ
        interesting = [v for v in valid_draws if v[0]["best_has_head"]["action_label"] != v[0]["best_headless"]["action_label"]]
        dr, cond_key, opts_raw = rng.choice(interesting or valid_draws)

        best_opt = opts_raw[0]
        rng.shuffle(opts_raw)

        cond_label = "他色に確定雀頭あり（面子完成・打点優先）" if cond_key == "has_head" else "他色に雀頭なし（ヘッドレス・雀頭＋良形優先）"
        other_cond_best = dr["best_headless"] if cond_key == "has_head" else dr["best_has_head"]
        other_cond_label = "ヘッドレス（他色に雀頭なし）" if cond_key == "has_head" else "他色に確定雀頭あり"

        contrast_note = ""
        if other_cond_best and other_cond_best["action_label"] != best_opt["label"]:
            contrast_note = (
                f"\n・**参考（反対の状況）**：もし【{other_cond_label}】なら "
                f"**{other_cond_best['action_label']}**（{other_cond_best['summary']}）が有力になります。"
            )

        detail_lines = "\n".join(
            f"・**{o['label']}**：{o['summary']}" + (f"（{'・'.join(o['yaku'])}）" if o["yaku"] else "")
            for o in sorted(opts_raw, key=lambda x: -x["score"])
        )

        explanation = (
            f"【{analysis['shape_code']}】に **{dr['draw_code']}** をツモり、条件が【{cond_label}】のとき、"
            f"最善は **{best_opt['label']}**（{best_opt['badge']}）です。\n"
            f"{detail_lines}{contrast_note}"
        )

        return {
            "mode": "draw_drill",
            "quiz_type": "draw_action",
            "input_kind": "single_choice",
            "category_label": f"🧩 ツモ時最適対処（{n}枚形）",
            "shape_code": analysis["shape_code"],
            "shape_name": item["name"],
            "suit": suit,
            "tiles": analysis["tiles"],
            "drawn_tile": dr["tile"],
            "drawn_code": dr["draw_code"],
            "prompt": f"複合形【{analysis['shape_code']}】に「{dr['draw_name']}」をツモ！条件が【{cond_label}】のとき、最も適切な対処はどれ？",
            "situation_badges": [f"{n}枚形", f"ツモ: {dr['draw_code']}", cond_label],
            "options": [
                {
                    "choice_id": o["choice_id"],
                    "label": o["label"],
                    "tile": o["tile"],
                    "context": "手牌の他色から1枚切ってこの複合形を拡張する" if o["choice_id"] == "keep" else f"この牌を切って形を整える",
                }
                for o in opts_raw
            ],
            "options_detail": [
                {
                    "choice_id": o["choice_id"],
                    "label": o["label"],
                    "badge": o["badge"],
                    "summary": o["summary"],
                    "is_correct": o["choice_id"] == best_opt["choice_id"],
                }
                for o in opts_raw
            ],
            "correct_choice_id": best_opt["choice_id"],
            "correct_label": best_opt["label"],
            "explanation": explanation,
            "analyze_shape_code": analysis["shape_code"],
        }
    return None


def _cond_score(ev: Dict[str, Any], cond_key: str) -> int:
    sc = int(ev.get("rank_score", 0))
    kind = ev.get("kind", "")
    waits = ev.get("waits") or []
    wt = int(ev.get("wait_tiles", 0))
    if cond_key == "has_head":
        if kind == "mentsu_complete":
            sc += 350
        elif kind == "mentsu_tenpai":
            sc += 180
        elif kind == "mentsu_pair_complete":
            sc += 20
    else:
        if kind == "mentsu_pair_complete":
            sc += 420
        elif kind == "pair_tenpai":
            sc += 360 if (len(waits) >= 2 and wt >= 5) else 220
        elif kind == "mentsu_complete":
            sc += 30
    return sc


def _build_waits_quiz(rng: random.Random, length_filter: str = "all") -> Optional[Dict[str, Any]]:
    """複合テンパイ形（4/5/7/8/10枚形、または6枚形＋1枚ツモの7枚形）を分解して待ち牌をすべて当てるクイズ"""
    pool = _pick_catalog_pool(length_filter)
    rng.shuffle(pool)

    for item in pool:
        suit = rng.choice(SUIT_CHARS)
        mirror = rng.choice([False, True])
        digits = _mirror_digits(item["digits"], mirror)
        counts, _, nums = parse_single_suit_shape(f"{digits}{suit}")
        n = len(nums)

        target_counts = None
        wait_mode = None
        wait_info = None
        origin_note = ""

        # 直接テンパイ形（4, 7, 10枚 → 雀頭込み / 5, 8枚 → 面子完成）
        if n % 3 == 1:
            wi = find_waits_with_pair(counts)
            if len(wi["waits"]) >= 2:
                target_counts, wait_mode, wait_info = counts, "pair", wi
        elif n % 3 == 2:
            wi = find_waits_mentsu_only(counts)
            if len(wi["waits"]) >= 2:
                target_counts, wait_mode, wait_info = counts, "mentsu", wi

        # 6枚・9枚形などの場合は、良形テンパイになるツモ1枚を足した7枚・10枚形で出題！
        if target_counts is None:
            cand_added = []
            for d in range(1, 10):
                if counts[d - 1] >= 4:
                    continue
                nxt = add_tile(counts, d)
                if (n + 1) % 3 == 1:
                    wi = find_waits_with_pair(nxt)
                    if len(wi["waits"]) >= 2 and wi["total_tiles"] >= 5:
                        cand_added.append((nxt, "pair", wi, f"{digits}{suit} に {d}{suit} がくっついた形"))
                elif (n + 1) % 3 == 2:
                    wi = find_waits_mentsu_only(nxt)
                    if len(wi["waits"]) >= 2 and wi["total_tiles"] >= 5:
                        cand_added.append((nxt, "mentsu", wi, f"{digits}{suit} に {d}{suit} がくっついた形"))
            if cand_added:
                target_counts, wait_mode, wait_info, origin_note = rng.choice(cand_added)

        if target_counts is None or wait_info is None:
            continue

        t_digits = counts_to_digits(target_counts)
        t_code = f"{t_digits}{suit}"
        t_len = sum(target_counts)
        t_analysis = analyze_compound_shape(t_code)
        correct_nums = list(wait_info["waits"])
        correct_str = "・".join(f"{w}{suit}" for w in correct_nums)

        mode_label = (
            f"{(t_len - 1) // 3}面子＋1雀頭が完成する待ち"
            if wait_mode == "pair"
            else f"{(t_len + 1) // 3}面子が完成する待ち（他色に雀頭あり）"
        )

        decomp_hint = ""
        if t_analysis["decompositions"]:
            d0 = t_analysis["decompositions"][0]
            decomp_hint = f"\n・**分解のコツ**：`{d0['expr']}`（{d0['label']}）"

        detail_lines = "\n".join(
            f"・**{d['wait']}{suit}（残{d['remaining']}枚）**：`{d['decomp']}`"
            + (f"【{'・'.join(y for y in d['yaku'] if y in ('一盃口', '二盃口', '一気通貫', '三暗刻'))}】" if any(y in ("一盃口", "二盃口", "一気通貫", "三暗刻") for y in d["yaku"]) else "")
            for d in wait_info["details"]
        )
        orig_line = f"（※ {origin_note}）\n" if origin_note else ""
        explanation = (
            f"複合形 **{t_code}**（{t_len}枚・{wait_info['wait_class']}）の待ち牌は "
            f"**{correct_str}（計{len(correct_nums)}種 {wait_info['total_tiles']}枚）** です。\n"
            f"{orig_line}{detail_lines}{decomp_hint}"
        )

        return {
            "mode": "draw_drill",
            "quiz_type": "waits",
            "input_kind": "multi_tile",
            "category_label": f"🎯 分解・待ち牌当て（{t_len}枚形）",
            "shape_code": t_code,
            "shape_name": item["name"],
            "suit": suit,
            "tiles": counts_to_tiles(target_counts, suit),
            "drawn_tile": None,
            "prompt": f"複合形【{t_code}】（{t_len}枚）を分解して、【{mode_label}】となる待ち牌をすべて選べ！",
            "situation_badges": [f"{t_len}枚形", mode_label, "1〜9から複数選択"],
            "picker_tiles": [make_tile_dict(i, suit) for i in range(1, 10)],
            "correct_nums": correct_nums,
            "correct_label": f"{correct_str}（{wait_info['wait_class']}・計{wait_info['total_tiles']}枚）",
            "explanation": explanation,
            "analyze_shape_code": t_code,
        }
    return None


def _build_compat_slim_quiz(rng: random.Random, length_filter: str = "all") -> Optional[Dict[str, Any]]:
    """
    Mode 3A: 6ブロック過多等で1枚外すとき、「他色に確定雀頭あり」vs「ヘッドレス」で
    最適打牌が切り替わる複合形の状況判断クイズ。
    """
    pool = _pick_catalog_pool(length_filter)
    rng.shuffle(pool)

    for item in pool:
        suit = rng.choice(SUIT_CHARS)
        mirror = rng.choice([False, True])
        digits = _mirror_digits(item["digits"], mirror)
        analysis = analyze_compound_shape(f"{digits}{suit}")
        slims = analysis["slim_discards"]
        if len(slims) < 2:
            continue

        # 雀頭あり最適とヘッドレス最適を比較
        hh_ranked = sorted(slims, key=lambda s: -_cond_score(s, "has_head"))
        hl_ranked = sorted(slims, key=lambda s: -_cond_score(s, "headless"))
        if hh_ranked[0]["discard"] == hl_ranked[0]["discard"]:
            continue

        cond_key = rng.choice(["has_head", "headless"])
        ranked = hh_ranked if cond_key == "has_head" else hl_ranked
        other_best = hl_ranked[0] if cond_key == "has_head" else hh_ranked[0]
        if _cond_score(ranked[0], cond_key) - _cond_score(ranked[1], cond_key) < 40:
            continue

        best = ranked[0]
        opts = list(ranked[:3])
        rng.shuffle(opts)

        cond_label = "他色に確定雀頭あり（純粋に面子効率を優先）" if cond_key == "has_head" else "他色に雀頭なし（ヘッドレス・雀頭確保を優先）"
        other_label = "ヘッドレス（他色に雀頭なし）" if cond_key == "has_head" else "他色に確定雀頭あり"

        detail_lines = "\n".join(
            f"・**打 {s['discard_name']} → {s['after_code']}**（{s['badge']}）：{s['summary']}"
            for s in ranked[:3]
        )
        explanation = (
            f"複合形 **{analysis['shape_code']}** から6ブロック整理で1枚外す場合、【{cond_label}】なら "
            f"**打 {best['discard_name']}（残り {best['after_code']}）** が最善です。\n"
            f"{detail_lines}\n"
            f"・**他構成との違い**：逆に【{other_label}】のときは **打 {other_best['discard_name']} → {other_best['after_code']}**（{other_best['badge']}）が最善に切り替わります！"
        )

        return {
            "mode": "compat_drill",
            "quiz_type": "compat_slim",
            "input_kind": "single_choice",
            "category_label": f"🤝 相性・1枚外し判断（{analysis['tile_count']}枚形）",
            "shape_code": analysis["shape_code"],
            "shape_name": item["name"],
            "suit": suit,
            "tiles": analysis["tiles"],
            "drawn_tile": None,
            "prompt": f"6ブロック過多で複合形【{analysis['shape_code']}】から1枚外す場面。条件が【{cond_label}】のとき、最も相性の良い1枚外しはどれ？",
            "situation_badges": ["6ブロック整理（1枚外し）", cond_label],
            "options": [
                {
                    "choice_id": f"cut_{o['discard']}",
                    "label": f"打 {o['discard_name']}（残り {o['after_code']}）",
                    "tile": o["tile"],
                    "tiles": o["after_tiles"],
                    "context": f"{o['discard_name']}を切って {o['after_code']} にする",
                }
                for o in opts
            ],
            "options_detail": [
                {
                    "choice_id": f"cut_{o['discard']}",
                    "label": f"打 {o['discard_name']}（残り {o['after_code']}）",
                    "badge": o["badge"],
                    "summary": o["summary"],
                    "is_correct": o["discard"] == best["discard"],
                }
                for o in opts
            ],
            "correct_choice_id": f"cut_{best['discard']}",
            "correct_label": f"打 {best['discard_name']}（残り {best['after_code']}）",
            "explanation": explanation,
            "analyze_shape_code": analysis["shape_code"],
        }
    return None


def _build_compat_compare_quiz(rng: random.Random, length_filter: str = "all") -> Optional[Dict[str, Any]]:
    """
    Mode 3B: 指定された他構成（ヘッドレス vs 確定雀頭あり）とより相性が良い複合形を2択で比較するクイズ。
    """
    pool = _pick_catalog_pool(length_filter)
    if len(pool) < 2:
        pool = list(COMPOUND_SHAPE_CATALOG)

    cond_key = rng.choice(["headless", "has_head"])
    cond_label = (
        "他色に雀頭がない（ヘッドレス・雀頭確保＋良形変化を重視）"
        if cond_key == "headless"
        else "他色に確定雀頭がある（純粋な面子完成の広さを重視）"
    )

    def shape_power(an: Dict[str, Any]) -> Tuple[int, str]:
        uk = an["ukeire_summary"]
        cs = an["current_state"]
        if cond_key == "headless":
            has_pair_slim = any(s["kind"] == "mentsu_pair_complete" for s in an["slim_discards"])
            wp = an["current_waits_pair"]
            p = (
                uk["pair_complete_tiles"]
                + uk["good_tenpai_tiles"]
                + (wp["total_tiles"] if wp and wp["is_good_wait"] else 0)
                + (12 if cs["kind"] == "mentsu_pair_complete" else 0)
                + (6 if has_pair_slim else 0)
            )
            desc = f"雀頭確保・良形テンパイ関連の受けが計 {p} ポイント（良形変化 {uk['good_tenpai_tiles']}枚 / 雀頭完成 {uk['pair_complete_tiles']}枚）"
            return p, desc
        wm = an["current_waits_mentsu"]
        p = (
            uk["mentsu_complete_tiles"]
            + (wm["total_tiles"] if wm and wm["is_good_wait"] else 0)
            + (12 if cs["kind"] == "mentsu_complete" else 0)
        )
        desc = f"純粋な面子完成の受けが計 {p} ポイント（面子完成ツモ {uk['mentsu_complete_tiles']}枚）"
        return p, desc

    for _ in range(40):
        a_item, b_item = rng.sample(pool, 2)
        # 同じ枚数帯どうしで比較するとより実戦的で学びが大きい
        if abs(len(a_item["digits"]) - len(b_item["digits"])) > 1:
            continue
        suits = rng.sample(SUIT_CHARS, 2)
        a_dig = _mirror_digits(a_item["digits"], rng.choice([False, True]))
        b_dig = _mirror_digits(b_item["digits"], rng.choice([False, True]))
        an_a = analyze_compound_shape(f"{a_dig}{suits[0]}")
        an_b = analyze_compound_shape(f"{b_dig}{suits[1]}")
        pa, da = shape_power(an_a)
        pb, db = shape_power(an_b)
        if abs(pa - pb) < 6:
            continue

        a_wins = pa > pb
        opts = [
            {
                "choice_id": "opt_0",
                "label": f"{an_a['shape_code']}（{an_a['tile_count']}枚・{a_item['name']}）",
                "tiles": an_a["tiles"],
                "context": f"現在：{an_a['current_state']['badge']}",
                "badge": f"相性スコア {pa}",
                "summary": da,
                "is_correct": a_wins,
                "shape_code": an_a["shape_code"],
            },
            {
                "choice_id": "opt_1",
                "label": f"{an_b['shape_code']}（{an_b['tile_count']}枚・{b_item['name']}）",
                "tiles": an_b["tiles"],
                "context": f"現在：{an_b['current_state']['badge']}",
                "badge": f"相性スコア {pb}",
                "summary": db,
                "is_correct": not a_wins,
                "shape_code": an_b["shape_code"],
            },
        ]
        winner = opts[0] if a_wins else opts[1]
        explanation = (
            f"【{cond_label}】の手牌構成とより相性が良いのは **{winner['shape_code']}** です。\n"
            f"・**{an_a['shape_code']}**：{da}\n"
            f"・**{an_b['shape_code']}**：{db}"
        )
        return {
            "mode": "compat_drill",
            "quiz_type": "compat_compare",
            "input_kind": "single_choice",
            "category_label": "🤝 他構成との相性比較",
            "shape_code": winner["shape_code"],
            "shape_name": f"{an_a['shape_code']} vs {an_b['shape_code']}",
            "suit": suits[0],
            "tiles": None,
            "drawn_tile": None,
            "prompt": f"手牌の残り部分が【{cond_label}】のとき、より相性が良く価値が高い複合形はどちら？",
            "situation_badges": ["他構成との相性比較", cond_label],
            "options": [
                {
                    "choice_id": o["choice_id"],
                    "label": o["label"],
                    "tiles": o["tiles"],
                    "context": o["context"],
                }
                for o in opts
            ],
            "options_detail": [
                {
                    "choice_id": o["choice_id"],
                    "label": o["label"],
                    "badge": o["badge"],
                    "summary": o["summary"],
                    "is_correct": o["is_correct"],
                }
                for o in opts
            ],
            "correct_choice_id": winner["choice_id"],
            "correct_label": winner["label"],
            "explanation": explanation,
            "analyze_shape_code": winner["shape_code"],
        }
    return None


def generate_compound_quiz(
    mode: str = "draw_drill",
    quiz_type: str = "all",
    length_filter: str = "all",
    seed: Optional[int] = None,
) -> Dict[str, Any]:
    """
    複合形クイズを生成してキャッシュに登録し、公開用辞書を返す。
    mode: "draw_drill" | "compat_drill"
    quiz_type:
      draw_drill時: "all" | "ukeire" | "draw_action" | "waits"
      compat_drill時: "all" | "compat_slim" | "compat_compare"
    """
    rng = random.Random(seed)
    m = (mode or "draw_drill").strip().lower()
    qt = (quiz_type or "all").strip().lower()

    raw: Optional[Dict[str, Any]] = None
    if m == "compat_drill":
        order = ["compat_slim", "compat_compare"] if qt == "all" else [qt, "compat_compare", "compat_slim"]
        if qt == "all":
            rng.shuffle(order)
        for cand in order:
            raw = _build_compat_slim_quiz(rng, length_filter) if cand == "compat_slim" else _build_compat_compare_quiz(rng, length_filter)
            if raw is not None:
                break
        if raw is None:
            raw = _build_compat_compare_quiz(rng, "all")
    else:
        order = ["ukeire", "draw_action", "waits"] if qt == "all" else [qt, "draw_action", "ukeire", "waits"]
        if qt == "all":
            rng.shuffle(order)
        for cand in order:
            if cand == "ukeire":
                raw = _build_ukeire_quiz(rng, length_filter)
            elif cand == "draw_action":
                raw = _build_draw_action_quiz(rng, length_filter)
            else:
                raw = _build_waits_quiz(rng, length_filter)
            if raw is not None:
                break
        if raw is None:
            raw = _build_draw_action_quiz(rng, "all") or _build_waits_quiz(rng, "all")

    assert raw is not None
    qid = f"csq_{uuid.uuid4().hex[:12]}"
    raw["quiz_id"] = qid
    _CS_QUIZ_CACHE[qid] = raw
    while len(_CS_QUIZ_CACHE) > _CS_QUIZ_CACHE_LIMIT:
        _CS_QUIZ_CACHE.popitem(last=False)

    public: Dict[str, Any] = {
        "quiz_id": qid,
        "mode": raw["mode"],
        "quiz_type": raw["quiz_type"],
        "input_kind": raw["input_kind"],
        "category_label": raw["category_label"],
        "shape_code": raw["shape_code"],
        "shape_name": raw["shape_name"],
        "suit": raw["suit"],
        "tiles": raw.get("tiles"),
        "drawn_tile": raw.get("drawn_tile"),
        "prompt": raw["prompt"],
        "situation_badges": raw["situation_badges"],
    }
    if raw["input_kind"] == "multi_tile":
        public["picker_tiles"] = raw["picker_tiles"]
    else:
        public["options"] = raw["options"]
    return public


def evaluate_compound_quiz_answer(
    quiz_id: str,
    selected_choice_id: Optional[str] = None,
    selected_nums: Optional[List[int]] = None,
) -> Optional[Dict[str, Any]]:
    raw = _CS_QUIZ_CACHE.get(quiz_id)
    if raw is None:
        return None

    if raw["input_kind"] == "multi_tile":
        sel_set = sorted({int(x) for x in (selected_nums or []) if 1 <= int(x) <= 9})
        cor_set = list(raw["correct_nums"])
        hits = [x for x in sel_set if x in cor_set]
        missed = [x for x in cor_set if x not in sel_set]
        extras = [x for x in sel_set if x not in cor_set]
        is_correct = len(missed) == 0 and len(extras) == 0
        return {
            "status": "ok",
            "quiz_id": quiz_id,
            "mode": raw["mode"],
            "quiz_type": raw["quiz_type"],
            "input_kind": "multi_tile",
            "is_correct": is_correct,
            "correct_nums": cor_set,
            "selected_nums": sel_set,
            "hits": hits,
            "missed": missed,
            "extras": extras,
            "correct_label": raw["correct_label"],
            "explanation": raw["explanation"],
            "analyze_shape_code": raw["analyze_shape_code"],
        }

    is_correct = str(selected_choice_id) == str(raw["correct_choice_id"])
    options_detail = []
    for d in raw.get("options_detail", []):
        options_detail.append({
            **d,
            "is_selected": str(d["choice_id"]) == str(selected_choice_id),
        })
    return {
        "status": "ok",
        "quiz_id": quiz_id,
        "mode": raw["mode"],
        "quiz_type": raw["quiz_type"],
        "input_kind": "single_choice",
        "is_correct": is_correct,
        "correct_choice_id": raw["correct_choice_id"],
        "correct_label": raw["correct_label"],
        "options_detail": options_detail,
        "explanation": raw["explanation"],
        "analyze_shape_code": raw["analyze_shape_code"],
    }
