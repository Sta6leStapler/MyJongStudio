import math
from typing import List, Dict, Optional, Tuple, Any
from backend.tiles import (
    tile136_to_34,
    is_aka,
    tile34_to_dict,
    tile136_to_dict,
    tiles136_to_counts34,
    get_dora_tile34,
    tile34_to_ja,
)
from backend.engine import (
    analyze_hand_discards,
    calculate_shanten,
    get_ukeire_for_13_tiles,
)

# ==================== 評価ルールプロファイル（トップ取り Mリーグ vs ラス回避） ====================
RULE_PROFILES: Dict[str, Dict[str, Any]] = {
    "last_avoid": {
        "id": "last_avoid",
        "label": "ラス回避ルール（天鳳・雀魂段位戦）",
        "short_label": "🛡️ ラス回避",
        "uma": [15, 5, -5, -25],
        "return_points": 25000,
        "oka_top_bonus": 0,
        "uma_desc": "4着ペナルティ重視（+15 / +5 / -5 / -25pt相当）",
        "summary": "4着転落のマイナスが大きいため、他家リーチ・副露への守備と放銃回避、かわし手での局消化、満貫級のダマテン活用を重視します。",
    },
    "top_prize": {
        "id": "top_prize",
        "label": "トップ取りルール（Mリーグルール）",
        "short_label": "🏆 トップ取り (Mリーグ)",
        "uma": [30, 10, -10, -30],
        "return_points": 30000,
        "oka_top_bonus": 20,
        "uma_desc": "25,000点持ち30,000点返し（オカ+20 / ウマ+30,+10,-10,-30 → 1位+50pt）",
        "summary": "トップ賞（+50pt）の比重が圧倒的に大きいため、門前高打点・ドラ重視・積極リーチ・勝負手での踏み込み（押し）を高く評価します。",
    },
}


def normalize_rule_profile(rule_profile: Optional[str]) -> str:
    if rule_profile == "top_prize":
        return "top_prize"
    return "last_avoid"


