import random
import uuid
from collections import OrderedDict
from typing import Any, Dict, List, Optional, Tuple

from backend.genma_theory.tables import (
    BETAORI_SAFETY_TABLE,
    ISOLATED_DETAILED_TABLES,
    ISOLATED_PRIORITY_TABLE,
    PUSH_FOLD_MATRICES,
    get_isolated_cross_graph,
)
from backend.tiles import code_to_tile34, tile34_to_dict, tile34_to_ja

_QUIZ_CACHE: "OrderedDict[str, Dict[str, Any]]" = OrderedDict()
_QUIZ_CACHE_LIMIT = 200

SUIT_CHARS = ("m", "p", "s")
SUIT_JA = {"m": "萬", "p": "筒", "s": "索"}


def _make_tile(code: str) -> Dict[str, Any]:
    t34, aka = code_to_tile34(code)
    return tile34_to_dict(t34, aka=aka)


def _instantiate_isolated_option(entry: Dict[str, Any], rng: random.Random, used_suits: List[str]) -> Dict[str, Any]:
    """孤立牌テーブルの1エントリから具体的な牌と場況テキストを生成する"""
    eid = entry["id"]
    avail_suits = [s for s in SUIT_CHARS if s not in used_suits] or list(SUIT_CHARS)
    suit = rng.choice(avail_suits)
    used_suits.append(suit)

    if eid == "iso_01_otakaze":
        code = rng.choice(["3z", "4z"])
        tile = _make_tile(code)
        ctx = f"オタ風（東場・南家での{tile['name']}・役なし）"
    elif eid == "iso_02_edge_overlap":
        low = rng.choice([True, False])
        code = f"{1 if low else 9}{suit}"
        tile = _make_tile(code)
        partner = _make_tile(f"{4 if low else 6}{suit}")
        ctx = f"手牌に「{partner['name']}」あり（受け入れ被りの端牌）"
    elif eid == "iso_03_edge_solo":
        code = f"{rng.choice([1, 9])}{suit}"
        tile = _make_tile(code)
        ctx = "周辺牌なし（単独の端牌 1・9）"
    elif eid == "iso_04_yakuhai_1cut":
        code = rng.choice(["5z", "6z", "7z"])
        tile = _make_tile(code)
        ctx = f"場に1枚切れの役牌（{tile['name']}・残り2枚）"
    elif eid == "iso_05_28_overlap":
        low = rng.choice([True, False])
        code = f"{2 if low else 8}{suit}"
        tile = _make_tile(code)
        partner = _make_tile(f"5{suit}")
        ctx = f"手牌に「{partner['name']}」あり（受け入れ被りの 2・8）"
    elif eid == "iso_06_yakuhai_live":
        code = rng.choice(["5z", "6z", "7z", "1z"])
        tile = _make_tile(code)
        ctx = f"生牌（0枚切れ）の役牌（{tile['name']}・残り3枚）"
    elif eid == "iso_07_28_solo":
        code = f"{rng.choice([2, 8])}{suit}"
        tile = _make_tile(code)
        ctx = "周辺牌なし（単独の 2・8 牌）"
    elif eid == "iso_08_37_overlap":
        low = rng.choice([True, False])
        code = f"{3 if low else 7}{suit}"
        tile = _make_tile(code)
        partner = _make_tile(f"{6 if low else 4}{suit}")
        ctx = f"手牌に「{partner['name']}」あり（受け入れ被りの 3・7）"
    elif eid == "iso_09_37_solo":
        code = f"{rng.choice([3, 7])}{suit}"
        tile = _make_tile(code)
        ctx = "周辺牌なし（単独の 3・7 牌）"
    elif eid == "iso_10_456_solo":
        code = f"{rng.choice([4, 5, 6])}{suit}"
        tile = _make_tile(code)
        ctx = "周辺牌なし（単独の 4・5・6 牌 / 赤なし）"
    elif eid == "iso_11_dora_soba":
        dora_n = rng.choice([4, 5, 6])
        soba_n = dora_n - 1 if rng.choice([True, False]) else dora_n + 1
        code = f"{soba_n}{suit}"
        tile = _make_tile(code)
        dora_tile = _make_tile(f"{dora_n}{suit}")
        ctx = f"ドラ「{dora_tile['name']}」の隣（ドラそば中張牌）"
    else:  # iso_12_dora_aka
        if rng.choice([True, False]):
            code = f"0{suit}"
            tile = _make_tile(code)
            ctx = "赤5ドラ（孤立でも確定1翻）"
        else:
            code = f"{rng.choice([3, 4, 6, 7])}{suit}"
            tile = _make_tile(code)
            ctx = f"表ドラそのもの（{tile['name']}・確定1翻）"

    return {
        "ref_id": eid,
        "order": entry["order"],
        "tier": entry["tier"],
        "name": entry["name"],
        "tile": tile,
        "context": ctx,
        "reason": entry["reason"],
    }


