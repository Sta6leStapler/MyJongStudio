import random
from typing import Dict, List, Optional, Any
from backend.tiles import (
    parse_hand_string_to_136,
    tiles136_to_hand_string,
    tile136_to_dict,
    tile34_to_dict,
    tiles136_to_counts34,
    get_dora_tile34,
)
from backend.engine import calculate_shanten
from backend.ai_brain import evaluate_hand_with_ai

# 6大悩みポイント別の厳選「何切る」問題コレクション
CURATED_NANIKIRU_PROBLEMS = [
    # ① ターツオーバー（払うターツの選択）
    {
        "title": "① ターツオーバー：6ブロックからどのターツを払うか（ペンチャン vs カンチャン）",
        "category": "① ターツオーバー選択",
        "topic": "taatsu_over",
        "hand_str": "1267m2478p34588s1z",
        "full_hand_str": "1267m2478p345788s",
        "dora_indicator_str": "5m",
        "round_wind": 0,
        "seat_wind": 1,
        "turn": 5,
        "opponents": [],
        "hint": "現在6ブロックのターツオーバー。12m(ペン3m)と24p(カン3p)のどちらから払うのが受け入れ・良形変化で有利か？",
    },
    {
        "title": "① ターツオーバー：対子ほぐしか愚形ターツ払いか",
        "category": "① ターツオーバー選択",
        "topic": "taatsu_over",
        "hand_str": "23479m3466p2377s",
        "full_hand_str": "23479m3466p23577s",
        "dora_indicator_str": "2p",
        "round_wind": 0,
        "seat_wind": 0,
        "turn": 6,
        "opponents": [],
        "hint": "5sを引いて235sの複合形ができた6ブロック局面。端寄りカンチャン79mを払うか、2対子(66p・77s)の片方をほぐすか？",
    },
    # ② 受け入れ枚数と打点のバランス
    {
        "title": "② 受け入れ枚数 vs 打点：三色・ドラ受け vs 最大受け入れ",
        "category": "② 受け入れと打点バランス",
        "topic": "speed_vs_value",
        "hand_str": "23467m234p2355s11z",
        "dora_indicator_str": "3s",
        "round_wind": 0,
        "seat_wind": 1,
        "turn": 7,
        "opponents": [],
        "hint": "ドラは4s（カン4sターツあり）。234の三色同順＋ドラ4s受けと、両面67mの速度をどう天秤にかけるか？",
    },
    {
        "title": "② 受け入れ枚数 vs 打点：タンヤオ・赤ドラ確定か平和・手広さか",
        "category": "② 受け入れと打点バランス",
        "topic": "speed_vs_value",
        "hand_str": "23467m23466p230s1s",
        "dora_indicator_str": "5p",
        "round_wind": 0,
        "seat_wind": 2,
        "turn": 8,
        "opponents": [],
        "hint": "1sを切ればタンヤオ確定かつ赤5s使い切りの1シャンテン、赤5sを切れば三色・平和目があるが打点が大きく下がる。",
    },
    # ③ 孤立牌を切る優先順序
    {
        "title": "③ 孤立牌の優先順序：中張牌(3〜7)・準端牌(2・8)・端牌(1・9)・役牌の比較",
        "category": "③ 孤立牌の切り順",
        "topic": "isolated_order",
        "hand_str": "15m28p345s55p126z",
        "full_hand_str": "15m289p34567s55p16z",
        "dora_indicator_str": "3s",
        "round_wind": 0,
        "seat_wind": 1,
        "turn": 3,
        "opponents": [],
        "hint": "孤立牌として1m・5m・2p・東(場風)・發(三元牌)がある序盤。くっつき性能と重なり価値からどれを最初に切るか？",
    },
    # ④ 孤立牌とターツの比較
    {
        "title": "④ 孤立牌 vs ターツ：優秀な孤立中張牌・赤ドラキープ vs 端牌くっつき",
        "category": "④ 孤立牌とターツ比較",
        "topic": "iso_vs_taatsu",
        "hand_str": "2347m2340p34588s",
        "dora_indicator_str": "1s",
        "round_wind": 0,
        "seat_wind": 0,
        "turn": 6,
        "opponents": [],
        "hint": "3面子1雀頭が完成している「くっつき1シャンテン」。7mと赤5p、どちらを残すのが受け入れ・打点ともに優秀か？",
    },
    {
        "title": "④ 孤立牌 vs ターツ：ペンチャン12mを嫌って中張牌のくっつきを残すか",
        "category": "④ 孤立牌とターツ比較",
        "topic": "iso_vs_taatsu",
        "hand_str": "125m23467p23466s0s",
        "dora_indicator_str": "3p",
        "round_wind": 0,
        "seat_wind": 1,
        "turn": 5,
        "opponents": [],
        "hint": "1シャンテンを維持するなら5m切りだが、ペン3m(12m)が最後に残る。赤5sと5mのくっつき価値・テンパイ速度を比較しよう。",
    },
    # ⑤ ターツ同士の比較
    {
        "title": "⑤ ターツ同士の比較：中膨れ形(3445m) vs 四連形(3456p)",
        "category": "⑤ ターツ同士の比較",
        "topic": "taatsu_compare",
        "hand_str": "3445m3456p234678s",
        "dora_indicator_str": "2p",
        "round_wind": 0,
        "seat_wind": 0,
        "turn": 5,
        "opponents": [],
        "hint": "雀頭がないヘッドレス1シャンテン。3445m（中膨れ）と3456p（四連形）のどちらから切るのが受け入れ最大か？",
    },
    {
        "title": "⑤ ターツ同士の比較：完全イーシャンテンにする対子・ターツの選択",
        "category": "⑤ ターツ同士の比較",
        "topic": "taatsu_compare",
        "hand_str": "23m34577p23678s66z",
        "dora_indicator_str": "1m",
        "round_wind": 0,
        "seat_wind": 1,
        "turn": 6,
        "opponents": [],
        "hint": "対子が2組（77p・發發）と両面2組（23m・23s）がある1シャンテン。何を切るのが最も手広いか？",
    },
    # ⑥ 相手の捨て牌から危険度を考えて打つ（押し引き）
    {
        "title": "⑥ 河からの危険度判断：親リーチに対する1シャンテンの押し引き",
        "category": "⑥ 危険度・押し引き",
        "topic": "defense_push_fold",
        "hand_str": "12356m067p3478s22z",
        "dora_indicator_str": "8p",
        "round_wind": 0,
        "seat_wind": 2,
        "turn": 10,
        "opponents": [
            {
                "name": "東家（親・リーチ）",
                "is_riichi": True,
                "discards": [0, 36, 72, 108, 112, 20, 56, 92],
                "safe_tiles34": [0, 9, 18, 27, 28, 5, 14, 23],
                "melds": [],
            }
        ],
        "hint": "親からリーチ！自分の手はドラ1・赤1の1シャンテンだが、無スジ中張牌と現物の南(2z)がある局面。",
    },
    {
        "title": "⑥ 河からの危険度判断：現物がない時のスジ・端牌・中スジ比較",
        "category": "⑥ 危険度・押し引き",
        "topic": "defense_push_fold",
        "hand_str": "159m23467p23478s5p",
        "dora_indicator_str": "1m",
        "round_wind": 0,
        "seat_wind": 1,
        "turn": 11,
        "opponents": [
            {
                "name": "下家（リーチ）",
                "is_riichi": True,
                "discards": [4, 28, 48, 84, 116],  # 2m(4), 8m(28), 4p(48), 4s(84), 白(116)
                "safe_tiles34": [1, 7, 12, 21, 31],
                "melds": [],
            }
        ],
        "hint": "下家の河には「2m・8m・4p・4s・白」が切られている。1m・5m・9m・5pのうち、最も安全に回れる牌はどれか？（2mと8mが両方切られている5mの中スジに注目！）",
    },
]