def analyze_tile_safety(
    tile34: int,
    aka: bool,
    dora_tiles34: List[int],
    total_visible34: List[int],
    opponents: Optional[List[Dict]] = None,
) -> Dict:
    """
    他家（特にリーチ者・副露者）の捨て牌と場況に対する牌の危険度(0〜100%)と詳細な安全根拠を算出する
    total_visible34: 場の見え枚数 + 自分の手牌枚数（カベ・ワンチャンス判定用）
    """
    if not opponents:
        base_future = 1.0
        if tile34 < 27:
            n = (tile34 % 9) + 1
            if 4 <= n <= 6:
                base_future = 4.0
            elif n in (2, 3, 7, 8):
                base_future = 2.5
            else:
                base_future = 1.2
        else:
            rem = max(0, 4 - total_visible34[tile34])
            base_future = 0.5 + rem * 0.6
        return {
            "danger_pct": round(base_future, 1),
            "safety_tag": "平場",
            "detail_reason": "他家にリーチや2副露以上の強い脅威がないため、将来の放銃リスクのみ考慮",
            "is_genbutsu": False,
            "threat_level": 0,
        }

    threats = []
    for opp in opponents:
        is_riichi = opp.get("is_riichi", False)
        melds_cnt = len(opp.get("melds", []))
        if is_riichi:
            threats.append((opp, 1.0, "リーチ"))
        elif melds_cnt >= 3:
            threats.append((opp, 0.78, "3副露テンパイ気配"))
        elif melds_cnt == 2:
            threats.append((opp, 0.48, "2副露"))

    if not threats:
        return analyze_tile_safety(tile34, aka, dora_tiles34, total_visible34, None)

    max_danger = 0.0
    primary_tag = "無スジ"
    primary_reason = ""
    all_genbutsu = True

    for opp, weight, threat_type in threats:
        opp_name = opp.get("name", "他家")
        discards34 = set(opp.get("safe_tiles34", []))
        if not discards34:
            for d in opp.get("discards", []):
                if isinstance(d, int):
                    discards34.add(d // 4)

        if tile34 in discards34:
            danger = 0.0
            tag = "現物"
            reason = f"{opp_name}({threat_type})の河にある現物のため100%安全"
        else:
            all_genbutsu = False
            if tile34 >= 27:
                seen = total_visible34[tile34]
                if seen >= 4:
                    danger = 0.0
                    tag = "完全安牌(4枚見え)"
                    reason = "場と手牌で4枚すべて見えているためロンされません"
                elif seen == 3:
                    danger = 1.2
                    tag = "字牌ラス牌(2枚切れ)"
                    reason = "既に2枚切れており、双碰(シャンポン)に当たらず単騎待ちのみ"
                elif seen == 2:
                    danger = 3.2
                    tag = "1枚切れ字牌"
                    reason = "場に1枚切れている字牌のため比較的切りやすい安牌候補"
                else:
                    is_yakuhai = tile34 in (27, 28, 31, 32, 33)
                    danger = 10.5 if is_yakuhai else 7.2
                    tag = "生牌役牌" if is_yakuhai else "生牌オタ風"
                    reason = f"場に1枚も出ていない生牌の{'役牌（双碰・単騎に注意）' if is_yakuhai else 'オタ風'}"
            else:
                suit_base = (tile34 // 9) * 9
                n = (tile34 % 9) + 1

                def wall_seen(num_1to9: int) -> int:
                    return total_visible34[suit_base + num_1to9 - 1]

                has_lower_suji = (n >= 4) and ((suit_base + n - 4) in discards34)
                has_upper_suji = (n <= 6) and ((suit_base + n + 2) in discards34)

                lower_wall = (n <= 3) and (
                    (n == 1 and (wall_seen(2) >= 4 or wall_seen(3) >= 4))
                    or (n == 2 and (wall_seen(3) >= 4 or wall_seen(4) >= 4))
                )
                upper_wall = (n >= 7) and (
                    (n == 9 and (wall_seen(8) >= 4 or wall_seen(7) >= 4))
                    or (n == 8 and (wall_seen(7) >= 4 or wall_seen(6) >= 4))
                )
                lower_one_chance = (n <= 3) and (
                    (n == 1 and (wall_seen(2) == 3 or wall_seen(3) == 3))
                    or (n == 2 and (wall_seen(3) == 3 or wall_seen(4) == 3))
                )
                upper_one_chance = (n >= 7) and (
                    (n == 9 and (wall_seen(8) == 3 or wall_seen(7) == 3))
                    or (n == 8 and (wall_seen(7) == 3 or wall_seen(6) == 3))
                )

                if n in (4, 5, 6):
                    if has_lower_suji and has_upper_suji:
                        danger = 3.2
                        tag = "中スジ"
                        reason = f"{n-3}と{n+3}が両方切られており、両面待ちに当たらない中スジ"
                    elif has_lower_suji or has_upper_suji:
                        danger = 11.5
                        tag = "片スジ456"
                        reason = f"片方のスジしか通っておらず、もう片方の両面に当たるリスクあり"
                    else:
                        danger = 21.0 if n == 5 else 18.5
                        tag = "無スジ456"
                        reason = f"2種類の両面待ち＋カンチャン・双碰すべてに当たる最も危険な無スジ中張牌"
                elif n in (1, 9):
                    is_suji = (n == 1 and has_upper_suji) or (n == 9 and has_lower_suji)
                    if is_suji:
                        danger = 2.5
                        tag = "端スジ19"
                        reason = f"{4 if n == 1 else 6}が切られており両面に当たらない端スジ"
                    elif lower_wall or upper_wall:
                        danger = 2.8
                        tag = "ノーチャンス19"
                        reason = "内側の牌が4枚見えており（カベ）、両面待ちが否定されているノーチャンス"
                    elif lower_one_chance or upper_one_chance:
                        danger = 4.8
                        tag = "ワンチャンス19"
                        reason = "内側の牌が3枚見えているワンチャンスの端牌"
                    else:
                        danger = 8.5
                        tag = "無スジ19"
                        reason = "スジは通っていないがペンチャン・単騎に当たらず中張牌よりは比較的安全"
                elif n in (2, 8):
                    is_suji = (n == 2 and has_upper_suji) or (n == 8 and has_lower_suji)
                    if is_suji:
                        danger = 5.2
                        tag = "スジ28"
                        reason = f"{5 if n == 2 else 5}が切られており両面には当たらないスジ牌（カンチャン・双碰のみ注意）"
                    elif lower_wall or upper_wall:
                        danger = 4.5
                        tag = "ノーチャンス28"
                        reason = "内側のカベ（4枚見え）により両面待ちが否定されています"
                    elif lower_one_chance or upper_one_chance:
                        danger = 7.2
                        tag = "ワンチャンス28"
                        reason = "内側の牌が3枚見えているワンチャンス"
                    else:
                        danger = 13.5
                        tag = "無スジ28"
                        reason = "無スジの2・8牌。両面・ペンチャン・カンチャンに当たる危険あり"
                else:  # 3, 7
                    is_suji = (n == 3 and has_upper_suji) or (n == 7 and has_lower_suji)
                    if is_suji:
                        danger = 6.8
                        tag = "スジ37"
                        reason = f"{6 if n == 3 else 4}が切られているスジだが、ペンチャン・カンチャンには当たる可能性あり"
                    else:
                        danger = 15.5
                        tag = "無スジ37"
                        reason = "両面・ペンチャン・カンチャンすべてに絡む危険度の高い無スジ3・7牌"

            dora_cnt = dora_tiles34.count(tile34) + (1 if aka else 0)
            if dora_cnt > 0 and danger > 1.0:
                danger *= (1.0 + 0.22 * dora_cnt)
                tag += "・ドラ危険"
                reason += "（さらにドラ絡みのため放銃時の失点が甚大）"

        weighted_danger = danger * weight
        if weighted_danger >= max_danger:
            max_danger = weighted_danger
            primary_tag = tag
            primary_reason = reason

    if all_genbutsu:
        primary_tag = "現物"
        primary_reason = "脅威のある他家の現物（100%安全牌）です"

    return {
        "danger_pct": round(min(95.0, max_danger), 1),
        "safety_tag": primary_tag,
        "detail_reason": primary_reason,
        "is_genbutsu": all_genbutsu,
        "threat_level": len(threats),
    }


def _count_hand_blocks_and_features(
    counts34: List[int],
    melds_count: int = 0,
    round_wind: int = 0,
    seat_wind: int = 0,
) -> Dict[str, Any]:
    """
    手牌のブロック数（面子＋対子＋ターツ）、孤立牌リスト、ターツリストを構造化抽出する
    （6大悩みポイントの戦術アドバイス生成に使用）
    """
    work = list(counts34)
    mentsu_list = []
    pair_list = []
    taatsu_list = []
    isolated_list = []

    # 1. 字牌の刻子・対子・孤立牌
    for z in range(27, 34):
        if work[z] >= 3:
            mentsu_list.append({"type": "刻子", "tiles": tile34_to_ja(z), "tile34": z})
            work[z] -= 3
        if work[z] == 2:
            is_yaku = z in (27 + round_wind, 27 + seat_wind, 31, 32, 33)
            pair_list.append({
                "type": "役牌対子" if is_yaku else "字牌対子",
                "label": tile34_to_ja(z) + "対子",
                "tiles34": [z],
                "strength": 85 if is_yaku else 45,
            })
            work[z] = 0
        elif work[z] == 1:
            is_yaku = z in (27 + round_wind, 27 + seat_wind, 31, 32, 33)
            isolated_list.append({
                "tile34": z,
                "name": tile34_to_ja(z),
                "category": "生牌/役牌字牌" if is_yaku else "オタ風字牌",
                "keep_priority": 35 if is_yaku else 10,
            })
            work[z] = 0

    # 2. 数牌の面子・対子・ターツ・孤立牌を抽出
    for s in range(3):
        base = s * 9
        suit_ja = "萬" if s == 0 else ("筒" if s == 1 else "索")
        # 刻子
        for i in range(9):
            if work[base + i] >= 3:
                mentsu_list.append({"type": "刻子", "tiles": f"{i+1}{suit_ja}暗刻", "tile34": base + i})
                work[base + i] -= 3
        # 順子
        for i in range(7):
            while work[base + i] >= 1 and work[base + i + 1] >= 1 and work[base + i + 2] >= 1:
                mentsu_list.append({"type": "順子", "tiles": f"{i+1}{i+2}{i+3}{suit_ja}", "tile34": base + i})
                work[base + i] -= 1
                work[base + i + 1] -= 1
                work[base + i + 2] -= 1
        # 対子
        for i in range(9):
            if work[base + i] >= 2:
                pair_list.append({
                    "type": "数牌対子",
                    "label": f"{i+1}{i+1}{suit_ja}",
                    "tiles34": [base + i],
                    "strength": 62 if 2 <= i + 1 <= 8 else 50,
                })
                work[base + i] -= 2
        # 両面・辺張ターツ
        for i in range(8):
            while work[base + i] >= 1 and work[base + i + 1] >= 1:
                n1, n2 = i + 1, i + 2
                is_penchan = (n1 == 1 and n2 == 2) or (n1 == 8 and n2 == 9)
                t_type = "ペンチャン(辺張)" if is_penchan else "リャンメン(両面)"
                strength = 30 if is_penchan else 90
                taatsu_list.append({
                    "type": t_type,
                    "label": f"{n1}{n2}{suit_ja}",
                    "tiles34": [base + i, base + i + 1],
                    "strength": strength,
                })
                work[base + i] -= 1
                work[base + i + 1] -= 1
        # 嵌張ターツ
        for i in range(7):
            while work[base + i] >= 1 and work[base + i + 2] >= 1:
                n1, n3 = i + 1, i + 3
                is_middle = 2 <= n1 and n3 <= 8
                taatsu_list.append({
                    "type": "中張カンチャン(嵌張)" if is_middle else "端寄りカンチャン(嵌張)",
                    "label": f"{n1}{n3}{suit_ja}(カン{n1+1})",
                    "tiles34": [base + i, base + i + 2],
                    "strength": 55 if is_middle else 42,
                })
                work[base + i] -= 1
                work[base + i + 2] -= 1
        # 残った孤立数牌
        for i in range(9):
            while work[base + i] >= 1:
                n = i + 1
                if 3 <= n <= 7:
                    cat = "中張牌(3〜7)"
                    prio = 75 if n in (4, 5, 6) else 68
                elif n in (2, 8):
                    cat = "準端牌(2・8)"
                    prio = 45
                else:
                    cat = "端牌(1・9)"
                    prio = 22
                isolated_list.append({
                    "tile34": base + i,
                    "name": tile34_to_ja(base + i),
                    "category": cat,
                    "keep_priority": prio,
                })
                work[base + i] -= 1

    total_blocks = melds_count + len(mentsu_list) + len(pair_list) + len(taatsu_list)
    return {
        "total_blocks": total_blocks,
        "mentsu_list": mentsu_list,
        "pair_list": pair_list,
        "taatsu_list": taatsu_list,
        "isolated_list": isolated_list,
    }


def generate_six_focus_advices(
    counts34: List[int],
    candidates: List[Dict],
    dora_tiles34: List[int],
    total_visible34: List[int],
    opponents: Optional[List[Dict]],
    melds_count: int = 0,
    round_wind: int = 0,
    seat_wind: int = 0,
    rule_profile: str = "last_avoid",
) -> List[Dict[str, str]]:
    """
    ユーザーが特に悩む6つの戦術テーマに沿って、現在の手牌に対する具体的な重点アドバイスを生成する：
    1. ターツオーバー（5ブロック vs 6ブロック・払うターツの選択）
    2. 受け入れ枚数と打点のバランス
    3. 孤立牌を切る優先順序
    4. 孤立牌とターツの比較
    5. ターツ同士の比較
    6. 相手の捨て牌からの危険度・押し引き
    """
    if not candidates:
        return []

    features = _count_hand_blocks_and_features(counts34, melds_count, round_wind, seat_wind)
    total_blocks = features["total_blocks"]
    taatsu_list = features["taatsu_list"]
    pair_list = features["pair_list"]
    isolated_list = features["isolated_list"]
    advices: List[Dict[str, str]] = []

    best_c = candidates[0]
    min_sh = min(c["shanten_after"] for c in candidates)
    same_sh_cands = [c for c in candidates if c["shanten_after"] == min_sh]
    max_uk_cand = max(same_sh_cands, key=lambda x: x["ukeire_count"]) if same_sh_cands else best_c
    max_pt_cand = max(same_sh_cands, key=lambda x: x["est_points"]) if same_sh_cands else best_c

    # ① ターツオーバー（払うターツの選択）の診断
    if total_blocks >= 6 and len(taatsu_list) + len(pair_list) >= 2:
        sorted_taatsu = sorted(taatsu_list, key=lambda x: x["strength"])
        weakest = sorted_taatsu[0] if sorted_taatsu else None
        strongest = sorted_taatsu[-1] if sorted_taatsu else None
        if weakest:
            advices.append({
                "id": "taatsu_over",
                "icon": "🧩",
                "title": f"① ターツオーバー診断（現在 {total_blocks}ブロック → 5ブロックへ整理）",
                "body": (
                    f"麻雀の和了には「4面子1雀頭＝5ブロック」が必要ですが、現在 **{total_blocks}ブロック（ターツオーバー）** あります。"
                    f" 余剰ターツを払う際は **「両面 ＞ ドラ絡み愚形 ＞ 中張カンチャン ＞ 端カンチャン ＞ ペンチャン(12/89)」** の順で残します。"
                    f" この手では最も弱い **{weakest['label']}（{weakest['type']}）** から払っていくのがセオリーです"
                    + (f"（強い **{strongest['label']}** は確定ブロックとして温存）。" if strongest and strongest != weakest else "。")
                ),
            })

    # ② 受け入れ枚数と打点のバランス
    if max_uk_cand["tile"]["tile34"] != max_pt_cand["tile"]["tile34"] and max_pt_cand["est_points"] - max_uk_cand["est_points"] >= 1200:
        uk_diff = max_uk_cand["ukeire_count"] - max_pt_cand["ukeire_count"]
        pt_diff = max_pt_cand["est_points"] - max_uk_cand["est_points"]
        prefer_value = (best_c["tile"]["tile34"] == max_pt_cand["tile"]["tile34"])
        advices.append({
            "id": "speed_vs_value",
            "icon": "⚖️",
            "title": "② 受け入れ枚数（速度）と打点のバランス判断",
            "body": (
                f"枚数最大の **打{max_uk_cand['tile']['name']}**（{max_uk_cand['ukeire_count']}枚・推定{max_uk_cand['est_points']}点）と、"
                f"打点重視の **打{max_pt_cand['tile']['name']}**（{max_pt_cand['ukeire_count']}枚・推定{max_pt_cand['est_points']}点）の分岐です。"
                f" 枚数差は **{uk_diff}枚**、打点差は **+{pt_diff}点** あるため、"
                + (
                    f"ここは少し受け入れを減らしてでも打点（ドラ・手役）を追う **打{max_pt_cand['tile']['name']}** が局収支で勝ります。"
                    if prefer_value
                    else f"打点差以上に受け入れロス（{uk_diff}枚差）が大きいため、素直に枚数最大の **打{max_uk_cand['tile']['name']}** でアガリ率を優先するのが有利です。"
                )
            ),
        })

    # ③ 孤立牌を切る優先順序
    if len(isolated_list) >= 2:
        # ドラ補正を加味してソート
        for iso in isolated_list:
            if iso["tile34"] in dora_tiles34:
                iso["keep_priority"] += 35
                iso["category"] += "・ドラ"
            elif iso["tile34"] >= 27 and total_visible34[iso["tile34"]] >= 2:
                iso["keep_priority"] -= 15
                iso["category"] = "切れ字牌"
        sorted_iso = sorted(isolated_list, key=lambda x: x["keep_priority"])
        cut_order_str = " ➔ ".join(f"**{x['name']}**({x['category']})" for x in sorted_iso[:4])
        advices.append({
            "id": "isolated_order",
            "icon": "🎯",
            "title": "③ 孤立牌を切る優先順序（くっつき価値の比較）",
            "body": (
                f"手牌内の孤立牌は **「切れ字牌 ＞ オタ風 ＞ 端牌(1・9) ＞ 生牌役牌 ＞ 準端牌(2・8) ＞ 中張牌(3〜7) ＞ ドラ」** の順で切ります。"
                f" 現在の孤立牌の切り順は {cut_order_str} です。中張牌（3〜7）は両面変化が2種類あるため最後まで残します。"
            ),
        })

    # ④ 孤立牌とターツの比較
    if isolated_list and taatsu_list:
        weak_taatsu = [t for t in taatsu_list if t["strength"] <= 45]
        strong_iso = [i for i in isolated_list if i["keep_priority"] >= 68]
        if total_blocks <= 4 and strong_iso:
            advices.append({
                "id": "iso_vs_taatsu",
                "icon": "🔄",
                "title": "④ 孤立牌とターツの比較（ブロック不足時の構想）",
                "body": (
                    f"現在 **{total_blocks}ブロック** で5ブロックにまだ足りないため、既存のターツは壊さず、"
                    f"くっつき性能が高い孤立中張牌（**{strong_iso[0]['name']}** など）を残して新しい良形ターツを作る進行が最優先です。"
                ),
            })
        elif total_blocks >= 5 and weak_taatsu and strong_iso:
            advices.append({
                "id": "iso_vs_taatsu",
                "icon": "🔄",
                "title": "④ 孤立牌と弱いターツの比較（良形変化 vs 愚形固定）",
                "body": (
                    f"弱い **{weak_taatsu[0]['label']}** と優秀な孤立牌 **{strong_iso[0]['name']}** の比較です。"
                    f" すでに5ブロック揃っている場合でも、1シャンテンで受け入れ枚数が減りすぎない限りはターツ形を維持しつつ、"
                    f"孤立牌 **{strong_iso[0]['name']}** が両面に変化したら **{weak_taatsu[0]['label']}** と振り替える手順を意識しましょう。"
                ),
            })

    # ⑤ ターツ同士の比較（複数ターツ・対子の強弱）
    if len(taatsu_list) >= 2:
        t_sorted = sorted(taatsu_list, key=lambda x: -x["strength"])
        t_desc = " ＞ ".join(f"**{t['label']}**({t['type']})" for t in t_sorted[:3])
        advices.append({
            "id": "taatsu_compare",
            "icon": "📊",
            "title": "⑤ ターツ同士の優劣比較",
            "body": (
                f"現在の未完成ターツの強さ順は {t_desc} です。"
                f" 両面ターツ（8枚受け）はペンチャン・カンチャン（4枚受け）の2倍の受け入れがあり、"
                f"同じカンチャンでも中張牌（35・46・57）は四連形や両面への手変わりがあるため端寄り（13・79）より優秀です。"
            ),
        })

    # ⑥ 相手の捨て牌からの危険度・押し引きアドバイス
    has_threat = any(opp.get("is_riichi", False) or len(opp.get("melds", [])) >= 2 for opp in (opponents or []))
    if has_threat:
        safest_c = min(candidates, key=lambda x: x["safety"]["danger_pct"])
        rp = normalize_rule_profile(rule_profile)
        rule_tag = "【トップ取り(Mリーグ)】" if rp == "top_prize" else "【ラス回避】"
        push_note = (
            f"{rule_tag} トップ賞の比重が大きいため、勝負手・好打点なら踏み込んで押し切る価値が高い局面です。"
            if rp == "top_prize"
            else f"{rule_tag} 放銃によるラス転落リスクを抑えつつ、見合う勝負手のみ押す慎重なバランスが重要です。"
        )
        advices.append({
            "id": "defense_push_fold",
            "icon": "🛡️",
            "title": "⑥ 他家の捨て牌（河）からの危険度・押し引き診断",
            "body": (
                f"他家にリーチ／副露の脅威があります。最も安全なのは **{safest_c['tile']['name']}**（**{safest_c['safety']['safety_tag']}**・危険度 {safest_c['safety']['danger_pct']}%：{safest_c['safety']['detail_reason']}）です。"
                f" AI最推奨の **打{best_c['tile']['name']}** は危険度 **{best_c['safety']['danger_pct']}%（{best_c['safety']['safety_tag']}）** で、"
                + (
                    "手牌の価値（テンパイ・好打点1シャンテン）が十分あるため押し有利と判断しています。"
                    if not best_c["is_shanten_back"] and best_c["safety"]["danger_pct"] > safest_c["safety"]["danger_pct"]
                    else "リスクを抑えつつ安全に回る／オリる選択を推奨しています。"
                )
                + f" {push_note}"
            ),
        })

    return advices


def estimate_hand_potential(
    counts34: List[int],
    tiles136: List[int],
    discard_tid: int,
    dora_tiles34: List[int],
    round_wind: int = 0,
    seat_wind: int = 0,
    melds_count: int = 0,
    open_melds: Optional[List[Dict]] = None,
) -> Tuple[float, int, List[str]]:
    """
    指定牌を切った後の手牌（副露含む）の期待打点と戦術タグを算出する
    """
    tags = []
    full_counts34 = list(counts34)
    dora_count = 0

    for tid in tiles136:
        if tid == discard_tid:
            continue
        t34 = tid // 4
        if is_aka(tid):
            dora_count += 1
        dora_count += dora_tiles34.count(t34)

    for m in (open_melds or []):
        for t in m.get("tiles", [])[:3]:
            mt34 = t["tile34"]
            full_counts34[mt34] += 1
            if t.get("aka"):
                dora_count += 1
            dora_count += dora_tiles34.count(mt34)

    tanyao_tiles = 0
    for s in range(3):
        for n in range(1, 8):
            tanyao_tiles += full_counts34[s * 9 + n]

    yakuhai_indices = {27 + round_wind, 27 + seat_wind, 31, 32, 33}
    yakuhai_han = 0.0
    for y_idx in yakuhai_indices:
        if full_counts34[y_idx] >= 3:
            yakuhai_han += 1.0
            if y_idx == 27 + round_wind and y_idx == 27 + seat_wind:
                yakuhai_han += 1.0
            tags.append(f"{tile34_to_ja(y_idx)}確定")
        elif counts34[y_idx] == 2:
            yakuhai_han += 0.65
            tags.append(f"{tile34_to_ja(y_idx)}対子")

    suit_counts = [
        sum(full_counts34[0:9]),
        sum(full_counts34[9:18]),
        sum(full_counts34[18:27]),
    ]
    z_count = sum(full_counts34[27:34])
    max_suit = max(suit_counts)
    honitsu_bonus = 0.0
    if max_suit + z_count >= 11 and max_suit >= 8:
        honitsu_bonus = 1.6 if max_suit + z_count >= 12 else 0.7
        tags.append("染手狙い")

    ryanmen_score = 0.0
    for s in range(3):
        base = s * 9
        for i in range(1, 7):
            if counts34[base + i] >= 1 and counts34[base + i + 1] >= 1:
                ryanmen_score += 0.18
        for i in range(1, 8):
            if counts34[base + i] >= 1:
                ryanmen_score += 0.06

    tanyao_bonus = 0.0
    if tanyao_tiles >= 11:
        tanyao_bonus = 0.85 if tanyao_tiles >= 12 else 0.45
        tags.append("タンヤオ")

    menzen_bonus = 1.35 if melds_count == 0 else 0.0
    est_han = max(1.0, menzen_bonus + dora_count * 1.0 + yakuhai_han + tanyao_bonus + honitsu_bonus + min(0.8, ryanmen_score))

    is_dealer = (seat_wind == 0)
    multiplier = 1.45 if is_dealer else 1.0
    if est_han >= 4.5:
        est_points = 8500 * multiplier
    elif est_han >= 3.5:
        est_points = 6200 * multiplier
    elif est_han >= 2.5:
        est_points = 3900 * multiplier
    elif est_han >= 1.8:
        est_points = 2400 * multiplier
    else:
        est_points = 1500 * multiplier

    return round(est_points), dora_count, tags


def evaluate_hand_with_ai(
    tiles136: List[int],
    dora_indicators136: Optional[List[int]] = None,
    visible34: Optional[List[int]] = None,
    opponents: Optional[List[Dict]] = None,
    round_wind: int = 0,
    seat_wind: int = 0,
    turn: int = 6,
    melds_count: int = 0,
    open_melds: Optional[List[Dict]] = None,
    score_situation: str = "flat",
    ai_style: str = "balanced",
    rule_profile: str = "last_avoid",
) -> Dict:
    """
    ローカル麻雀AI（Aegis-MJ）による打牌候補の総合評価・推奨度(0〜100%)・6大戦術ポイント解説を生成する
    score_situation: 'flat'(平場) | 'leading'(トップ目) | 'trailing'(ラス目) | 'dealer_attack'(親番連荘押し)
    ai_style: 'balanced' | 'speed_furo' | 'value_menzen'
    rule_profile: 'last_avoid'(ラス回避・天鳳/雀魂段位戦) | 'top_prize'(トップ取り・Mリーグルール)
    """
    rule_profile = normalize_rule_profile(rule_profile)
    is_top_prize = (rule_profile == "top_prize")
    dora_indicators136 = dora_indicators136 or []
    dora_tiles34 = [get_dora_tile34(ind // 4) for ind in dora_indicators136]

    counts34 = tiles136_to_counts34(tiles136)
    if visible34 is None:
        visible34 = [0] * 34
        for ind in dora_indicators136:
            visible34[ind // 4] += 1

    total_visible34 = [min(4, visible34[i] + counts34[i]) for i in range(34)]

    base_analysis = analyze_hand_discards(
        tiles136=tiles136,
        visible34=visible34,
        melds_count=melds_count,
        compute_two_step=True,
    )
    current_shanten = base_analysis["current_shanten"]
    candidates = base_analysis["candidates"]

    best_shanten_cands = [c for c in candidates if c["shanten_after"] == current_shanten]
    max_ukeire = max((c["ukeire_count"] for c in best_shanten_cands), default=1)

    has_riichi_threat = any(opp.get("is_riichi", False) for opp in (opponents or []))
    threat_count = sum(1 for opp in (opponents or []) if opp.get("is_riichi", False) or len(opp.get("melds", [])) >= 2)

    # 副露済み手牌の「役なし防止（確定役・喰いタン・役牌バック・染め手維持）」判定用情報
    yaochu_set = {0, 8, 9, 17, 18, 26, 27, 28, 29, 30, 31, 32, 33}
    yakuhai_set = {27 + round_wind, 27 + seat_wind, 31, 32, 33}
    open_melds_list = open_melds or []
    has_confirmed_open_yakuhai = any(
        (m.get("tiles") and m["tiles"][0]["tile34"] in yakuhai_set and m.get("type") in ("pon", "daiminkan", "ankan", "kakan"))
        for m in open_melds_list
    ) or any(counts34[y] >= 3 for y in yakuhai_set)
    open_meld_has_yaochu = any(
        any(t["tile34"] in yaochu_set for t in m.get("tiles", []))
        for m in open_melds_list
    )
    open_meld_suits = {
        t["tile34"] // 9
        for m in open_melds_list
        for t in m.get("tiles", [])
        if t["tile34"] < 27
    }

    for c in candidates:
        t_dict = c["tile"]
        tid = t_dict["id"]
        t34 = t_dict["tile34"]
        aka = t_dict["aka"]

        counts34[t34] -= 1
        est_points, dora_kept, yaku_tags = estimate_hand_potential(
            counts34=counts34,
            tiles136=tiles136,
            discard_tid=tid,
            dora_tiles34=dora_tiles34,
            round_wind=round_wind,
            seat_wind=seat_wind,
            melds_count=melds_count,
            open_melds=open_melds,
        )

        # 副露時は役なしテンパイ・役崩しを強く回避する
        open_yaku_adjust = 0.0
        if melds_count > 0 and not has_confirmed_open_yakuhai:
            # 1. 喰いタンルート（副露に么九牌がない）
            if not open_meld_has_yaochu:
                rem_yaochu = sum(counts34[idx] for idx in yaochu_set)
                if t34 in yaochu_set:
                    open_yaku_adjust += 220.0 if rem_yaochu <= 2 else 120.0
                elif rem_yaochu == 0:
                    open_yaku_adjust += 140.0
            # 2. 役牌バック（後付け）ルート：生牌または残りある役牌対子を崩す打牌を強く抑制
            if t34 in yakuhai_set and counts34[t34] == 1 and total_visible34[t34] <= 3:
                open_yaku_adjust -= 420.0
            # 3. 染め手（混一色・清一色）ルート：副露が1スートのみなら他スート切りを優遇
            if len(open_meld_suits) == 1:
                target_suit = next(iter(open_meld_suits))
                suit_tiles_rem = sum(counts34[target_suit * 9 : target_suit * 9 + 9]) + sum(counts34[27:34])
                off_suit_rem = sum(counts34) - suit_tiles_rem
                if off_suit_rem <= 3:
                    if t34 < 27 and (t34 // 9) != target_suit:
                        open_yaku_adjust += 240.0
                    elif (t34 >= 27 or (t34 // 9) == target_suit) and off_suit_rem > 0:
                        open_yaku_adjust -= 160.0

        counts34[t34] += 1

        safety = analyze_tile_safety(
            tile34=t34,
            aka=aka,
            dora_tiles34=dora_tiles34,
            total_visible34=total_visible34,
            opponents=opponents,
        )

        shanten_diff = c["shanten_after"] - current_shanten
        uk = c["ukeire_count"]
        good_rate = c["good_shape_rate"]
        avg_waits = c["avg_tenpai_waits"]

        remaining_turns = max(1, 18 - turn)
        if c["shanten_after"] == 0:
            win_prob = min(0.72, (uk / 22.0) * (remaining_turns / 10.0) ** 0.65)
        elif c["shanten_after"] == 1:
            win_prob = min(0.45, (uk / 45.0) * (0.65 + 0.35 * (good_rate / 100.0)) * (remaining_turns / 12.0) ** 0.85)
        elif c["shanten_after"] == 2:
            win_prob = min(0.20, (uk / 80.0) * (remaining_turns / 14.0))
        else:
            win_prob = max(0.01, 0.05 * (0.5 ** (c["shanten_after"] - 2)))

        # シャンテン戻しペナルティ＆シャンテン別受け入れ価値（テンパイの1枚と1シャンテンの1枚は価値が異なる）
        if shanten_diff > 0:
            if current_shanten == 0:
                shanten_penalty = 1650.0 * shanten_diff
            elif current_shanten == 1:
                shanten_penalty = 680.0 * shanten_diff
            else:
                shanten_penalty = 460.0 * shanten_diff
        else:
            shanten_penalty = 0.0

        if c["shanten_after"] == 0:
            uk_ev = uk * 46.0 + 420.0
        elif c["shanten_after"] == 1:
            uk_ev = uk * 15.0 + 120.0
        elif c["shanten_after"] == 2:
            uk_ev = uk * 7.0
        else:
            uk_ev = uk * 3.5

        tile_keep_penalty = 0.0
        if t34 >= 27:
            is_val_honor = t34 in yakuhai_set
            seen_h = total_visible34[t34]
            if counts34[t34] == 1:
                if seen_h >= 3:
                    tile_keep_penalty = -35.0
                elif seen_h == 2:
                    tile_keep_penalty = -20.0
                else:
                    tile_keep_penalty = -5.0 if is_val_honor else -18.0
        else:
            n = (t34 % 9) + 1
            if n in (1, 9) and counts34[t34] == 1:
                tile_keep_penalty = -12.0
            elif n in (2, 8) and counts34[t34] == 1:
                tile_keep_penalty = -4.0
            elif 3 <= n <= 7:
                tile_keep_penalty = 12.0

        is_discard_dora = (t34 in dora_tiles34) or aka
        if is_discard_dora and shanten_diff == 0:
            tile_keep_penalty += 210.0 if is_top_prize else 140.0

        deal_in_cost = 6800.0 if has_riichi_threat else 4200.0
        defense_loss = (safety["danger_pct"] / 100.0) * deal_in_cost

        if has_riichi_threat and c["shanten_after"] >= 2:
            defense_loss *= 1.55 if is_top_prize else 2.05
        elif has_riichi_threat and c["shanten_after"] == 1 and est_points < 5200:
            defense_loss *= 1.15 if is_top_prize else 1.48

        # ルールプロファイル補正（トップ取りMリーグ vs ラス回避）
        value_mult = 1.24 if is_top_prize else 0.92
        defense_loss *= 0.76 if is_top_prize else 1.24
        if not is_top_prize and turn >= 9 and c["shanten_after"] >= 1 and safety["danger_pct"] >= 10.0:
            defense_loss += 35.0

        # 点棒・局況＋AI雀風スタイルによる押し引き＆打点バイアス補正
        if score_situation == "leading":
            defense_loss *= 1.18 if is_top_prize else 1.62
            value_mult *= 0.96 if is_top_prize else 0.84
        elif score_situation == "trailing":
            defense_loss *= 0.62 if is_top_prize else 0.76
            value_mult *= 1.34 if is_top_prize else 1.22
        elif score_situation == "dealer_attack":
            defense_loss *= 0.76 if is_top_prize else 0.90
            value_mult *= 1.22 if is_top_prize else 1.10

        if ai_style == "speed_furo":
            uk_ev *= 1.14
            value_mult *= 0.92
        elif ai_style == "value_menzen":
            value_mult *= 1.16
            defense_loss *= 1.08

        attack_ev = (
            win_prob * (est_points * value_mult)
            + uk_ev
            + good_rate * 2.4
            + avg_waits * 14.0
            + open_yaku_adjust
            - shanten_penalty
            - tile_keep_penalty
        )
        total_ev = attack_ev - defense_loss

        tags = []
        if shanten_diff == 0 and uk == max_ukeire and max_ukeire > 0:
            tags.append("最大受け入れ")
        if good_rate >= 60.0 and c["shanten_after"] <= 1:
            tags.append("好形変化◎")
        if is_discard_dora:
            tags.append("ドラ切り")
        elif dora_kept >= 2:
            tags.append(f"ドラ{dora_kept}温存")
        tags.extend(yaku_tags[:2])
        if threat_count > 0:
            tags.append(safety["safety_tag"])
        if shanten_diff > 0:
            tags.append("シャンテン戻し")

        c["est_points"] = est_points
        c["dora_kept"] = dora_kept
        c["safety"] = safety
        c["ev_score"] = round(total_ev, 1)
        c["tags"] = tags

    candidates.sort(key=lambda x: -x["ev_score"])

    if candidates:
        max_ev = candidates[0]["ev_score"]
        temperature = 85.0
        exp_weights = [math.exp(max(-20.0, (c["ev_score"] - max_ev) / temperature)) for c in candidates]
        sum_exp = sum(exp_weights) or 1.0
        for idx, c in enumerate(candidates):
            prob = (exp_weights[idx] / sum_exp) * 100.0
            c["ai_prob"] = round(prob, 1)
            rel_score = max(5.0, min(100.0, 100.0 - (max_ev - c["ev_score"]) * 0.18))
            c["ai_rating"] = round(rel_score, 1)
            c["rank"] = idx + 1

    riichi_advice = None
    is_menzen = (melds_count == 0) or (
        open_melds is not None and not any(m.get("opened", True) for m in open_melds)
    )
    if current_shanten == 0 and is_menzen and candidates:
        best_c = candidates[0]
        waits = best_c["ukeire_count"]
        pts = best_c["est_points"]
        if is_top_prize:
            is_dama_mangan = (pts >= 11000 and waits <= 4) or (pts >= 8000 and score_situation == "leading" and waits <= 5)
            if is_dama_mangan:
                riichi_prob = 34.0 if score_situation == "leading" else 42.0
                riichi_advice = {
                    "recommend_riichi": False,
                    "riichi_prob": round(riichi_prob, 1),
                    "dama_prob": round(100.0 - riichi_prob, 1),
                    "reason": (
                        f"【トップ取り(Mリーグ)】既に推定{pts}点の決定打があり待ちも{waits}枚と限られるため、"
                        "確実にアガリ切ってトップを固めるダマテンが優位です。"
                    ),
                }
            elif waits >= 4 or (waits >= 2 and pts < 8000 and (not has_riichi_threat or score_situation != "leading")):
                riichi_prob = min(97.0, 74.0 + waits * 2.5 + (6.0 if score_situation in ("trailing", "dealer_attack") else 0.0))
                riichi_advice = {
                    "recommend_riichi": True,
                    "riichi_prob": round(riichi_prob, 1),
                    "dama_prob": round(100.0 - riichi_prob, 1),
                    "reason": f"【トップ取り(Mリーグ)】待ち{waits}枚。トップ賞(+50pt)の価値が大きいため、一発・裏ドラで跳満以上を狙う積極リーチが有利です。",
                }
            else:
                riichi_prob = max(25.0, 48.0 - (12.0 if has_riichi_threat else 0.0))
                riichi_advice = {
                    "recommend_riichi": False,
                    "riichi_prob": round(riichi_prob, 1),
                    "dama_prob": round(100.0 - riichi_prob, 1),
                    "reason": f"【トップ取り(Mリーグ)】待ち枚数{waits}枚と極端に薄いため、良形・高打点変化を待つダマテンも有力です。",
                }
        else:
            is_dama_mangan = (
                (pts >= 7700 and waits <= 5)
                or (pts >= 6000 and score_situation == "leading")
                or (pts >= 7700 and has_riichi_threat)
            )
            if is_dama_mangan:
                riichi_prob = 20.0 if score_situation == "leading" else 30.0
                riichi_advice = {
                    "recommend_riichi": False,
                    "riichi_prob": round(riichi_prob, 1),
                    "dama_prob": round(100.0 - riichi_prob, 1),
                    "reason": (
                        f"【ラス回避】既に推定{pts}点の高打点があり{'（トップ目での放銃回避・確実な局消化優先）' if score_situation == 'leading' else '、立直による放銃固定リスクを避けられるため'}、"
                        "他家に警戒されないダマテンが有利です。"
                    ),
                }
            elif waits >= 6 or (waits >= 3 and pts < 7700 and (not has_riichi_threat or score_situation == "trailing")):
                riichi_prob = min(94.0, 64.0 + waits * 2.4 + (6.0 if score_situation == "trailing" else 0.0) - (8.0 if has_riichi_threat else 0.0))
                riichi_advice = {
                    "recommend_riichi": True,
                    "riichi_prob": round(riichi_prob, 1),
                    "dama_prob": round(100.0 - riichi_prob, 1),
                    "reason": f"【ラス回避】待ち枚数{waits}枚（{'良形先制' if waits >= 6 else '打点確保'}）のため、先制リーチで他家を下ろしつつ局収支を伸ばすのが有利です。",
                }
            else:
                riichi_prob = max(14.0, 36.0 - (16.0 if has_riichi_threat else 0.0))
                riichi_advice = {
                    "recommend_riichi": False,
                    "riichi_prob": round(riichi_prob, 1),
                    "dama_prob": round(100.0 - riichi_prob, 1),
                    "reason": f"【ラス回避】待ち{waits}枚の愚形かつ{'他家リーチ警戒・' if has_riichi_threat else ''}放銃リスクを抑えるため、ダマテン・手変わり待ちが有力です。",
                }

        if riichi_advice is not None:
            rp = float(riichi_advice["riichi_prob"])
            dp = float(riichi_advice["dama_prob"])
            # リーチ vs ダマの期待値差（ダマ基準のEV差）を付与
            ev_diff = round((rp - dp) * 2.5, 1)
            riichi_advice["riichi_ev_diff"] = ev_diff
            riichi_advice["dama_ev_diff"] = round(-ev_diff, 1)

    commentary = generate_ai_commentary(candidates, current_shanten, has_riichi_threat, rule_profile=rule_profile)
    focus_advices = generate_six_focus_advices(
        counts34=counts34,
        candidates=candidates,
        dora_tiles34=dora_tiles34,
        total_visible34=total_visible34,
        opponents=opponents,
        melds_count=melds_count,
        round_wind=round_wind,
        seat_wind=seat_wind,
        rule_profile=rule_profile,
    )

    return {
        "rule_profile": rule_profile,
        "rule_meta": RULE_PROFILES[rule_profile],
        "current_shanten": current_shanten,
        "current_detail": base_analysis["current_detail"],
        "candidates": candidates,
        "best_choice": candidates[0] if candidates else None,
        "riichi_advice": riichi_advice,
        "commentary": commentary,
        "focus_advices": focus_advices,
    }


def _best_post_call_metrics(
    counts34_after_remove: List[int],
    new_melds_count: int,
    visible34: Optional[List[int]] = None,
) -> Tuple[int, int]:
    """
    鳴いた直後の手牌(3n+2枚相当)から最善の1枚を切った時の (最小シャンテン数, 最大受け入れ枚数) を返す
    """
    best_sh = 99
    best_uk = 0
    for d in range(34):
        if counts34_after_remove[d] <= 0:
            continue
        counts34_after_remove[d] -= 1
        sh = calculate_shanten(counts34_after_remove, new_melds_count)
        if sh < best_sh:
            best_sh = sh
            uk_info = get_ukeire_for_13_tiles(counts34_after_remove, visible34=visible34, melds_count=new_melds_count)
            best_uk = uk_info["total_count"]
        elif sh == best_sh and sh <= 1:
            uk_info = get_ukeire_for_13_tiles(counts34_after_remove, visible34=visible34, melds_count=new_melds_count)
            if uk_info["total_count"] > best_uk:
                best_uk = uk_info["total_count"]
        counts34_after_remove[d] += 1
    return best_sh, best_uk


def decide_ai_meld_call(
    hand136: List[int],
    melds: List[Dict],
    discard_tid: int,
    from_seat_rel: int,  # 3 = 上家(チー可能)
    dora_indicators136: List[int],
    round_wind: int,
    seat_wind: int,
    turn: int = 6,
    visible34: Optional[List[int]] = None,
    has_riichi_threat: bool = False,
    score_situation: str = "flat",
    ai_style: str = "balanced",
    rule_profile: str = "last_avoid",
) -> Optional[Dict[str, Any]]:
    """
    人間プレイヤーに近い戦術基準でポン・チーを判断する（雀魂・現代麻雀基準）
    対応ルート:
    1. 役牌ポン（1枚目から積極的に仕掛け。連風牌・ドラ絡み・親番はさらに積極的）
    2. 役確定後の加速ポン・チー（すでに役牌・染め手・タンヤオ方向ならシャンテン進行で仕掛ける）
    3. 役牌バック（後付け）ポン・チー（生きた役牌対子を持ち、鳴いて1シャンテン/テンパイへ）
    4. 喰いタン（断么九）ポン・チー（么九牌3枚以下の中張手から速度・ドラ絡みで仕掛ける）
    5. 混一色・清一色（染め手）ポン・チー（同色＋字牌が9枚以上集まった高打点仕掛け）
    6. 対々和（トイトイ）ポン（対子・刻子が多い手からポンしてテンパイ/1シャンテンへ）
    7. 終盤ケイテン（形式聴牌）ポン・チー（12巡目以降でテンパイが取れる場合）
    """
    if len(hand136) < 4:
        return None

    t34 = discard_tid // 4
    counts34 = tiles136_to_counts34(hand136)
    melds_cnt = len(melds)
    current_sh = calculate_shanten(counts34, melds_cnt)

    # 門前テンパイ時は原則鳴かない（終盤の役なし解消や役牌ポンでテンパイ維持等の例外を除く）
    if current_sh <= 0 and melds_cnt == 0:
        return None

    yakuhai_set = {27 + round_wind, 27 + seat_wind, 31, 32, 33}
    dora_tiles34 = [get_dora_tile34(d // 4) for d in dora_indicators136]
    vis34 = visible34 if visible34 is not None else [0] * 34

    # ドラ枚数（手牌＋副露＋鳴く牌）
    dora_cnt = sum(1 for tid in hand136 if is_aka(tid) or (tid // 4) in dora_tiles34)
    for m in melds:
        for t in m.get("tiles", [])[:3]:
            if t.get("aka") or t["tile34"] in dora_tiles34:
                dora_cnt += 1
    call_is_dora = is_aka(discard_tid) or (t34 in dora_tiles34)
    total_dora = dora_cnt + (1 if call_is_dora else 0)

    # すでに役牌が確定しているか
    has_yakuhai_meld = any(
        (m.get("tiles") and m["tiles"][0]["tile34"] in yakuhai_set and m.get("type") in ("pon", "daiminkan", "ankan", "kakan"))
        for m in melds
    ) or any(counts34[y] >= 3 for y in yakuhai_set)

    # 生きた役牌対子（後付け＝バック可能か）
    has_live_yakuhai_pair = any(
        counts34[y] == 2 and vis34[y] <= 1
        for y in yakuhai_set
    )

    # タンヤオ適合チェック（副露に么九牌がなく、手牌の么九牌が処理可能な枚数）
    yaochu_indices = {0, 8, 9, 17, 18, 26, 27, 28, 29, 30, 31, 32, 33}
    meld_has_yaochu = any(
        any(t["tile34"] in yaochu_indices for t in m.get("tiles", []))
        for m in melds
    )
    hand_yaochu_cnt = sum(counts34[idx] for idx in yaochu_indices)
    max_yaochu_allowed = 2 if melds_cnt >= 1 else 1
    can_aim_tanyao = (
        not meld_has_yaochu
        and hand_yaochu_cnt <= max_yaochu_allowed
        and t34 not in yaochu_indices
    )

    # 混一色・清一色（染め手）チェック
    full34 = list(counts34)
    for m in melds:
        for t in m.get("tiles", [])[:3]:
            full34[t["tile34"]] += 1
    suit_totals = [sum(full34[s * 9 : s * 9 + 9]) for s in range(3)]
    z_total = sum(full34[27:34])
    best_suit = max(range(3), key=lambda s: suit_totals[s])
    honitsu_tiles = suit_totals[best_suit] + z_total
    meld_suits = {
        t["tile34"] // 9
        for m in melds
        for t in m.get("tiles", [])
        if t["tile34"] < 27
    }
    can_aim_honitsu = (
        len(meld_suits) <= 1
        and (not meld_suits or best_suit in meld_suits)
        and honitsu_tiles >= (10 if ai_style != "speed_furo" else 9)
        and (t34 >= 27 or (t34 // 9) == best_suit)
    )

    # 対々和チェック（すでに順子副露がないこと）
    has_chi_meld = any(m.get("type") == "chi" for m in melds)
    pairs_and_trips = sum(1 for i in range(34) if counts34[i] >= 2) + melds_cnt
    can_aim_toitoi = (not has_chi_meld) and (pairs_and_trips >= 4)

    # 終盤ケイテン（形式聴牌）
    is_late_keiten = (turn >= 12) and (not has_riichi_threat or score_situation != "leading")

    # リーチ者への守備ブレーキ：リーチに対して遠い安い手からは仕掛けない（ラス回避ではさらに厳格）
    rp = normalize_rule_profile(rule_profile)
    if has_riichi_threat and current_sh >= 2 and total_dora < (2 if rp == "top_prize" else 3) and not is_late_keiten:
        if ai_style != "speed_furo" or current_sh >= 3 or rp == "last_avoid":
            return None

    # トップ取り(Mリーグ)では門前リーチの高打点価値が高いため、0ドラ安い序盤仕掛けをやや抑える
    if rp == "top_prize" and melds_cnt == 0 and total_dora == 0 and turn <= 7 and ai_style != "speed_furo":
        if t34 not in yakuhai_set and not can_aim_honitsu and not can_aim_toitoi:
            return None

    # 1. ポン判定
    same_tiles = [t for t in hand136 if t // 4 == t34]
    if len(same_tiles) >= 2:
        # 赤5がある場合は優先して副露に組み込む（ドラ確定）
        pon_pair = sorted(same_tiles, key=lambda tid: (0 if is_aka(tid) else 1, tid))[:2]
        is_yakuhai_pon = (t34 in yakuhai_set)
        is_double_wind = (t34 == 27 + round_wind and t34 == 27 + seat_wind)
        is_tanyao_pon = can_aim_tanyao and (t34 not in yaochu_indices)

        counts34[t34] -= 2
        after_sh, after_uk = _best_post_call_metrics(counts34, melds_cnt + 1, vis34)
        counts34[t34] += 2

        should_pon = False
        if is_yakuhai_pon:
            # 役牌は人間同様積極的にポン（連風・ドラ絡み・1シャンテン以下は高確率でポン）
            if after_sh <= 1 and after_sh <= current_sh:
                should_pon = True
            elif after_sh == 2 and after_sh < current_sh and (ai_style != "value_menzen" or total_dora >= 1 or is_double_wind):
                should_pon = True
            elif after_sh == 3 and (is_double_wind or (ai_style == "speed_furo" and total_dora >= 2 and after_sh < current_sh)):
                should_pon = True
        elif has_yakuhai_meld:
            # すでに役牌確定済みならシャンテン進行でポン
            if after_sh < current_sh and after_sh <= (2 if ai_style == "speed_furo" else 1):
                should_pon = True
            elif after_sh == 0 and after_uk >= 2:
                should_pon = True
        elif can_aim_honitsu:
            # 染め手ポン（混一色・清一色）
            if after_sh < current_sh and after_sh <= (2 if melds_cnt >= 1 or honitsu_tiles >= 10 else 1):
                should_pon = True
        elif can_aim_toitoi:
            # 対々和ポン
            if after_sh < current_sh and after_sh <= 1:
                should_pon = True
            elif melds_cnt >= 1 and after_sh <= 2 and after_sh < current_sh:
                should_pon = True
        elif is_tanyao_pon:
            # 喰いタンポン
            if after_sh == 0 and after_uk >= 2:
                should_pon = True
            elif after_sh < current_sh and after_sh == 1:
                if total_dora >= 1 or melds_cnt >= 1 or (ai_style == "speed_furo" and (turn >= 5 or score_situation in ("leading", "dealer_attack"))):
                    should_pon = True
            elif after_sh < current_sh and after_sh == 2 and total_dora >= 2:
                should_pon = True
        elif has_live_yakuhai_pair and (t34 not in yakuhai_set):
            # 役牌バック（後付け）ポン
            if after_sh == 0 and after_uk >= 2:
                should_pon = True
            elif after_sh < current_sh and after_sh == 1 and (total_dora >= 2 or (ai_style == "speed_furo" and total_dora >= 1)):
                should_pon = True
        elif is_late_keiten and after_sh == 0 and after_uk >= 2:
            should_pon = True

        if should_pon:
            return {
                "type": "pon",
                "meld_tile_ids": pon_pair,
            }

    # 2. チー判定（上家からの数牌のみ。最善のチー組み合わせを選択）
    if from_seat_rel == 3 and t34 < 27:
        suit_base = (t34 // 9) * 9
        n = t34 % 9
        patterns = []
        if n >= 2:
            patterns.append((suit_base + n - 2, suit_base + n - 1))
        if 1 <= n <= 7:
            patterns.append((suit_base + n - 1, suit_base + n + 1))
        if n <= 6:
            patterns.append((suit_base + n + 1, suit_base + n + 2))

        best_chi_choice = None
        best_chi_key = (-999, -999, -999)  # (-after_sh, after_uk, bonus)

        for a34, b34 in patterns:
            a_matches = sorted([t for t in hand136 if t // 4 == a34], key=lambda tid: (0 if is_aka(tid) else 1, tid))
            b_matches = sorted([t for t in hand136 if t // 4 == b34], key=lambda tid: (0 if is_aka(tid) else 1, tid))
            if not a_matches or not b_matches:
                continue

            chi_has_yaochu = (t34 in yaochu_indices) or (a34 in yaochu_indices) or (b34 in yaochu_indices)
            chi_tanyao_ok = can_aim_tanyao and (not chi_has_yaochu)

            counts34[a34] -= 1
            counts34[b34] -= 1
            after_sh, after_uk = _best_post_call_metrics(counts34, melds_cnt + 1, vis34)
            counts34[a34] += 1
            counts34[b34] += 1

            if after_sh >= current_sh and not (is_late_keiten and after_sh == 0):
                continue

            # 愚形解消（カンチャン・ペンチャンを鳴く）は特に価値が高い
            is_gukei_chi = (abs(a34 - b34) == 2) or (n in (0, 2, 6, 8) and abs(a34 - b34) == 1 and (a34 % 9 in (0, 7) or b34 % 9 in (1, 8)))
            chi_valid = False

            if has_yakuhai_meld:
                # 役牌確定済みのチー（実戦で非常に多い）
                if after_sh == 0 and after_uk >= 2:
                    chi_valid = True
                elif after_sh == 1 and after_uk >= 5 and (melds_cnt >= 1 or is_gukei_chi or ai_style != "value_menzen" or turn >= 7):
                    chi_valid = True
                elif after_sh == 2 and melds_cnt >= 1 and is_gukei_chi and ai_style == "speed_furo":
                    chi_valid = True
            elif can_aim_honitsu and (t34 // 9) == best_suit:
                # 染め手（混一色・清一色）のチー
                if after_sh <= 1 or (after_sh == 2 and melds_cnt >= 1 and honitsu_tiles >= 10):
                    chi_valid = True
            elif chi_tanyao_ok:
                # 喰いタンチー（現代麻雀基準：テンパイ取り・ドラ絡み急所・速攻型）
                if after_sh == 0 and after_uk >= 2 and (total_dora >= 1 or melds_cnt >= 1 or turn >= 7 or ai_style == "speed_furo"):
                    chi_valid = True
                elif after_sh == 1 and after_uk >= 7:
                    if (
                        (total_dora >= 1 and (is_gukei_chi or melds_cnt >= 1 or ai_style != "value_menzen"))
                        or (melds_cnt >= 1 and after_uk >= 8)
                        or (ai_style == "speed_furo" and is_gukei_chi and turn >= 6)
                    ):
                        chi_valid = True
                elif after_sh == 2 and total_dora >= 2 and is_gukei_chi and ai_style != "value_menzen":
                    chi_valid = True
            elif has_live_yakuhai_pair:
                # 役牌バック（後付け）のチー
                if after_sh == 0 and after_uk >= 2 and (ai_style != "value_menzen" or total_dora >= 1):
                    chi_valid = True
                elif after_sh == 1 and after_uk >= 8 and is_gukei_chi and (total_dora >= 1 or (ai_style == "speed_furo" and turn >= 6)):
                    chi_valid = True
            elif is_late_keiten and after_sh == 0 and after_uk >= 2:
                chi_valid = True

            if chi_valid:
                # 赤ドラを鳴き面子に確定させる加点
                aka_bonus = 1 if (is_aka(a_matches[0]) or is_aka(b_matches[0])) else 0
                cand_key = (-after_sh, after_uk, aka_bonus)
                if cand_key > best_chi_key:
                    best_chi_key = cand_key
                    best_chi_choice = {
                        "type": "chi",
                        "meld_tile_ids": [a_matches[0], b_matches[0]],
                    }

        if best_chi_choice:
            return best_chi_choice

    return None


def decide_ai_self_kan(
    hand136: List[int],
    melds: List[Dict],
    is_riichi: bool,
    has_riichi_threat: bool,
    remaining_tiles: int,
    kan_count: int,
    ai_style: str = "balanced",
) -> Optional[Dict[str, Any]]:
    """
    AIプレイヤーが自分手番で暗槓・加槓を行うか判定する
    """
    if remaining_tiles < 8 or kan_count >= 4 or has_riichi_threat:
        return None
    if is_riichi:
        return None  # リーチ中の送りカンによる待ち変化バグを防ぐため安全にスルー

    c34 = tiles136_to_counts34(hand136)
    melds_cnt = len(melds)
    base_sh = calculate_shanten(c34, melds_cnt)

    # 1. 暗槓チェック（シャンテン数が悪化しない、かつ1シャンテン以下なら実行）
    for t34 in range(34):
        if c34[t34] == 4:
            c34[t34] -= 4
            # 暗槓は1面子確定＋嶺上ツモ1枚なので仮のシャンテン確認
            after_sh = calculate_shanten(c34, melds_cnt + 1)
            c34[t34] += 4
            if after_sh <= base_sh and base_sh <= 1:
                return {"kan_type": "ankan", "tile34": t34}

    # 2. 加槓チェック（1シャンテン以下かつ安全局面なら実行）
    if base_sh <= 1 and ai_style != "value_menzen":
        for m in melds:
            if m.get("type") == "pon" and m.get("tiles"):
                m_t34 = m["tiles"][0]["tile34"]
                if c34[m_t34] >= 1:
                    return {"kan_type": "kakan", "tile34": m_t34}

    return None


def generate_ai_commentary(
    candidates: List[Dict],
    current_shanten: int,
    has_riichi_threat: bool,
    rule_profile: str = "last_avoid",
) -> str:
    if not candidates:
        return "打牌候補がありません。"

    rp = normalize_rule_profile(rule_profile)
    rule_prefix = "🏆【トップ取り(Mリーグ)】" if rp == "top_prize" else "🛡️【ラス回避】"
    top = candidates[0]
    top_name = top["tile"]["name"]
    uk = top["ukeire_count"]
    types = top["ukeire_types"]
    shanten_label = "聴牌（テンパイ）" if top["shanten_after"] == 0 else f"{top['shanten_after']}シャンテン"

    parts = [
        f"{rule_prefix} AI最推奨は **打{top_name}**（推奨度 {top['ai_prob']}%）です。"
    ]

    if has_riichi_threat and top["safety"]["danger_pct"] <= 3.5 and top["is_shanten_back"]:
        parts.append(
            f"他家のリーチ・仕掛けに対し、手牌の価値とリスクを比較して安全度の高い **{top_name}（{top['safety']['safety_tag']}・危険度{top['safety']['danger_pct']}%）** でオリ・迂回を選択しています。"
        )
    else:
        parts.append(
            f"打{top_name}とすることで **{shanten_label}**（受け入れ **{types}種{uk}枚**"
            + (f"・良形率 **{top['good_shape_rate']}%**" if top["shanten_after"] == 1 else "")
            + f"・推定打点 **{top['est_points']}点**）を確保できます。"
        )

    if len(candidates) >= 2:
        sec = candidates[1]
        sec_name = sec["tile"]["name"]
        diff_uk = uk - sec["ukeire_count"]
        diff_good = round(top["good_shape_rate"] - sec["good_shape_rate"], 1)
        if diff_uk > 0 and top["shanten_after"] == sec["shanten_after"]:
            parts.append(
                f"次点の **打{sec_name}**（推奨度 {sec['ai_prob']}%・{sec['ukeire_types']}種{sec['ukeire_count']}枚）と比べると、受け入れが **{diff_uk}枚** 多く牌効率で優位に立ちます。"
            )
        elif diff_good > 0 and top["shanten_after"] == sec["shanten_after"]:
            parts.append(
                f"次点の **打{sec_name}**（推奨度 {sec['ai_prob']}%）と受け入れ枚数は近いものの、良形テンパイ率が **+{diff_good}%** 高く最終形の強さで勝ります。"
            )
        else:
            parts.append(
                f"次点候補は **打{sec_name}**（推奨度 {sec['ai_prob']}%・受け入れ{sec['ukeire_count']}枚）です。"
            )

    return " ".join(parts)


# ==================== ミス原因自動分類 & 弱点タグ辞書 ====================

MISTAKE_TAXONOMY: Dict[str, Dict[str, str]] = {
    "efficiency_loss": {
        "label": "牌効率・手組みミス",
        "axis": "efficiency",
        "short_tip": "5ブロック理論と孤立牌のくっつき価値（3〜7＞2・8＞1・9＞字牌）を徹底しましょう。",
        "drill_topic": "taatsu_over",
    },
    "shape_loss": {
        "label": "良形意識・最終形ミス",
        "axis": "efficiency",
        "short_tip": "単なる1手先枚数だけでなく、両面変化・完全イーシャンテン・良形テンパイ率を意識しましょう。",
        "drill_topic": "taatsu_compare",
    },
    "value_loss": {
        "label": "打点・ドラ見落とし",
        "axis": "value",
        "short_tip": "ドラ・赤ドラやタンヤオ・三色・染め手など打点差が大きい分岐では、数枚の受け入れ差より打点を優先しましょう。",
        "drill_topic": "speed_vs_value",
    },
    "over_push": {
        "label": "押しすぎ（無謀押し）",
        "axis": "push_fold",
        "short_tip": "他家リーチ・副露に対して安い手や2シャンテン以上から無スジを切るのは大幅マイナス。見合う打点と速度か冷静に判断しましょう。",
        "drill_topic": "defense_push_fold",
    },
    "over_fold": {
        "label": "オリすぎ（過剰守備）",
        "axis": "push_fold",
        "short_tip": "勝負手・良形テンパイや高打点1シャンテンでの過度な撤退は和了機会の損失です。期待値が見合う局面はしっかり押しましょう。",
        "drill_topic": "defense_push_fold",
    },
    "defense_order": {
        "label": "オリ手順・安牌選択ミス",
        "axis": "defense",
        "short_tip": "守備時は『現物 → 4枚見え/2枚切れ字牌 → 中スジ・カベ(ノーチャンス) → 端スジ19 → スジ28/37』の安全度序列を守りましょう。",
        "drill_topic": "defense_push_fold",
    },
    "riichi_judge": {
        "label": "立直／ダマ判断ミス",
        "axis": "decision",
        "short_tip": "良形待ちや打点不足の先制テンパイは原則即リーチ。一方、満貫級確定の愚形・トップ目確定手はダマ優位も意識しましょう。",
        "drill_topic": "speed_vs_value",
    },
    "meld_judge": {
        "label": "鳴き／門前判断ミス",
        "axis": "decision",
        "short_tip": "役牌・喰いタン＋ドラで明確に速度と打点が両立する仕掛けか、門前でリーチ打点を伸ばすべきかを見極めましょう。",
        "drill_topic": "speed_vs_value",
    },
}

SKILL_AXIS_META: Dict[str, Dict[str, str]] = {
    "efficiency": {
        "name": "牌効率・手組み",
        "short": "牌効率",
        "icon": "📐",
        "desc": "最大受け入れ・ブロック構成・良形変化の精度",
    },
    "value": {
        "name": "打点構想",
        "short": "打点",
        "icon": "💎",
        "desc": "ドラ/赤ドラ活用・手役と速度のバランス判断",
    },
    "push_fold": {
        "name": "押し引き判断",
        "short": "押し引き",
        "icon": "⚔️",
        "desc": "他家リーチ・副露に対する攻守の期待値バランス",
    },
    "defense": {
        "name": "オリ・安牌選択",
        "short": "オリ判断",
        "icon": "🛡️",
        "desc": "現物・スジ・中スジ・カベ・字牌の安全度序列",
    },
    "decision": {
        "name": "立直・状況判断",
        "short": "立直/状況",
        "icon": "⚡",
        "desc": "立直vsダマ・点棒状況・鳴きの大局判断",
    },
}


def infer_hand_skill_axis(
    ai_eval: Dict[str, Any],
    has_threat: bool = False,
    context_axis: Optional[str] = None,
) -> str:
    """
    現在の局面が主にどのスキル軸を問うているかを推定する
    """
    if context_axis in SKILL_AXIS_META:
        return context_axis

    cands = ai_eval.get("candidates") or []
    best = ai_eval.get("best_choice")
    if not cands or not best:
        return "efficiency"

    if has_threat:
        if best.get("is_shanten_back") and best.get("safety", {}).get("danger_pct", 99) <= 4.0:
            return "defense"
        return "push_fold"

    if ai_eval.get("riichi_advice"):
        return "decision"

    min_sh = min(c["shanten_after"] for c in cands)
    same_sh = [c for c in cands if c["shanten_after"] == min_sh]
    if same_sh:
        max_uk = max(same_sh, key=lambda x: x["ukeire_count"])
        max_pt = max(same_sh, key=lambda x: x["est_points"])
        if max_uk["tile"]["tile34"] != max_pt["tile"]["tile34"] and (max_pt["est_points"] - max_uk["est_points"]) >= 1100:
            return "value"

    return "efficiency"


def classify_decision_mistake(
    ai_eval: Dict[str, Any],
    chosen_tile34: int,
    chosen_aka: bool = False,
    has_threat: bool = False,
    user_declared_riichi: Optional[bool] = None,
    context_axis: Optional[str] = None,
) -> Dict[str, Any]:
    """
    ユーザーの打牌（および任意で立直/ダマ選択）をAI評価と照合し、
    連続スコア(0-100)・重大度・原因タグ・スキル軸・改善理由を精密に判定する。
    """
    cands = ai_eval.get("candidates") or []
    best = ai_eval.get("best_choice")
    if not cands or not best:
        return {
            "is_optimal": True,
            "severity": "optimal",
            "score": 100.0,
            "ev_loss": 0.0,
            "mistake_tag": None,
            "mistake_label": "最善一致",
            "skill_axis": context_axis or "efficiency",
            "diagnosis_reason": "評価対象なし",
        }

    chosen = next(
        (c for c in cands if c["tile"]["tile34"] == chosen_tile34 and c["tile"]["aka"] == chosen_aka),
        None,
    )
    if chosen is None:
        chosen = next((c for c in cands if c["tile"]["tile34"] == chosen_tile34), None)
    if chosen is None:
        chosen = cands[-1]

    ev_loss = round(max(0.0, best["ev_score"] - chosen["ev_score"]), 1)
    is_exact_match = (
        chosen["tile"]["tile34"] == best["tile"]["tile34"]
        and chosen["tile"]["aka"] == best["tile"]["aka"]
    )

    # 立直/ダマ判断のチェック（聴牌時）
    riichi_advice = ai_eval.get("riichi_advice")
    riichi_penalty = 0.0
    riichi_mismatch = False
    if user_declared_riichi is not None and riichi_advice and chosen["shanten_after"] == 0:
        rec_riichi = bool(riichi_advice.get("recommend_riichi", True))
        rec_prob = riichi_advice["riichi_prob"] if rec_riichi else riichi_advice["dama_prob"]
        if user_declared_riichi != rec_riichi and rec_prob >= 60.0:
            riichi_mismatch = True
            riichi_penalty = 110.0 if rec_prob >= 72.0 else 65.0

    total_loss = round(ev_loss + riichi_penalty, 1)

    # 実質最善（一致 or EV差8未満かつ立直判断も適正）
    is_optimal = (is_exact_match or ev_loss < 8.0) and not riichi_mismatch

    if is_optimal:
        axis = infer_hand_skill_axis(ai_eval, has_threat=has_threat, context_axis=context_axis)
        return {
            "is_optimal": True,
            "severity": "optimal",
            "score": 100.0,
            "ev_loss": 0.0,
            "mistake_tag": None,
            "mistake_label": "最善一致",
            "skill_axis": axis,
            "diagnosis_reason": f"AI最推奨【打{best['tile']['name']}】と一致する精度の高い選択です。",
        }

    # 差分メトリクス算出
    shanten_worse = chosen["shanten_after"] - best["shanten_after"]
    ukeire_diff = best["ukeire_count"] - chosen["ukeire_count"]
    good_diff = best["good_shape_rate"] - chosen["good_shape_rate"]
    points_diff = best["est_points"] - chosen["est_points"]
    dora_diff = best.get("dora_kept", 0) - chosen.get("dora_kept", 0)
    danger_diff = chosen["safety"]["danger_pct"] - best["safety"]["danger_pct"]

    # 重大度（悪手度）判定
    if total_loss >= 150.0 or (has_threat and danger_diff >= 10.0 and total_loss >= 90.0) or (not has_threat and shanten_worse >= 1 and total_loss >= 100.0):
        severity = "blunder"
    elif total_loss >= 55.0 or riichi_mismatch:
        severity = "mistake"
    else:
        severity = "minor"

    # 連続スコア（0〜100点）：少数問題でも精度高く実力を測るため EVロスに応じて滑らかに算出
    # minor(ロス10-55): 75〜94点, mistake(55-150): 40〜74点, blunder(150+): 0〜39点
    raw_score = 100.0 - (total_loss * 0.42)
    if severity == "blunder":
        raw_score = min(raw_score, 38.0)
    elif severity == "mistake":
        raw_score = min(raw_score, 74.0)
    score = round(max(0.0, min(95.0, raw_score)), 1)

    # 原因タグ自動分類
    mistake_tag = "efficiency_loss"
    reason = ""

    if riichi_mismatch and ev_loss < 40.0:
        mistake_tag = "riichi_judge"
        rec_str = "リーチ" if riichi_advice["recommend_riichi"] else "ダマテン"
        chosen_str = "リーチ" if user_declared_riichi else "ダマテン"
        reason = f"打牌は適正でしたが、{chosen_str}選択に対してAIは{rec_str}を強く推奨（{riichi_advice['reason']}）。"
    elif has_threat:
        best_is_fold = best["is_shanten_back"] or best["safety"]["danger_pct"] <= 3.5
        chosen_is_fold = chosen["is_shanten_back"]

        if context_axis == "defense" or (best_is_fold and chosen_is_fold and danger_diff >= 1.5):
            mistake_tag = "defense_order"
            reason = (
                f"守備・オリ局面で危険度{chosen['safety']['danger_pct']}%({chosen['safety']['safety_tag']})を選択。"
                f"より安全な打{best['tile']['name']}（危険度{best['safety']['danger_pct']}%・{best['safety']['safety_tag']}）が優位です。"
            )
        elif danger_diff >= 4.0 and (best_is_fold or best["safety"]["danger_pct"] <= 5.5):
            mistake_tag = "over_push"
            reason = (
                f"他家の脅威に対して危険度{chosen['safety']['danger_pct']}%({chosen['safety']['safety_tag']})の牌をプッシュ。"
                f"ここは打{best['tile']['name']}（危険度{best['safety']['danger_pct']}%・{best['safety']['safety_tag']}）でリスクを抑えるのが局収支プラスです。"
            )
        elif danger_diff <= -3.0 and not best_is_fold and (shanten_worse >= 1 or ukeire_diff >= 3):
            mistake_tag = "over_fold"
            reason = (
                f"手牌価値（推定{best['est_points']}点・{best['ukeire_count']}枚受け）が見合う押し局面で過度に撤退。"
                f"打{best['tile']['name']}で真っ直ぐ勝負するのが有利です。"
            )
        elif danger_diff >= 2.0:
            mistake_tag = "defense_order"
            reason = (
                f"危険度{chosen['safety']['danger_pct']}%({chosen['safety']['safety_tag']})に対し、"
                f"打{best['tile']['name']}（危険度{best['safety']['danger_pct']}%・{best['safety']['safety_tag']}）の方が安全かつバランスに優れます。"
            )
        else:
            mistake_tag = "efficiency_loss"
            reason = f"危険度は同等ですが、打{best['tile']['name']}の方が受け入れ・手牌価値で上回ります（EVロス {total_loss}）。"
    else:
        # 平場での打牌ミス分類
        if dora_diff >= 1 or (points_diff >= 1100 and ukeire_diff <= 2):
            mistake_tag = "value_loss"
            reason = (
                f"打{chosen['tile']['name']}（推定{chosen['est_points']}点）は打点を大きく落としています。"
                f"打{best['tile']['name']}（推定{best['est_points']}点・ドラ{best.get('dora_kept', 0)}温存）で打点を維持するのが有利です。"
            )
        elif shanten_worse == 0 and ukeire_diff <= 2 and good_diff >= 12.0:
            mistake_tag = "shape_loss"
            reason = (
                f"受け入れ枚数は近いですが、良形テンパイ率が{chosen['good_shape_rate']}%→{best['good_shape_rate']}%へ大きく向上する"
                f"打{best['tile']['name']}が最終形で優れます。"
            )
        else:
            mistake_tag = "efficiency_loss"
            if shanten_worse > 0:
                reason = f"不要なシャンテン戻し（{best['shanten_after']}向聴→{chosen['shanten_after']}向聴）により大きく速度をロスしています。"
            else:
                reason = (
                    f"打{chosen['tile']['name']}（受け入れ{chosen['ukeire_count']}枚）に対し、"
                    f"打{best['tile']['name']}（{best['ukeire_count']}枚・良形率{best['good_shape_rate']}%）が牌効率で優れます。"
                )

    tag_info = MISTAKE_TAXONOMY.get(mistake_tag, MISTAKE_TAXONOMY["efficiency_loss"])
    skill_axis = context_axis if context_axis in SKILL_AXIS_META else tag_info["axis"]

    return {
        "is_optimal": False,
        "severity": severity,
        "score": score,
        "ev_loss": total_loss,
        "mistake_tag": mistake_tag,
        "mistake_label": tag_info["label"],
        "skill_axis": skill_axis,
        "diagnosis_reason": reason,
        "chosen_tile": chosen["tile"],
        "best_tile": best["tile"],
        "chosen_danger": chosen["safety"]["danger_pct"],
        "best_danger": best["safety"]["danger_pct"],
        "chosen_points": chosen["est_points"],
        "best_points": best["est_points"],
        "chosen_ukeire": chosen["ukeire_count"],
        "best_ukeire": best["ukeire_count"],
    }


def evaluate_user_meld_decision(
    hand136: List[int],
    melds: List[Dict],
    discard_tid: int,
    from_seat_rel: int,
    dora_indicators136: List[int],
    round_wind: int,
    seat_wind: int,
    user_action: str,
    rule_profile: str = "last_avoid",
) -> Dict[str, Any]:
    """
    対局中にユーザーがポン/チー/スルーを選択した際の鳴き判断レビューを生成する
    """
    ai_rec = decide_ai_meld_call(
        hand136=hand136,
        melds=melds,
        discard_tid=discard_tid,
        from_seat_rel=from_seat_rel,
        dora_indicators136=dora_indicators136,
        round_wind=round_wind,
        seat_wind=seat_wind,
        rule_profile=rule_profile,
    )
    ai_action = ai_rec["type"] if ai_rec else "skip"
    is_match = (user_action == ai_action) or (user_action == "kan" and ai_action == "pon")
    tile_name = tile136_to_dict(discard_tid)["name"]

    if is_match:
        return {
            "is_match": True,
            "ev_loss": 0.0,
            "severity": "optimal",
            "mistake_tag": None,
            "mistake_label": "最善一致",
            "skill_axis": "decision",
            "user_action": user_action,
            "ai_action": ai_action,
            "reason": f"{tile_name}に対する「{user_action}」判断はAI推奨と一致しています。",
        }

    if ai_action == "skip":
        reason = f"{tile_name}を{user_action}しましたが、AIは門前維持（スルー）を推奨しています。打点低下や守備力低下に注意しましょう。"
    else:
        reason = f"{tile_name}をスルーしましたが、AIは{ai_action}で速度・役確定を優先する仕掛けを推奨しています。"

    return {
        "is_match": False,
        "ev_loss": 70.0,
        "severity": "mistake",
        "mistake_tag": "meld_judge",
        "mistake_label": MISTAKE_TAXONOMY["meld_judge"]["label"],
        "skill_axis": "decision",
        "user_action": user_action,
        "ai_action": ai_action,
        "reason": reason,
    }


def _softmax_probs_from_scores(scores: List[float], temperature: float = 135.0) -> List[float]:
    if not scores:
        return []
    m = max(scores)
    exps = [math.exp(max(-20.0, (s - m) / max(1.0, temperature))) for s in scores]
    tot = sum(exps) or 1.0
    return [round((e / tot) * 100.0, 1) for e in exps]


def evaluate_meld_options_for_coach(
    hand136: List[int],
    melds: List[Dict],
    discard_tid: int,
    pending_call: Dict[str, Any],
    from_seat_rel: int,
    dora_indicators136: List[int],
    round_wind: int,
    seat_wind: int,
    turn: int = 6,
    visible34: Optional[List[int]] = None,
    has_riichi_threat: bool = False,
    score_situation: str = "flat",
    rule_profile: str = "last_avoid",
) -> Dict[str, Any]:
    """
    リアルタイムAIコーチ向け：ポン・チー・大明槓 vs スルー の全選択肢を
    推奨度（%）および評価値（EV差）付きで定量評価する。
    """
    t34 = discard_tid // 4
    counts34 = tiles136_to_counts34(hand136)
    melds_cnt = len(melds)
    base_sh = calculate_shanten(counts34, melds_cnt)
    dora_t34s = {get_dora_tile34(d // 4) for d in dora_indicators136}
    yakuhai_set = {31, 32, 33, 27 + (round_wind % 4), 27 + (seat_wind % 4)}
    tile_name = tile136_to_dict(discard_tid)["name"]

    ai_rec = decide_ai_meld_call(
        hand136=hand136,
        melds=melds,
        discard_tid=discard_tid,
        from_seat_rel=from_seat_rel,
        dora_indicators136=dora_indicators136,
        round_wind=round_wind,
        seat_wind=seat_wind,
        turn=turn,
        visible34=visible34,
        has_riichi_threat=has_riichi_threat,
        score_situation=score_situation,
        ai_style="balanced",
        rule_profile=rule_profile,
    )
    ai_rec_type = ai_rec["type"] if ai_rec else "skip"
    ai_rec_consume = set(ai_rec.get("consume_ids", [])) if ai_rec else set()

    # すでに副露に役牌・タンヤオ系があるか判定
    has_confirmed_yaku = any(
        m.get("tiles") and m["tiles"][0]["tile34"] in yakuhai_set
        for m in melds
    )
    # ドラ枚数
    dora_cnt = sum(1 for tid in hand136 if (tid // 4) in dora_t34s or is_aka(tid))

    # 基準となるスルー（門前維持）の評価値
    skip_score = 0.0
    if melds_cnt == 0 and base_sh <= 1:
        skip_score += 85.0  # 門前リーチの価値
    if has_riichi_threat and base_sh >= 1:
        skip_score += 110.0  # 他家リーチに対する守備力維持
    if rule_profile == "top_prize" and melds_cnt == 0:
        skip_score += 25.0  # トップ取りは門前高打点の価値がやや上昇
    if ai_rec_type == "skip":
        skip_score += 95.0

    options: List[Dict[str, Any]] = []

    def _eval_after_meld(consume_ids: List[int], call_type: str, label: str) -> Dict[str, Any]:
        rem = [tid for tid in hand136 if tid not in set(consume_ids)]
        rem_c34 = tiles136_to_counts34(rem)
        # 1枚切った後の最善シャンテンと受け入れを算出
        best_sh_after = 8
        best_uk_after = 0
        for d_tid in rem:
            d34 = d_tid // 4
            rem_c34[d34] -= 1
            sh_a = calculate_shanten(rem_c34, melds_cnt + 1)
            if sh_a < best_sh_after:
                best_sh_after = sh_a
                uk = get_ukeire_for_13_tiles(rem_c34, visible34, melds_count=melds_cnt + 1)
                best_uk_after = uk["total_count"]
            elif sh_a == best_sh_after and sh_a <= 2:
                uk = get_ukeire_for_13_tiles(rem_c34, visible34, melds_count=melds_cnt + 1)
                if uk["total_count"] > best_uk_after:
                    best_uk_after = uk["total_count"]
            rem_c34[d34] += 1

        sh_gain = base_sh - best_sh_after
        score = -40.0
        score += sh_gain * 140.0
        score += min(best_uk_after, 28) * 2.5

        # 役牌ポン・ドラ絡み・既副露ボーナス
        if call_type == "pon" and t34 in yakuhai_set:
            score += 175.0
            if t34 == 27 + (round_wind % 4) and t34 == 27 + (seat_wind % 4):
                score += 65.0  # ダブ東/ダブ南
        elif has_confirmed_yaku:
            score += 70.0
        elif melds_cnt >= 1:
            score += 55.0

        # ドラ・赤絡み
        if t34 in dora_t34s or is_aka(discard_tid) or any(is_aka(cid) for cid in consume_ids):
            score += 65.0
        if dora_cnt >= 2 and best_sh_after <= 1:
            score += 55.0

        # 大明槓は他家へのドラ増加・手牌減少のデメリットを考慮
        if call_type == "kan":
            score -= 130.0
            if has_riichi_threat:
                score -= 120.0
            if best_sh_after <= 0:
                score += 60.0

        # 終盤ケイテン価値
        if turn >= 12 and best_sh_after == 0:
            score += 120.0

        # 守備リスク（他家リーチ時に遠い仕掛けは大幅減点）
        if has_riichi_threat and best_sh_after >= 1:
            score -= 160.0

        # AI主判定との整合ブースト
        if ai_rec_type == call_type and (not ai_rec_consume or set(consume_ids) == ai_rec_consume):
            score = max(score, skip_score + 85.0)
            score += 45.0
        elif ai_rec_type == "skip" and score > skip_score - 20.0:
            score = skip_score - 45.0

        return {
            "action": call_type,
            "label": label,
            "consume_ids": consume_ids,
            "shanten_after": best_sh_after,
            "ukeire_after": best_uk_after,
            "raw_score": round(score, 1),
        }

    # ポン候補
    if pending_call.get("can_pon") and pending_call.get("pon_tiles"):
        pon_ids = [t["id"] for t in pending_call["pon_tiles"]]
        options.append(_eval_after_meld(pon_ids, "pon", f"ポン（{tile_name}）"))

    # 大明槓候補
    if pending_call.get("can_kan") and pending_call.get("kan_tiles"):
        kan_ids = [t["id"] for t in pending_call["kan_tiles"]]
        options.append(_eval_after_meld(kan_ids, "kan", f"大明槓（{tile_name}）"))

    # チー候補
    if pending_call.get("can_chi") and pending_call.get("chi_options"):
        for opt in pending_call["chi_options"]:
            chi_ids = [t["id"] for t in opt]
            pair_str = "+".join(t["name"] for t in opt)
            options.append(_eval_after_meld(chi_ids, "chi", f"チー（{pair_str}）"))

    # スルー候補
    options.append({
        "action": "skip",
        "label": "スルー（鳴かない）",
        "consume_ids": [],
        "shanten_after": base_sh,
        "ukeire_after": None,
        "raw_score": round(skip_score, 1),
    })

    # スルー基準のEV差とソフトマックス推奨度(%)
    probs = _softmax_probs_from_scores([o["raw_score"] for o in options], temperature=120.0)
    for o, p in zip(options, probs):
        o["ai_prob"] = p
        o["ev_diff"] = round(o["raw_score"] - skip_score, 1)

    options.sort(key=lambda x: (-x["ai_prob"], -x["raw_score"]))
    best = options[0]

    if best["action"] == "skip":
        summary = (
            f"【{tile_name}】は **スルー推奨 ({best['ai_prob']}%)**。"
            f"{'他家リーチ警戒・守備力維持のため' if has_riichi_threat else '門前リーチの打点と守備力を優先するため'}無理に仕掛けない方が有利です。"
        )
    else:
        sh_txt = "聴牌" if best["shanten_after"] <= 0 else f"{best['shanten_after']}向聴"
        summary = (
            f"【{tile_name}】は **{best['label']} 推奨 ({best['ai_prob']}%)**。"
            f"仕掛けることで **{sh_txt}** へ前進し、期待値が +{max(0, int(best['ev_diff']))} 向上します。"
        )

    return {
        "kind": "meld",
        "tile_name": tile_name,
        "recommended_action": best["action"],
        "recommended_label": best["label"],
        "recommended_prob": best["ai_prob"],
        "summary": summary,
        "options": options,
    }


def evaluate_self_kan_for_coach(
    hand136: List[int],
    melds: List[Dict],
    self_kan_options: List[Dict[str, Any]],
    is_riichi: bool,
    has_riichi_threat: bool,
    remaining_tiles: int,
    kan_count: int,
) -> Optional[Dict[str, Any]]:
    """
    リアルタイムAIコーチ向け：暗槓・加槓 vs カンしない（スルー）の評価値を算出する。
    """
    if not self_kan_options:
        return None

    c34 = tiles136_to_counts34(hand136)
    melds_cnt = len(melds)
    base_sh = calculate_shanten(c34, melds_cnt)
    ai_dec = decide_ai_self_kan(
        hand136=hand136,
        melds=melds,
        is_riichi=is_riichi,
        has_riichi_threat=has_riichi_threat,
        remaining_tiles=remaining_tiles,
        kan_count=kan_count,
        ai_style="balanced",
    )

    skip_score = 40.0
    if has_riichi_threat:
        skip_score += 140.0
    if remaining_tiles < 12:
        skip_score += 80.0
    if is_riichi:
        skip_score += 95.0

    options: List[Dict[str, Any]] = []
    for kopt in self_kan_options:
        ktype = kopt.get("kan_type", "ankan")
        t34 = int(kopt["tile34"])
        tname = kopt["tile"]["name"]
        klabel = "暗槓" if ktype == "ankan" else "加槓"

        score = 0.0
        if ktype == "ankan":
            c34[t34] -= 4
            after_sh = calculate_shanten(c34, melds_cnt + 1)
            c34[t34] += 4
            if after_sh <= base_sh:
                score += 135.0 if base_sh <= 1 else 45.0
            else:
                score -= 140.0
        else:
            after_sh = base_sh
            score += 90.0 if base_sh <= 1 else -35.0
            if has_riichi_threat:
                score -= 110.0  # 槍槓・新ドラ増リスク

        if has_riichi_threat:
            score -= 130.0
        if remaining_tiles < 8:
            score -= 120.0
        if ai_dec and ai_dec.get("tile34") == t34 and ai_dec.get("kan_type") == ktype:
            score = max(score, skip_score + 80.0)

        options.append({
            "action": "self_kan",
            "kan_type": ktype,
            "tile34": t34,
            "label": f"{klabel}（{tname}）",
            "shanten_after": after_sh,
            "raw_score": round(score, 1),
        })

    options.append({
        "action": "skip",
        "label": "カンしない（維持）",
        "shanten_after": base_sh,
        "raw_score": round(skip_score, 1),
    })

    probs = _softmax_probs_from_scores([o["raw_score"] for o in options], temperature=115.0)
    for o, p in zip(options, probs):
        o["ai_prob"] = p
        o["ev_diff"] = round(o["raw_score"] - skip_score, 1)

    options.sort(key=lambda x: (-x["ai_prob"], -x["raw_score"]))
    best = options[0]

    if best["action"] == "skip":
        reason = "他家リーチへの新ドラ献上・槍槓リスクや手牌バランスを考慮し、カンせずに進行するのが無難です。"
    else:
        reason = "シャンテンを崩さずに符アップ・新ドラ・嶺上ツモの恩恵が狙えるためカンが有力です。"

    return {
        "kind": "self_kan",
        "tile_name": self_kan_options[0]["tile"]["name"],
        "recommended_action": best["action"],
        "recommended_label": best["label"],
        "recommended_prob": best["ai_prob"],
        "summary": f"**{best['label']} 推奨 ({best['ai_prob']}%)**。{reason}",
        "options": options,
    }