def _generate_isolated_quiz(rng: random.Random, num_choices: int = 2) -> Dict[str, Any]:
    """孤立牌の切り順比較クイズ（価値が最も低く先に切るべき牌を選ぶ）"""
    n = 3 if num_choices >= 3 else 2
    # 実戦で迷いやすい適度な距離（order差 1〜6）のペア/トリオを抽出
    pool = list(ISOLATED_PRIORITY_TABLE)
    chosen_entries: List[Dict[str, Any]] = []
    for _ in range(30):
        sample = rng.sample(pool, n)
        orders = sorted(e["order"] for e in sample)
        min_gap = min(orders[i + 1] - orders[i] for i in range(len(orders) - 1))
        max_gap = orders[-1] - orders[0]
        if min_gap >= 1 and max_gap <= (7 if n == 2 else 9):
            chosen_entries = sample
            break
    if not chosen_entries:
        chosen_entries = rng.sample(pool, n)

    rng.shuffle(chosen_entries)
    used_suits: List[str] = []
    options = []
    for idx, ent in enumerate(chosen_entries):
        inst = _instantiate_isolated_option(ent, rng, used_suits)
        inst["choice_id"] = f"opt_{idx}"
        options.append(inst)

    # 最も order が小さいもの（価値が低い＝先に切るべき牌）が正解
    best_opt = min(options, key=lambda o: o["order"])
    sorted_opts = sorted(options, key=lambda o: o["order"])

    compare_line = " ＞ ".join(
        f"{o['tile']['name']}（#{o['order']} {o['name']}）" for o in sorted_opts
    )
    explanation = (
        f"『現代麻雀技術論』の孤立牌切り順（先に切る順）は【{compare_line}】です。\n"
        f"正解の「{best_opt['tile']['name']}（{best_opt['context']}）」は、{best_opt['reason']}"
    )

    return {
        "category": "isolated",
        "category_label": "🀄 孤立牌の切り順比較（基本）",
        "ref_tab": "isolated",
        "prompt": "序盤の平場（東1局・3巡目・5ブロック未確定）で、最も価値が低く『先に切るべき』孤立牌はどれ？",
        "situation_badges": ["東1局・3巡目", "平場・メンゼン進行", "先に切る牌を選択"],
        "options": options,
        "correct_choice_id": best_opt["choice_id"],
        "explanation": explanation,
        "highlight_ref_ids": [o["ref_id"] for o in sorted_opts],
    }


def _instantiate_isolated_detailed_option(
    entry: Dict[str, Any],
    rng: random.Random,
    used_suits: List[str],
    table_size: int,
) -> Dict[str, Any]:
    """周辺牌あり孤立牌テーブルの1エントリから、色・左右反転をランダム化した牌姿を生成する"""
    if entry.get("is_honor"):
        code = rng.choice(["3z", "4z"])
        tile = _make_tile(code)
        return {
            "ref_id": entry["id"],
            "order": entry["order"],
            "table_size": table_size,
            "tier": entry["tier"],
            "name": entry["name"],
            "tile": tile,
            "tiles": [tile],
            "target_index": 0,
            "shape_code": tile["name"],
            "canonical_shape": entry["shape_label"],
            "is_mirrored": False,
            "extra_condition": entry.get("extra_condition", ""),
            "label": f"孤立客風牌「{tile['name']}」",
            "context": f"比較基準：オタ風（東場・南家での{tile['name']}・役なし）",
            "reason": entry["reason"],
        }

    avail_suits = [s for s in SUIT_CHARS if s not in used_suits] or list(SUIT_CHARS)
    suit = rng.choice(avail_suits)
    used_suits.append(suit)

    base_nums: List[int] = list(entry["nums"])
    base_target_pos: int = int(entry["target_pos"])
    mirror = rng.choice([False, True])

    if mirror:
        nums = [10 - n for n in reversed(base_nums)]
        target_index = len(nums) - 1 - base_target_pos
    else:
        nums = base_nums
        target_index = base_target_pos

    is_mirrored = nums != base_nums
    tiles = [_make_tile(f"{n}{suit}") for n in nums]
    target_tile = tiles[target_index]
    digits_str = "".join(str(n) for n in nums)
    shape_code = f"{digits_str}{suit}"
    extra_cond = entry.get("extra_condition", "")

    if len(tiles) == 1:
        label = f"単独「{target_tile['name']}」（{shape_code}）"
        ctx = "周辺牌なし（比較基準の単独孤立牌）"
    else:
        label = f"{shape_code} の「{target_tile['name']}」"
        ctx = f"牌姿 {shape_code} から余剰・孤立の「{target_tile['name']}」を切る場合"
    if extra_cond:
        ctx += f"【条件：{extra_cond}】"

    return {
        "ref_id": entry["id"],
        "order": entry["order"],
        "table_size": table_size,
        "tier": entry["tier"],
        "name": entry["name"],
        "tile": target_tile,
        "tiles": tiles,
        "target_index": target_index,
        "shape_code": shape_code,
        "canonical_shape": entry["shape_label"],
        "is_mirrored": is_mirrored,
        "extra_condition": extra_cond,
        "label": label,
        "context": ctx,
        "reason": entry["reason"],
    }


_DIFFICULTY_META = {
    "normal": {
        "label": "標準",
        "within_gap_2": 8,
        "within_gap_3": 12,
        "cross_gap_2": 15,
        "cross_gap_3": 22,
    },
    "close": {
        "label": "難問・僅差",
        "within_gap_2": 3,
        "within_gap_3": 5,
        "cross_gap_2": 6,
        "cross_gap_3": 10,
    },
    "adjacent": {
        "label": "極限・超僅差",
        "within_gap_2": 2,
        "within_gap_3": 3,
        "cross_gap_2": 3,
        "cross_gap_3": 6,
    },
}

_GROUP_SHORT_LABEL = {"19": "1・9牌", "28": "2・8牌", "37": "3〜7牌"}