def generate_efficiency_hand(category: str = "1shanten", rule_profile: str = "last_avoid") -> Dict[str, Any]:
    deck = list(range(136))

    if category == "chinitsu":
        suit_idx = random.choice([0, 1, 2])
        suit_tiles = [tid for tid in deck if (tid // 4) // 9 == suit_idx]
        best_hand = None
        for _ in range(80):
            hand = sorted(random.sample(suit_tiles, 14))
            sh = calculate_shanten(tiles136_to_counts34(hand))
            if sh in (0, 1):
                best_hand = hand
                break
        if best_hand is None:
            best_hand = sorted(random.sample(suit_tiles, 14))
        dora_ind = random.choice([t for t in deck if t not in best_hand])
        return build_problem_payload(
            tiles136=best_hand,
            dora_indicators136=[dora_ind],
            title="清一色（メンチン）牌効率・待ち確認",
            category="清一色トレーニング",
            turn=8,
            rule_profile=rule_profile,
        )

    target_shanten = 1 if category == "1shanten" else (2 if category == "2shanten" else None)

    best_hand = None
    for _ in range(150):
        num_pool = [t for t in deck if (t // 4) < 27]
        hon_pool = [t for t in deck if (t // 4) >= 27]
        weighted_pool = num_pool + random.sample(hon_pool, k=10)
        hand = sorted(random.sample(weighted_pool, 14))
        sh = calculate_shanten(tiles136_to_counts34(hand))
        if target_shanten is None and sh in (1, 2):
            best_hand = hand
            break
        elif sh == target_shanten:
            c34 = tiles136_to_counts34(hand)
            isolated_honors = sum(1 for i in range(27, 34) if c34[i] == 1)
            if isolated_honors == 0:
                best_hand = hand
                break
            elif best_hand is None:
                best_hand = hand

    if best_hand is None:
        best_hand = sorted(random.sample(deck, 14))

    dora_ind = random.choice([t for t in deck if t not in best_hand])
    cat_label = "1シャンテン牌効率" if category == "1shanten" else ("2シャンテン牌効率" if category == "2shanten" else "実戦配牌・中盤牌効率")
    return build_problem_payload(
        tiles136=best_hand,
        dora_indicators136=[dora_ind],
        title=f"{cat_label}ドリル",
        category=cat_label,
        turn=random.randint(4, 9),
        rule_profile=rule_profile,
    )


TOPIC_TO_NANIKIRU_TAG = {
    "taatsu_over": "taatsu_over",
    "speed_vs_value": "speed_vs_value",
    "isolated_order": "good_shape",
    "iso_vs_taatsu": "good_shape",
    "taatsu_compare": "shape_4",
    "defense_push_fold": "push_fold",
}


def _enrich_curated_with_table_context(payload: Dict[str, Any], item: Dict[str, Any]) -> Dict[str, Any]:
    """厳選名問にも4家点数・局・河などの実戦卓表示用フィールドを補完する"""
    from backend.nanikiru.shape_detector import detect_nanikiru_tags

    winds = ["東", "南", "西", "北"]
    rw = int(payload.get("round_wind", 0))
    sw = int(payload.get("seat_wind", 0))
    kyoku_num = (0 - sw) % 4 + 1
    round_label = f"{'東' if rw == 0 else '南'}{kyoku_num}局"
    scores = [25000, 25000, 25000, 25000]
    opps = payload.get("opponents") or []
    opp_by_seat: Dict[int, Dict[str, Any]] = {}
    for idx, o in enumerate(opps):
        s = int(o.get("seat", 2 if idx == 0 else (1 if idx == 1 else 3)))
        opp_by_seat[s] = o

    players = [
        {
            "seat": 0,
            "name": f"自家（{winds[sw]}家）",
            "short_name": "自家",
            "wind": sw,
            "wind_name": winds[sw],
            "score": scores[0],
            "rank": 1,
            "is_dealer": (sw == 0),
            "is_riichi": False,
            "river": [],
            "melds": [],
        }
    ]
    seat_labels = {1: "下家", 2: "対家", 3: "上家"}
    for s in (1, 2, 3):
        ow = (sw + s) % 4
        o = opp_by_seat.get(s)
        river = []
        if o:
            raw_d = o.get("discards") or [t34 * 4 + 1 for t34 in (o.get("safe_tiles34") or [])]
            for r_idx, tid in enumerate(raw_d):
                is_r = bool(o.get("is_riichi", False) and r_idx == len(raw_d) - 1)
                river.append({
                    "tile136": int(tid),
                    "tile": tile136_to_dict(int(tid)),
                    "turn": r_idx + 1,
                    "is_tsumogiri": False,
                    "is_riichi": is_r,
                })
        players.append({
            "seat": s,
            "name": o.get("name", f"{seat_labels[s]}（{winds[ow]}家）") if o else f"{seat_labels[s]}（{winds[ow]}家）",
            "short_name": seat_labels[s],
            "wind": ow,
            "wind_name": winds[ow],
            "score": scores[s],
            "rank": s + 1,
            "is_dealer": (ow == 0),
            "is_riichi": bool(o.get("is_riichi", False)) if o else False,
            "river": river,
            "melds": (o.get("melds") or []) if o else [],
        })

    hand136 = [t["id"] for t in payload["hand"]]
    tag_info = detect_nanikiru_tags(
        tiles136=hand136,
        ai_analysis=payload["analysis"],
        opponents=opps,
        round_wind=rw,
        kyoku_index=rw * 4 + kyoku_num - 1,
        scores=scores,
    )
    payload.update({
        "problem_id": f"nk_curated_{item.get('topic', 'std')}_{abs(hash(payload['hand_str'])) % 100000}",
        "source": "curated",
        "round_label": round_label,
        "honba": 0,
        "riichi_sticks": 1 if any(o.get("is_riichi") for o in opps) else 0,
        "scores": scores,
        "my_rank": 1,
        "players": players,
        "tags": tag_info["tags"],
        "primary_tag": tag_info["primary_tag"],
        "shape_notes": tag_info["shape_notes"],
        "difficulty": tag_info["difficulty"],
    })
    return payload


def generate_nanikiru_problem(
    source: str = "mixed",
    index: Optional[int] = None,
    topic: Optional[str] = None,
    tag: Optional[str] = None,
    difficulty: Optional[str] = None,
    rule_profile: str = "last_avoid",
    weak_tags: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """
    実戦「何切る」問題を取得する。
    - source='bank' / 'mixed': 事前生成済み実戦シミュレーション問題バンク(MIAI事前評価済み)から高速出題
    - source='live': ランダム配牌からリアルタイム実戦進行シミュレーションで新規生成
    - source='weakness': プレイヤーの苦手カテゴリから集中出題
    - source='curated': 従来の厳選名問コレクションから出題（フル卓表示データ付き）
    """
    from backend.nanikiru.bank import load_nanikiru_bank, pick_bank_or_simulated_problem

    resolved_tag = tag or (TOPIC_TO_NANIKIRU_TAG.get(topic) if topic else None)

    if source == "curated":
        if index is not None and 0 <= index < len(CURATED_NANIKIRU_PROBLEMS):
            item = CURATED_NANIKIRU_PROBLEMS[index]
        elif topic:
            matching = [p for p in CURATED_NANIKIRU_PROBLEMS if p.get("topic") == topic]
            item = random.choice(matching) if matching else random.choice(CURATED_NANIKIRU_PROBLEMS)
        else:
            item = random.choice(CURATED_NANIKIRU_PROBLEMS)
        h_str = item.get("full_hand_str") or item["hand_str"]
        tiles136 = parse_hand_string_to_136(h_str)
        dora_ind136 = parse_hand_string_to_136(item.get("dora_indicator_str", "1m"))[:1]
        payload = build_problem_payload(
            tiles136=tiles136,
            dora_indicators136=dora_ind136,
            title=item["title"],
            category=item["category"],
            round_wind=item.get("round_wind", 0),
            seat_wind=item.get("seat_wind", 0),
            turn=item.get("turn", 6),
            opponents=item.get("opponents", []),
            hint=item.get("hint", ""),
            rule_profile=rule_profile,
        )
        return _enrich_curated_with_table_context(payload, item)

    if source == "live":
        return pick_bank_or_simulated_problem(
            tag=resolved_tag,
            rule_profile=rule_profile,
            prefer_live=True,
            difficulty=difficulty,
        )

    if source == "weakness":
        w_tag = resolved_tag or (random.choice(weak_tags) if weak_tags else "shape_4")
        return pick_bank_or_simulated_problem(
            tag=w_tag,
            rule_profile=rule_profile,
            prefer_live=False,
            difficulty=difficulty,
        )

    # source == "bank" or "mixed": 事前生成実戦バンクを優先（高速＆フル実戦場況＆MIAI評価）
    if load_nanikiru_bank():
        return pick_bank_or_simulated_problem(
            tag=resolved_tag,
            rule_profile=rule_profile,
            prefer_live=False,
            difficulty=difficulty,
        )

    # バンク未生成時のフォールバック: リアルタイム実戦シミュレーション
    return pick_bank_or_simulated_problem(
        tag=resolved_tag,
        rule_profile=rule_profile,
        prefer_live=True,
        difficulty=difficulty,
    )


def build_problem_payload(
    tiles136: List[int],
    dora_indicators136: List[int],
    title: str = "麻雀トレーニング問題",
    category: str = "牌効率",
    round_wind: int = 0,
    seat_wind: int = 0,
    turn: int = 6,
    opponents: Optional[List[Dict]] = None,
    hint: str = "",
    rule_profile: str = "last_avoid",
) -> Dict[str, Any]:
    opponents = opponents or []
    visible34 = [0] * 34
    for d in dora_indicators136:
        visible34[d // 4] += 1
    for opp in opponents:
        for s34 in opp.get("safe_tiles34", []):
            visible34[s34] = min(4, visible34[s34] + 1)

    ai_eval = evaluate_hand_with_ai(
        tiles136=tiles136,
        dora_indicators136=dora_indicators136,
        visible34=visible34,
        opponents=opponents,
        round_wind=round_wind,
        seat_wind=seat_wind,
        turn=turn,
        rule_profile=rule_profile,
    )

    dora_tiles = [tile34_to_dict(get_dora_tile34(d // 4)) for d in dora_indicators136]

    return {
        "title": title,
        "category": category,
        "hand_str": tiles136_to_hand_string(tiles136),
        "hand": [tile136_to_dict(t) for t in tiles136],
        "dora_indicators": [tile136_to_dict(d) for d in dora_indicators136],
        "dora_tiles": dora_tiles,
        "round_wind": round_wind,
        "seat_wind": seat_wind,
        "turn": turn,
        "opponents": opponents,
        "hint": hint,
        "analysis": ai_eval,
    }