def _describe_cross_bridge(lo: Dict[str, Any], hi: Dict[str, Any]) -> str:
    """グループ横断ペアの優劣根拠となる基準ライン・橋渡しルールを説明する"""
    s_lo = lo["tier_score"]
    s_hi = hi["tier_score"]
    if lo["group"] == hi["group"]:
        return f"同一グループ（{_GROUP_SHORT_LABEL[lo['group']]}）内の基本序列"
    if s_lo < 25 and s_hi > 25:
        if lo["group"] == "37":
            return "逆転ライン：両側フォローの23578（単独2未満）＜ 単独2超えの強力コンボ"
        if lo["group"] == "28" and hi["group"] == "19":
            return "逆転ライン：フォロー付き2・8（単独2未満）＜ 単独2超えの最上位1・9コンボ（13468・1345）"
        return "基準ライン「単独2」をまたぐ比較（単独2未満 ＜ 単独2超え）"
    if s_lo < 34 and s_hi > 34:
        return "基準ライン「単独3」をまたぐ比較（単独3未満 ＜ 単独3超え）"
    if s_lo == 25 and s_hi > 25:
        return "基準牌「単独2」との直接比較（単独2 ＜ 2超えコンボ／3〜7牌）"
    if s_lo < 25 and s_hi == 25:
        return "基準牌「単独2」との直接比較（単独2未満のフォロー形 ＜ 単独2）"
    if s_lo < 34 and s_hi == 34:
        return "基準牌「単独3」との直接比較（単独3未満 ＜ 単独3）"
    if s_lo == 34 and s_hi > 34:
        return "基準牌「単独3」との直接比較（単独3 ＜ 3超えコンボ）"
    if s_lo <= 18 and s_hi <= 24:
        return "牌効率論15の橋渡し根拠（2457 ≒ 1346、258 ＞ 15）による1・9牌と2・8牌の序列"
    if 26 <= s_lo <= 33 and 26 <= s_hi <= 33:
        return "牌効率論15の橋渡し根拠（24579 ≒ 13468）による単独2超え帯の序列"
    return "Web版『現代麻雀技術論』牌効率論14〜16のグループ横断序列"


def _generate_isolated_cross_quiz(
    rng: random.Random,
    num_choices: int = 2,
    difficulty: str = "normal",
) -> Dict[str, Any]:
    """
    1・9牌 × 2・8牌 × 3〜7牌をまたいだ厳密なグループ横断比較クイズ。
    原典（牌効率論14〜16）の共有基準＆橋渡しルールから証明可能な全順序ペア/トリオのみを出題する。
    """
    n = 3 if num_choices >= 3 else 2
    diff = difficulty if difficulty in _DIFFICULTY_META else "normal"
    dmeta = _DIFFICULTY_META[diff]
    graph = get_isolated_cross_graph()
    nodes: Dict[str, Dict[str, Any]] = graph["nodes"]
    strictly_less: Dict[str, set] = graph["strictly_less"]
    all_ids = list(nodes.keys())

    chosen_nodes: List[Dict[str, Any]] = []
    if n == 2:
        max_gap = dmeta["cross_gap_2"]
        valid_pairs: List[Tuple[str, str]] = []
        for u in all_ids:
            nu = nodes[u]
            for v in strictly_less[u]:
                nv = nodes[v]
                if nu["group"] == nv["group"]:
                    continue
                gap = abs(nv["tier_score"] - nu["tier_score"])
                if gap <= max_gap:
                    valid_pairs.append((u, v))
        if not valid_pairs:
            for u in all_ids:
                for v in strictly_less[u]:
                    if nodes[u]["group"] != nodes[v]["group"]:
                        valid_pairs.append((u, v))
        u, v = rng.choice(valid_pairs)
        chosen_nodes = [nodes[u], nodes[v]]
    else:
        max_gap = dmeta["cross_gap_3"]
        valid_triples: List[Tuple[str, str, str]] = []
        for a in all_ids:
            na = nodes[a]
            for b in strictly_less[a]:
                nb = nodes[b]
                if abs(nb["tier_score"] - na["tier_score"]) > max_gap:
                    continue
                for c in strictly_less[b]:
                    nc = nodes[c]
                    if abs(nc["tier_score"] - na["tier_score"]) > max_gap:
                        continue
                    if len({na["group"], nb["group"], nc["group"]}) >= 2:
                        valid_triples.append((a, b, c))
        if not valid_triples:
            for a in all_ids:
                for b in strictly_less[a]:
                    for c in strictly_less[b]:
                        if len({nodes[a]["group"], nodes[b]["group"], nodes[c]["group"]}) >= 2:
                            valid_triples.append((a, b, c))
        a, b, c = rng.choice(valid_triples)
        chosen_nodes = [nodes[a], nodes[b], nodes[c]]

    # すでに厳密順序 a < b (< c) に並んでいるので、順位ランク(1..n)を付与した上でシャッフル
    ranked_pairs = [(idx + 1, node) for idx, node in enumerate(chosen_nodes)]
    ordered_nodes = list(chosen_nodes)
    rng.shuffle(ranked_pairs)

    used_suits: List[str] = []
    options = []
    for opt_idx, (cross_rank, node) in enumerate(ranked_pairs):
        grp_size = len(ISOLATED_DETAILED_TABLES[node["group"]]["rows"])
        inst = _instantiate_isolated_detailed_option(node, rng, used_suits, grp_size)
        inst["choice_id"] = f"opt_{opt_idx}"
        inst["cross_rank"] = cross_rank
        inst["source_group"] = node["group"]
        inst["source_group_label"] = _GROUP_SHORT_LABEL[node["group"]]
        inst["band_label"] = node["band_label"]
        inst["tier_score"] = node["tier_score"]
        inst["context"] = f"【{_GROUP_SHORT_LABEL[node['group']]}】{inst['context']}"
        options.append(inst)

    sorted_opts = sorted(options, key=lambda o: o["cross_rank"])
    best_opt = sorted_opts[0]

    ineq_parts = []
    mirror_notes = []
    for o in sorted_opts:
        canon_tag = f" / 基本形:{o['canonical_shape']}" if o.get("is_mirrored") else ""
        ineq_parts.append(
            f"{o['shape_code']}（{o['source_group_label']} #{o['order']}{canon_tag}）"
        )
        if o.get("is_mirrored"):
            mirror_notes.append(f"{o['shape_code']}＝{o['canonical_shape']}の反転形")

    bridge_notes = []
    for i in range(len(ordered_nodes) - 1):
        bn = _describe_cross_bridge(ordered_nodes[i], ordered_nodes[i + 1])
        if bn not in bridge_notes:
            bridge_notes.append(bn)

    compare_line = " ＜ ".join(ineq_parts)
    mirror_line = f"\n（※左右反転対応：{' ／ '.join(mirror_notes)}）" if mirror_notes else ""
    bridge_line = "\n・**横断比較のポイント**：" + " ／ ".join(bridge_notes)
    detail_lines = "\n".join(
        f"・**{o['label']}**（{o['source_group_label']} #{o['order']}/{o['table_size']}・{o['band_label']}）：{o['reason']}"
        for o in sorted_opts
    )

    explanation = (
        f"『現代麻雀技術論』グループ横断（1・9 × 2・8 × 3〜7）の価値序列（左ほど価値が低く先に切る）は\n"
        f"**{compare_line}** です。{mirror_line}{bridge_line}\n"
        f"{detail_lines}"
    )

    # 採点比較用に order はクロス内順位(1..n)を返す一方、元テーブル順位も保持
    for o in options:
        o["section_order"] = o["order"]
        o["order"] = o["cross_rank"]
        o["table_size"] = len(options)
        o["rank"] = f"{o['source_group_label']} #{o['section_order']} / {o['band_label']}"

    return {
        "category": "isolated_detailed",
        "category_label": f"🌐 孤立牌 グループ横断比較（{dmeta['label']}）",
        "ref_tab": "isolated_detailed",
        "ref_subgroup": "cross",
        "difficulty": diff,
        "prompt": "【1・9 × 2・8 × 3〜7 グループ横断比較】異なる数字帯の周辺牌付き孤立牌のうち、最も価値が低く『先に切るべき』なのはどれ？",
        "situation_badges": [
            "1・9 × 2・8 × 3〜7 横断",
            f"難易度: {dmeta['label']}",
            "先に切る牌を選択",
        ],
        "options": options,
        "correct_choice_id": best_opt["choice_id"],
        "explanation": explanation,
        "highlight_ref_ids": [o["ref_id"] for o in sorted_opts],
    }


def _generate_isolated_detailed_quiz(
    rng: random.Random,
    num_choices: int = 2,
    subgroup: str = "all",
    difficulty: str = "normal",
) -> Dict[str, Any]:
    """
    Web版『現代麻雀技術論』第1章 牌効率論14・15・16に基づく
    「周辺牌あり孤立牌」の超精密比較クイズ（最も価値が低く先に切るべき形を選ぶ）
    subgroup: "all" | "19" | "28" | "37" | "cross"
    difficulty: "normal" | "close" | "adjacent"
    """
    n = 3 if num_choices >= 3 else 2
    sg = (subgroup or "all").strip().lower()
    diff = (difficulty or "normal").strip().lower()
    if diff not in _DIFFICULTY_META:
        diff = "normal"

    if sg == "cross":
        return _generate_isolated_cross_quiz(rng, num_choices=n, difficulty=diff)

    if sg not in ("19", "28", "37"):
        sg = rng.choice(["19", "28", "37"])

    dmeta = _DIFFICULTY_META[diff]
    table_meta = ISOLATED_DETAILED_TABLES[sg]
    pool = list(table_meta["rows"])
    table_size = len(pool)

    # 難易度に応じた最大順位差で全有効組み合わせから一様抽出（100%難易度条件を厳守）
    max_allowed_gap = dmeta["within_gap_2"] if n == 2 else dmeta["within_gap_3"]
    chosen_entries: List[Dict[str, Any]] = []
    if n == 2:
        valid_pairs = [
            (pool[i], pool[j])
            for i in range(table_size)
            for j in range(i + 1, table_size)
            if (pool[j]["order"] - pool[i]["order"]) <= max_allowed_gap
        ]
        chosen_entries = list(rng.choice(valid_pairs))
    else:
        valid_triples = [
            (pool[i], pool[j], pool[k])
            for i in range(table_size)
            for j in range(i + 1, table_size)
            for k in range(j + 1, table_size)
            if (pool[k]["order"] - pool[i]["order"]) <= max_allowed_gap
        ]
        chosen_entries = list(rng.choice(valid_triples))

    rng.shuffle(chosen_entries)
    used_suits: List[str] = []
    options = []
    for idx, ent in enumerate(chosen_entries):
        inst = _instantiate_isolated_detailed_option(ent, rng, used_suits, table_size)
        inst["choice_id"] = f"opt_{idx}"
        options.append(inst)

    # 最も order が小さいもの（価値が低い＝先に切るべき牌）が正解
    best_opt = min(options, key=lambda o: o["order"])
    sorted_opts = sorted(options, key=lambda o: o["order"])

    ineq_parts = []
    mirror_notes = []
    for o in sorted_opts:
        canon_tag = f" / 基本形:{o['canonical_shape']}" if o.get("is_mirrored") else ""
        ineq_parts.append(f"{o['shape_code']}（#{o['order']}{canon_tag}）")
        if o.get("is_mirrored"):
            mirror_notes.append(f"{o['shape_code']}＝{o['canonical_shape']}の反転形")

    compare_line = " ＜ ".join(ineq_parts)
    detail_lines = "\n".join(
        f"・**{o['label']}**（#{o['order']}/{table_size}・{o['tier']}）：{o['reason']}"
        for o in sorted_opts
    )
    mirror_line = f"\n（※左右反転対応：{' ／ '.join(mirror_notes)}）" if mirror_notes else ""

    explanation = (
        f"『現代麻雀技術論』【{table_meta['section']}】の価値序列（左ほど価値が低く先に切る）は\n"
        f"**{compare_line}** です。{mirror_line}\n"
        f"{detail_lines}"
    )

    return {
        "category": "isolated_detailed",
        "category_label": f"🧩 孤立牌（周辺牌あり：{table_meta['short_label']}・{dmeta['label']}）",
        "ref_tab": "isolated_detailed",
        "ref_subgroup": sg,
        "difficulty": diff,
        "prompt": f"【{table_meta['section']}】周辺牌を含めて比較したとき、ハイライトされた対象牌のうち最も価値が低く『先に切るべき』なのはどれ？",
        "situation_badges": [
            table_meta["section"],
            f"難易度: {dmeta['label']}",
            "先に切る牌を選択",
        ],
        "options": options,
        "correct_choice_id": best_opt["choice_id"],
        "explanation": explanation,
        "highlight_ref_ids": [o["ref_id"] for o in sorted_opts],
    }


def _instantiate_betaori_option(entry: Dict[str, Any], rng: random.Random, used_suits: List[str]) -> Dict[str, Any]:
    """ベタオリ安全度ランク表の1エントリから具体的な牌と河場況テキストを生成する"""
    eid = entry["id"]
    avail_suits = [s for s in SUIT_CHARS if s not in used_suits] or list(SUIT_CHARS)
    suit = rng.choice(avail_suits)
    used_suits.append(suit)

    if eid == "safe_01_genbutsu":
        code = f"{rng.choice([2, 4, 6, 8])}{suit}"
        tile = _make_tile(code)
        ctx = f"リーチ者の河に「{tile['name']}」あり（現物）"
    elif eid == "safe_02_honor_34":
        code = rng.choice(["3z", "4z", "5z"])
        tile = _make_tile(code)
        ctx = f"場と手牌合わせて3枚見えの字牌（残り1枚）"
    elif eid == "safe_03_nochance_19":
        low = rng.choice([True, False])
        code = f"{1 if low else 9}{suit}"
        wall_t = _make_tile(f"{2 if low else 8}{suit}")
        tile = _make_tile(code)
        ctx = f"「{wall_t['name']}」が4枚見え（ノーチャンスの 1・9）"
    elif eid == "safe_04_honor_2cut":
        code = rng.choice(["3z", "4z", "6z"])
        tile = _make_tile(code)
        ctx = f"場に2枚切れの字牌（手牌と合わせ3枚見え）"
    elif eid == "safe_05_suji_19":
        low = rng.choice([True, False])
        code = f"{1 if low else 9}{suit}"
        suji_t = _make_tile(f"{4 if low else 6}{suit}")
        tile = _make_tile(code)
        ctx = f"リーチ者が「{suji_t['name']}」切り（スジの 1・9）"
    elif eid == "safe_06_nochance_28":
        low = rng.choice([True, False])
        code = f"{2 if low else 8}{suit}"
        wall_t = _make_tile(f"{3 if low else 7}{suit}")
        tile = _make_tile(code)
        ctx = f"「{wall_t['name']}」が4枚見え（ノーチャンスの 2・8）"
    elif eid == "safe_07_otakaze_1cut":
        code = rng.choice(["3z", "4z"])
        tile = _make_tile(code)
        ctx = "場に1枚切れのオタ風（客風・残り2枚）"
    elif eid == "safe_08_ryosuji_456":
        n = rng.choice([4, 5, 6])
        code = f"{n}{suit}"
        s_lo = _make_tile(f"{n - 3}{suit}")
        s_hi = _make_tile(f"{n + 3}{suit}")
        tile = _make_tile(code)
        ctx = f"「{s_lo['name']}・{s_hi['name']}」両方が通り（両スジ 4・5・6）"
    elif eid == "safe_09_yakuhai_1cut":
        code = rng.choice(["5z", "6z", "7z"])
        tile = _make_tile(code)
        ctx = "場に1枚切れの役牌（リーチ者の役になり得る・残り2枚）"
    elif eid == "safe_10_suji_28":
        low = rng.choice([True, False])
        code = f"{2 if low else 8}{suit}"
        suji_t = _make_tile(f"5{suit}")
        tile = _make_tile(code)
        ctx = f"リーチ者が「{suji_t['name']}」切り（スジの 2・8）"
    elif eid == "safe_11_otakaze_live":
        code = rng.choice(["3z", "4z"])
        tile = _make_tile(code)
        ctx = "場に0枚切れの生牌オタ風（客風）"
    elif eid == "safe_12_suji_37":
        low = rng.choice([True, False])
        code = f"{3 if low else 7}{suit}"
        suji_t = _make_tile(f"{6 if low else 4}{suit}")
        tile = _make_tile(code)
        ctx = f"リーチ者が「{suji_t['name']}」切り（スジの 3・7）"
    elif eid == "safe_13_yakuhai_live":
        code = rng.choice(["5z", "6z", "7z"])
        tile = _make_tile(code)
        ctx = "場に0枚切れの生牌役牌（三元牌／場風）"
    elif eid == "safe_14_onechance_or_musuji19":
        if rng.choice([True, False]):
            low = rng.choice([True, False])
            code = f"{1 if low else 9}{suit}"
            tile = _make_tile(code)
            ctx = "スジが通っていない無スジの 1・9"
        else:
            low = rng.choice([True, False])
            code = f"{2 if low else 8}{suit}"
            wall_t = _make_tile(f"{3 if low else 7}{suit}")
            tile = _make_tile(code)
            ctx = f"「{wall_t['name']}」が3枚見え（ワンチャンスの 2・8）"
    elif eid == "safe_15_katasuji456_musuji28":
        if rng.choice([True, False]):
            code = f"{rng.choice([2, 8])}{suit}"
            tile = _make_tile(code)
            ctx = "スジが通っていない無スジの 2・8"
        else:
            code = f"4{suit}"
            s_lo = _make_tile(f"1{suit}")
            tile = _make_tile(code)
            ctx = f"「{s_lo['name']}」のみ通り・7未通過（片スジ 4・5・6）"
    elif eid == "safe_16_musuji_37":
        code = f"{rng.choice([3, 7])}{suit}"
        tile = _make_tile(code)
        ctx = "スジが通っていない無スジの 3・7"
    else:  # safe_17_musuji_456
        code = f"{rng.choice([4, 5, 6])}{suit}"
        tile = _make_tile(code)
        ctx = "両側ともスジ未通過（両無スジの 4・5・6）"

    return {
        "ref_id": eid,
        "order": entry["order"],
        "rank": entry["rank"],
        "danger_range": entry["danger_range"],
        "name": entry["name"],
        "tile": tile,
        "context": ctx,
        "reason": entry["reason"],
    }


def _generate_betaori_quiz(rng: random.Random, num_choices: int = 2) -> Dict[str, Any]:
    """ベタオリ時の牌の安全度比較クイズ（最も安全な牌を選ぶ）"""
    n = 3 if num_choices >= 3 else 2
    # 現物(order=1)ばかり出ると簡単すぎるので、主に order 2〜17 の実戦で迷う比較を出題
    pool = [e for e in BETAORI_SAFETY_TABLE if e["order"] >= 2]
    chosen_entries: List[Dict[str, Any]] = []
    for _ in range(35):
        sample = rng.sample(pool, n)
        orders = sorted(e["order"] for e in sample)
        min_gap = min(orders[i + 1] - orders[i] for i in range(len(orders) - 1))
        max_gap = orders[-1] - orders[0]
        # 差が1〜6ランク程度の絶妙な実戦比較を優先（例: スジ19 vs 生牌役牌、両スジ456 vs スジ28 等）
        if min_gap >= 1 and max_gap <= (6 if n == 2 else 9):
            chosen_entries = sample
            break
    if not chosen_entries:
        chosen_entries = rng.sample(pool, n)

    rng.shuffle(chosen_entries)
    used_suits: List[str] = []
    options = []
    for idx, ent in enumerate(chosen_entries):
        inst = _instantiate_betaori_option(ent, rng, used_suits)
        inst["choice_id"] = f"opt_{idx}"
        options.append(inst)

    safest = min(options, key=lambda o: o["order"])
    sorted_opts = sorted(options, key=lambda o: o["order"])

    compare_line = " ＞ ".join(
        f"{o['tile']['name']}（[{o['rank']}] {o['name']} / 放銃率目安 {o['danger_range']}）"
        for o in sorted_opts
    )
    explanation = (
        f"『現代麻雀技術論』のベタオリ安全度順（安全な順）は【{compare_line}】です。\n"
        f"最も安全な「{safest['tile']['name']}（{safest['context']}）」を選ぶ根拠：{safest['reason']}"
    )

    turn = rng.randint(8, 13)
    return {
        "category": "betaori",
        "category_label": "🛡️ ベタオリ安全度比較",
        "ref_tab": "betaori",
        "prompt": f"他家から先制リーチ（{turn}巡目・現物なし）。ベタオリ時に最も安全で『優先して切るべき』牌はどれ？",
        "situation_badges": [f"{turn}巡目", "先制リーチ・現物なし", "最も安全な牌を選択"],
        "options": options,
        "correct_choice_id": safest["choice_id"],
        "explanation": explanation,
        "highlight_ref_ids": [o["ref_id"] for o in sorted_opts],
    }


_STAGE_COL_META = [
    ("early_suji", "序盤（5巡目）", "スジ牌（危険度 約4〜5%）", "1m", "スジ"),
    ("early_musuji", "序盤（5巡目）", "無スジ中張牌（危険度 約12〜15%）", "5m", "無スジ"),
    ("mid_suji", "中盤（9巡目）", "スジ牌（危険度 約4〜5%）", "2p", "スジ"),
    ("mid_musuji", "中盤（9巡目）", "無スジ中張牌（危険度 約12〜15%）", "5p", "無スジ"),
    ("late_suji", "終盤（13巡目）", "スジ牌（危険度 約4〜5%）", "8s", "スジ"),
    ("late_musuji", "終盤（13巡目）", "無スジ中張牌（危険度 約12〜15%）", "5s", "無スジ"),
]

_CHILD_POINTS_POOL = [1300, 2000, 2600, 3900, 5200, 8000, 12000]
_DEALER_POINTS_POOL = [1500, 2900, 3900, 5800, 7700, 12000]


def _generate_push_fold_quiz(rng: random.Random) -> Dict[str, Any]:
    """
    押し引き基準クイズ:
    - 形式A: 具体的な局面（親子・巡目・形・打点・切る牌の危険度）を見て「押す vs ベタオリ」を即断
    - 形式B: 2つの局面を比較して「より押し有利なのはどっち？」を判定
    """
    sub_kind = rng.choice(["push_or_fold", "push_or_fold", "compare_two"])

    if sub_kind == "push_or_fold":
        rel_key = rng.choice(list(PUSH_FOLD_MATRICES.keys()))
        mat = PUSH_FOLD_MATRICES[rel_key]
        row = rng.choice(mat["rows"])
        col_key, turn_label, danger_label, tile_code, danger_short = rng.choice(_STAGE_COL_META)
        cell = row[col_key]
        min_pts = int(cell["min_pts"])

        pts_pool = _DEALER_POINTS_POOL if rel_key == "dealer_vs_child" else _CHILD_POINTS_POOL
        # 基準から明確に押し or 明確に引きの打点を選ぶ（曖昧な境界直上を避ける）
        push_cands = [p for p in pts_pool if p >= min_pts and min_pts < 50000]
        fold_cands = [p for p in pts_pool if p <= min_pts - 1200]

        if push_cands and fold_cands:
            want_push = rng.choice([True, False])
        elif push_cands:
            want_push = True
        else:
            want_push = False

        my_pts = rng.choice(push_cands) if want_push else rng.choice(fold_cands)
        tile = _make_tile(tile_code)
        correct_id = "push" if want_push else "fold"

        options = [
            {
                "choice_id": "push",
                "name": "🔥 押す（勝負・追いかけ）",
                "context": f"自分の手牌（{my_pts:,}点・{row['hand_state']}）で「{tile['name']}（{danger_short}）」を勝負する",
                "tile": tile,
                "order": 1 if want_push else 2,
                "rank": "押し有利" if want_push else "引き有利",
            },
            {
                "choice_id": "fold",
                "name": "🛡️ 引く（ベタオリ）",
                "context": f"危険牌「{tile['name']}（{danger_short}）」を勝負せず、安全牌を抜いてベタオリに回る",
                "tile": None,
                "order": 1 if not want_push else 2,
                "rank": "引き有利" if not want_push else "押し有利",
            },
        ]

        verdict_ja = "押し有利（勝負）" if want_push else "引き有利（ベタオリ）"
        explanation = (
            f"【{mat['label']} ／ {row['hand_state']} ／ {turn_label} ／ {danger_short}】の現代麻雀技術論基準は「{cell['verdict']}」です。\n"
            f"今回の手牌は打点 {my_pts:,}点 のため、期待値基準では **{verdict_ja}** となります。\n"
            f"（ポイント：{mat['summary']}）"
        )

        return {
            "category": "push_fold",
            "category_label": "⚖️ 押し引き基準（押し vs オリ）",
            "ref_tab": "push_fold",
            "ref_matrix": rel_key,
            "prompt": f"【{mat['label']}】{turn_label}、自分の手は「{row['hand_state']}（想定打点 {my_pts:,}点）」。切る牌は「{tile['name']}（{danger_label}）」。押す？引く？",
            "situation_badges": [mat["label"], turn_label, row["hand_state"], f"打点 {my_pts:,}点", f"切り牌: {danger_short}"],
            "options": options,
            "correct_choice_id": correct_id,
            "explanation": explanation,
            "highlight_ref_ids": [f"{rel_key}:{row['state_id']}:{col_key}"],
        }

    # 形式B: 2局面比較（「より押し有利なのはどちら？」）
    def build_scenario() -> Tuple[Dict[str, Any], float]:
        rel_key = rng.choice(list(PUSH_FOLD_MATRICES.keys()))
        mat = PUSH_FOLD_MATRICES[rel_key]
        row = rng.choice(mat["rows"])
        col_key, turn_label, danger_label, tile_code, danger_short = rng.choice(_STAGE_COL_META)
        cell = row[col_key]
        min_pts = int(cell["min_pts"])
        pts_pool = _DEALER_POINTS_POOL if rel_key == "dealer_vs_child" else _CHILD_POINTS_POOL
        my_pts = rng.choice(pts_pool)
        # 押し有利スコア: 打点と要求打点の相対マージン
        eff_req = min(min_pts, 14000)
        margin = (my_pts - eff_req) / 1000.0
        # 良形テンパイや親番の素の基礎優位も微調整
        if row["state_id"] == "tenpai_good":
            margin += 1.2
        elif row["state_id"] == "ishanten_bad":
            margin -= 1.2
        if rel_key == "dealer_vs_child":
            margin += 0.8
        elif rel_key == "child_vs_dealer":
            margin -= 0.8
        scen = {
            "rel_key": rel_key,
            "rel_label": mat["label"],
            "hand_state": row["hand_state"],
            "state_id": row["state_id"],
            "col_key": col_key,
            "turn_label": turn_label,
            "danger_short": danger_short,
            "my_pts": my_pts,
            "verdict": cell["verdict"],
            "tile": _make_tile(tile_code),
            "ref_id": f"{rel_key}:{row['state_id']}:{col_key}",
        }
        return scen, margin

    scen_a, mar_a = build_scenario()
    scen_b, mar_b = build_scenario()
    for _ in range(40):
        scen_a, mar_a = build_scenario()
        scen_b, mar_b = build_scenario()
        if abs(mar_a - mar_b) >= 3.2 and (mar_a >= 0.0) != (mar_b >= 0.0):
            break

    a_better = mar_a >= mar_b
    options = [
        {
            "choice_id": "opt_0",
            "name": f"局面A：{scen_a['rel_label']} ／ {scen_a['turn_label']}",
            "context": f"{scen_a['hand_state']}（{scen_a['my_pts']:,}点）・切り牌「{scen_a['tile']['name']}（{scen_a['danger_short']}）」",
            "tile": scen_a["tile"],
            "order": 1 if a_better else 2,
            "rank": f"基準: {scen_a['verdict']}",
        },
        {
            "choice_id": "opt_1",
            "name": f"局面B：{scen_b['rel_label']} ／ {scen_b['turn_label']}",
            "context": f"{scen_b['hand_state']}（{scen_b['my_pts']:,}点）・切り牌「{scen_b['tile']['name']}（{scen_b['danger_short']}）」",
            "tile": scen_b["tile"],
            "order": 1 if not a_better else 2,
            "rank": f"基準: {scen_b['verdict']}",
        },
    ]
    winner = "局面A" if a_better else "局面B"
    explanation = (
        f"より押し有利なのは **{winner}** です。\n"
        f"・局面A（{scen_a['my_pts']:,}点）：該当基準は「{scen_a['verdict']}」\n"
        f"・局面B（{scen_b['my_pts']:,}点）：該当基準は「{scen_b['verdict']}」\n"
        "テンパイと1シャンテンの差、良形と愚形の差、親子関係（打点1.5倍と失点リスク）、巡目・危険度のバランスを比較しましょう。"
    )
    return {
        "category": "push_fold",
        "category_label": "⚖️ 押し引き2局面比較",
        "ref_tab": "push_fold",
        "ref_matrix": scen_a["rel_key"] if a_better else scen_b["rel_key"],
        "prompt": "以下の2つの先制リーチ対応局面の内、『現代麻雀技術論』の基準でより【押し有利】なのはどちら？",
        "situation_badges": ["先制リーチ対応", "2局面比較", "より押し有利な局面を選択"],
        "options": options,
        "correct_choice_id": "opt_0" if a_better else "opt_1",
        "explanation": explanation,
        "highlight_ref_ids": [scen_a["ref_id"], scen_b["ref_id"]],
    }


def generate_genma_quiz(
    category: str = "mixed",
    choices: int = 2,
    subgroup: str = "all",
    difficulty: str = "normal",
    seed: Optional[int] = None,
) -> Dict[str, Any]:
    """
    『現代麻雀技術論』準拠の比較クイズをランダム生成し、キャッシュへ登録して公開用辞書を返す。
    category: "mixed" | "isolated" | "isolated_detailed" | "betaori" | "push_fold"
    subgroup: "all" | "19" | "28" | "37" | "cross" (isolated_detailed 用)
    difficulty: "normal" | "close" | "adjacent" (isolated_detailed 用)
    """
    rng = random.Random(seed)
    cat = (category or "mixed").strip().lower()
    if cat not in ("isolated", "isolated_detailed", "betaori", "push_fold"):
        cat = rng.choice(["isolated", "isolated_detailed", "betaori", "push_fold"])

    if cat == "isolated":
        raw = _generate_isolated_quiz(rng, num_choices=choices)
    elif cat == "isolated_detailed":
        raw = _generate_isolated_detailed_quiz(
            rng,
            num_choices=choices,
            subgroup=subgroup,
            difficulty=difficulty,
        )
    elif cat == "betaori":
        raw = _generate_betaori_quiz(rng, num_choices=choices)
    else:
        raw = _generate_push_fold_quiz(rng)

    qid = f"gq_{uuid.uuid4().hex[:12]}"
    raw["quiz_id"] = qid
    _QUIZ_CACHE[qid] = raw
    while len(_QUIZ_CACHE) > _QUIZ_CACHE_LIMIT:
        _QUIZ_CACHE.popitem(last=False)

    # 公開用辞書（正解ID・ランク・解説は伏せる）
    public_options = []
    for o in raw["options"]:
        if o.get("label"):
            pub_label = o["label"]
        elif raw["category"] in ("isolated", "betaori") and o.get("tile"):
            pub_label = o["tile"]["name"]
        else:
            pub_label = o["name"]
        pub_opt: Dict[str, Any] = {
            "choice_id": o["choice_id"],
            "tile": o.get("tile"),
            "label": pub_label,
            "context": o["context"],
        }
        if o.get("tiles") is not None:
            pub_opt["tiles"] = o["tiles"]
            pub_opt["target_index"] = o.get("target_index", 0)
            pub_opt["shape_code"] = o.get("shape_code", "")
            pub_opt["extra_condition"] = o.get("extra_condition", "")
        public_options.append(pub_opt)

    return {
        "quiz_id": qid,
        "category": raw["category"],
        "category_label": raw["category_label"],
        "ref_tab": raw["ref_tab"],
        "ref_matrix": raw.get("ref_matrix"),
        "ref_subgroup": raw.get("ref_subgroup"),
        "difficulty": raw.get("difficulty"),
        "prompt": raw["prompt"],
        "situation_badges": raw["situation_badges"],
        "options": public_options,
    }


def evaluate_genma_quiz_answer(quiz_id: str, selected_choice_id: str) -> Optional[Dict[str, Any]]:
    """クイズ解答を採点し、正解・全選択肢のランク詳細・解説・早見表ハイライトIDを返す"""
    raw = _QUIZ_CACHE.get(quiz_id)
    if raw is None:
        return None

    is_correct = str(selected_choice_id) == str(raw["correct_choice_id"])
    correct_opt = next((o for o in raw["options"] if o["choice_id"] == raw["correct_choice_id"]), raw["options"][0])

    options_detail = []
    for o in raw["options"]:
        det: Dict[str, Any] = {
            "choice_id": o["choice_id"],
            "is_correct": o["choice_id"] == raw["correct_choice_id"],
            "is_selected": o["choice_id"] == selected_choice_id,
            "tile": o.get("tile"),
            "name": o["name"],
            "context": o["context"],
            "order": o.get("order"),
            "rank": o.get("rank") or o.get("tier") or "",
            "danger_range": o.get("danger_range"),
            "ref_id": o.get("ref_id"),
        }
        if o.get("tiles") is not None:
            det["tiles"] = o["tiles"]
            det["target_index"] = o.get("target_index", 0)
            det["shape_code"] = o.get("shape_code", "")
            det["canonical_shape"] = o.get("canonical_shape", "")
            det["table_size"] = o.get("table_size")
            if o.get("source_group_label"):
                det["source_group_label"] = o["source_group_label"]
                det["section_order"] = o.get("section_order")
                det["band_label"] = o.get("band_label")
        options_detail.append(det)

    if correct_opt.get("label"):
        correct_label = correct_opt["label"]
    elif raw["category"] in ("isolated", "betaori") and correct_opt.get("tile"):
        correct_label = correct_opt["tile"]["name"]
    else:
        correct_label = correct_opt["name"]

    return {
        "status": "ok",
        "quiz_id": quiz_id,
        "category": raw["category"],
        "ref_tab": raw["ref_tab"],
        "ref_matrix": raw.get("ref_matrix"),
        "ref_subgroup": raw.get("ref_subgroup"),
        "is_correct": is_correct,
        "correct_choice_id": raw["correct_choice_id"],
        "correct_label": correct_label,
        "explanation": raw["explanation"],
        "options_detail": options_detail,
        "highlight_ref_ids": raw.get("highlight_ref_ids") or [],
    }
