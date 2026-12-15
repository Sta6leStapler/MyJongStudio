from typing import Dict, List, Set, Tuple, Optional, Any

from backend.tiles import tile34_to_code, tile34_to_ja, tile34_to_dict
from backend.riichi_reading.models import (
    PlayerRiver,
    SujiInfo,
    SujiStepAnalysis,
    GukeiAroundTile,
    GukeiStepAnalysis,
    ContradictionStepAnalysis,
    ReadingAnalysis,
    SUIT_KEYS,
    SUIT_NAMES_JA,
)


def _build_all_suji_defs() -> List[SujiInfo]:
    defs: List[SujiInfo] = []
    for suit_idx, suit in enumerate(SUIT_KEYS):
        base = suit_idx * 9
        for low_num in range(1, 7):
            high_num = low_num + 3
            low_t34 = base + (low_num - 1)
            high_t34 = base + (high_num - 1)
            defs.append(
                SujiInfo(
                    suji_id=f"{suit}_{low_num}{high_num}",
                    label=f"{low_num}-{high_num}{suit}",
                    suit=suit,
                    suit_idx=suit_idx,
                    low_num=low_num,
                    high_num=high_num,
                    low_tile34=low_t34,
                    high_tile34=high_t34,
                    taatsu_tiles34=(low_t34 + 1, high_t34 - 1),
                )
            )
    return defs


ALL_SUJI_DEFS: List[SujiInfo] = _build_all_suji_defs()
SUJI_BY_LABEL: Dict[str, SujiInfo] = {s.label: s for s in ALL_SUJI_DEFS}


def compute_visible_counts34(
    players: List[PlayerRiver],
    user_hand136: List[int],
    dora_indicator136: int,
) -> List[int]:
    """
    4人の河 + 自分の手牌 + ドラ表示牌 から各牌種(0..33)の見え枚数を厳密集計する。
    """
    counts = [0] * 34
    counts[dora_indicator136 // 4] += 1
    for t136 in user_hand136:
        counts[t136 // 4] += 1
    for p in players:
        for d in p.discards:
            counts[d.tile34] += 1
    return counts


def _early_discard_effect(tile34: int) -> Optional[Tuple[List[str], List[str]]]:
    """
    1〜4巡目の外側数牌（3, 4, 6, 7）早切りによって薄くなる外側筋と、
    相対的に濃くなる反対側筋のラベルリストを返す。
    例: 4p早切り -> 外側(1-4p, 2-5p)が薄く、反対側(5-8p, 6-9p)が濃い。
    """
    if tile34 >= 27:
        return None
    suit = SUIT_KEYS[tile34 // 9]
    num = (tile34 % 9) + 1
    if num in (3, 4):
        return ([f"1-4{suit}", f"2-5{suit}"], [f"5-8{suit}", f"6-9{suit}"])
    if num in (6, 7):
        return ([f"5-8{suit}", f"6-9{suit}"], [f"1-4{suit}", f"2-5{suit}"])
    return None


def analyze_riichi_board(
    players: List[PlayerRiver],
    riichi_seat: int,
    user_hand136: List[int],
    dora_indicator136: int,
    declaration_tile136: Optional[int] = None,
) -> ReadingAnalysis:
    """
    リーチ者・他家3人の河、ドラ表示牌、自分の手牌から、
    ステップ1(両面筋絞り込み) / ステップ2(愚形フィルタリング) / ステップ3(矛盾判定)
    を完全にUI非依存のロジックで推論し、自動解説テキストと模範解答集合を生成する。
    """
    riichi_player = players[riichi_seat]
    visible_counts34 = compute_visible_counts34(players, user_hand136, dora_indicator136)

    # リーチ者の現物集合
    riichi_genbutsu_set: Set[int] = {d.tile34 for d in riichi_player.discards}
    riichi_genbutsu34 = sorted(riichi_genbutsu_set)

    # 宣言牌の特定
    if declaration_tile136 is None:
        decl_discards = [d for d in riichi_player.discards if d.is_riichi_declaration]
        if decl_discards:
            declaration_tile136 = decl_discards[-1].tile136
        elif riichi_player.discards:
            declaration_tile136 = riichi_player.discards[-1].tile136
        else:
            declaration_tile136 = 0
    decl_t34 = declaration_tile136 // 4

    # ------------------------------------------------------------------
    # ステップ1: 両面筋（18筋）の絞り込み
    # ------------------------------------------------------------------
    riichi_suit_counts: Dict[str, int] = {"m": 0, "p": 0, "s": 0}
    table_suit_counts: Dict[str, int] = {"m": 0, "p": 0, "s": 0}
    for d in riichi_player.discards:
        if d.tile34 < 27:
            riichi_suit_counts[SUIT_KEYS[d.tile34 // 9]] += 1
    for p in players:
        for d in p.discards:
            if d.tile34 < 27:
                table_suit_counts[SUIT_KEYS[d.tile34 // 9]] += 1

    most_suit = max(
        SUIT_KEYS,
        key=lambda s: (riichi_suit_counts[s], table_suit_counts[s]),
    )
    most_suit_ja = SUIT_NAMES_JA[most_suit]

    # 1-A. 現物消去（両端のどちらかがリーチ者河にある筋はフリテンで否定）
    eliminated_by_genbutsu: List[str] = []
    genbutsu_elim_set: Set[str] = set()
    for suji in ALL_SUJI_DEFS:
        if suji.low_tile34 in riichi_genbutsu_set or suji.high_tile34 in riichi_genbutsu_set:
            eliminated_by_genbutsu.append(suji.label)
            genbutsu_elim_set.add(suji.label)

    # 1-B. 壁（ノーチャンス）消去: 4枚見えの数牌(2〜8、特に3〜7)をまたぐ両面筋を否定
    wall_tiles34: List[int] = []
    for t34 in range(27):
        num = (t34 % 9) + 1
        if 2 <= num <= 8 and visible_counts34[t34] >= 4:
            wall_tiles34.append(t34)

    eliminated_by_wall: Dict[str, List[str]] = {}
    wall_elim_set: Set[str] = set()
    for w34 in wall_tiles34:
        w_code = tile34_to_code(w34)
        killed: List[str] = []
        for suji in ALL_SUJI_DEFS:
            if w34 in suji.taatsu_tiles34:
                killed.append(suji.label)
                wall_elim_set.add(suji.label)
        if killed:
            eliminated_by_wall[w_code] = killed

    # 1-C. 早切り除外: リーチ者の1〜4巡目の外側数牌(3,4,6,7)
    early_discards: List[Dict[str, Any]] = []
    weakened_set: Set[str] = set()
    strengthened_set: Set[str] = set()
    for d in riichi_player.discards:
        if d.turn <= 4 and not d.is_riichi_declaration:
            eff = _early_discard_effect(d.tile34)
            if eff is not None:
                weak_labels, strong_labels = eff
                # 現物・壁でまだ消えていない筋のうち、早切りで薄くなるもの
                actual_weak = [
                    lbl for lbl in weak_labels
                    if lbl not in genbutsu_elim_set and lbl not in wall_elim_set
                ]
                actual_strong = [
                    lbl for lbl in strong_labels
                    if lbl not in genbutsu_elim_set and lbl not in wall_elim_set
                ]
                for lbl in weak_labels:
                    if lbl not in genbutsu_elim_set and lbl not in wall_elim_set:
                        weakened_set.add(lbl)
                for lbl in strong_labels:
                    if lbl not in genbutsu_elim_set and lbl not in wall_elim_set:
                        strengthened_set.add(lbl)
                early_discards.append({
                    "tile": tile34_to_dict(d.tile34),
                    "tile34": d.tile34,
                    "turn": d.turn,
                    "outer_weak_suji": weak_labels,
                    "newly_weakened_suji": actual_weak,
                    "opposite_strong_suji": strong_labels,
                    "remaining_strong_suji": actual_strong,
                })

    # 同一スートで両側から早切りがあった場合は相殺せず、weakened を優先
    strengthened_opposite_suji = [
        s.label for s in ALL_SUJI_DEFS
        if s.label in strengthened_set and s.label not in weakened_set
    ]
    weakened_by_early_discard = [
        s.label for s in ALL_SUJI_DEFS if s.label in weakened_set
    ]

    # 最終的に残った本命の両面筋
    honmei_suji_objs: List[SujiInfo] = [
        s for s in ALL_SUJI_DEFS
        if s.label not in genbutsu_elim_set
        and s.label not in wall_elim_set
        and s.label not in weakened_set
    ]
    honmei_suji = [s.label for s in honmei_suji_objs]

    # 本命両面筋に対応する待ち牌 (tile34)
    honmei_ryanmen_set: Set[int] = set()
    for s in honmei_suji_objs:
        if visible_counts34[s.low_tile34] < 4 and s.low_tile34 not in riichi_genbutsu_set:
            honmei_ryanmen_set.add(s.low_tile34)
        if visible_counts34[s.high_tile34] < 4 and s.high_tile34 not in riichi_genbutsu_set:
            honmei_ryanmen_set.add(s.high_tile34)
    honmei_ryanmen_tiles34 = sorted(honmei_ryanmen_set)

    # ステップ1解説テキスト生成
    s1_lines: List[str] = []
    s1_lines.append(
        f"リーチ者の河で最も多く切られている色は**{most_suit_ja}**（萬子{riichi_suit_counts['m']}枚・筒子{riichi_suit_counts['p']}枚・索子{riichi_suit_counts['s']}枚）です。"
    )
    if eliminated_by_genbutsu:
        s1_lines.append(
            f"現物（フリテン否定）により **{len(eliminated_by_genbutsu)}筋**（{', '.join(eliminated_by_genbutsu)}）が両面候補から消えます。"
        )
    if wall_tiles34:
        wall_desc = [
            f"{tile34_to_code(w)}（→ {', '.join(eliminated_by_wall[tile34_to_code(w)])}否定）"
            for w in wall_tiles34
            if tile34_to_code(w) in eliminated_by_wall
        ]
        if wall_desc:
            s1_lines.append(f"場と自手で4枚見えの**壁（ノーチャンス）**は {' / '.join(wall_desc)} です。")
    else:
        s1_lines.append("場と自手の合計で4枚見え（壁）になっている数牌はありません。")

    if early_discards:
        ed_parts = []
        for ed in early_discards:
            code = ed["tile"]["code34"]
            turn = ed["turn"]
            outer_s = "・".join(ed["outer_weak_suji"])
            opp_s = "・".join(ed["opposite_strong_suji"])
            ed_parts.append(f"{turn}巡目の**{code}早切り**により外側（{outer_s}）が薄く、反対側（{opp_s}）が濃くなります")
        s1_lines.append(" / ".join(ed_parts) + "。")

    if honmei_suji:
        s1_lines.append(
            f"以上を総合すると、最終的に残る**本命の両面筋**は **{', '.join(honmei_suji)}**（該当牌: {', '.join(tile34_to_code(t) for t in honmei_ryanmen_tiles34)}）です。"
        )
    else:
        s1_lines.append(
            "すべての両面筋が消去または薄くなっており、**愚形待ち（カンチャン・ペンチャン・シャンポン等）**の警戒度が高い局面です。"
        )

    step1 = SujiStepAnalysis(
        most_discarded_suit=most_suit,
        most_discarded_suit_ja=most_suit_ja,
        riichi_suit_discard_counts=riichi_suit_counts,
        table_suit_discard_counts=table_suit_counts,
        eliminated_by_genbutsu=eliminated_by_genbutsu,
        wall_tiles34=wall_tiles34,
        eliminated_by_wall=eliminated_by_wall,
        early_discards=early_discards,
        weakened_by_early_discard=weakened_by_early_discard,
        strengthened_opposite_suji=strengthened_opposite_suji,
        honmei_suji=honmei_suji,
        honmei_ryanmen_tiles34=honmei_ryanmen_tiles34,
        summary_text="\n".join(s1_lines),
    )

    # ------------------------------------------------------------------
    # ステップ2: 宣言牌 X 周辺の愚形候補フィルタリング (X±1, X±2)
    # ------------------------------------------------------------------
    around_tiles: List[GukeiAroundTile] = []
    filtered_out_tiles34: List[int] = []
    dangerous_gukei_tiles34: List[int] = []

    if decl_t34 < 27:
        suit_base = (decl_t34 // 9) * 9
        decl_num = (decl_t34 % 9) + 1
        for offset in (-2, -1, 1, 2):
            target_num = decl_num + offset
            if not (1 <= target_num <= 9):
                continue
            t34 = suit_base + (target_num - 1)
            vis = visible_counts34[t34]
            if t34 in riichi_genbutsu_set:
                status = "genbutsu"
                reason = "リーチ者の現物（フリテン）のため否定"
                filtered_out_tiles34.append(t34)
            elif vis >= 4:
                status = "wall_4"
                reason = f"4枚見えのため残り0枚で否定"
                filtered_out_tiles34.append(t34)
            elif vis >= 2:
                status = "filtered_2plus"
                reason = f"場＋自手で{vis}枚見えており愚形候補として薄い（除外）"
                filtered_out_tiles34.append(t34)
            else:
                status = "dangerous"
                reason = f"見え枚数{vis}枚と生牌に近く、宣言牌周辺の愚形（カンチャン・ペンチャン・シャンポン）として要警戒"
                dangerous_gukei_tiles34.append(t34)
            around_tiles.append(
                GukeiAroundTile(
                    tile34=t34,
                    offset=offset,
                    visible_count=vis,
                    status=status,
                    reason=reason,
                )
            )

    decl_code = tile34_to_code(decl_t34)
    s2_lines: List[str] = []
    if decl_t34 < 27:
        two_plus_codes = [
            f"{tile34_to_code(a.tile34)}({a.visible_count}枚見え)"
            for a in around_tiles
            if a.status in ("filtered_2plus", "wall_4")
        ]
        gen_codes = [
            tile34_to_code(a.tile34) for a in around_tiles if a.status == "genbutsu"
        ]
        danger_codes = [tile34_to_code(t) for t in dangerous_gukei_tiles34]
        s2_lines.append(f"リーチ宣言牌 **{decl_code}** の周辺（±1, ±2）を確認します。")
        if two_plus_codes:
            s2_lines.append(
                f"すでに場と自手で2枚以上見えている **{', '.join(two_plus_codes)}** は愚形として薄いため除外できます。"
            )
        if gen_codes:
            s2_lines.append(f"また **{', '.join(gen_codes)}** はリーチ者の現物のため除外されます。")
        if danger_codes:
            s2_lines.append(
                f"結果として、宣言牌周辺で警戒すべき残りの愚形候補は **{', '.join(danger_codes)}** です。"
            )
        else:
            s2_lines.append(
                "宣言牌周辺は現物または2枚以上見えで厚くカバーされており、周辺愚形の危険度は低めです。"
            )
    else:
        s2_lines.append(
            f"リーチ宣言牌は字牌の **{tile34_to_ja(decl_t34)}** のため、数牌の宣言牌周辺（±1, ±2）による愚形絞り込みは適用外です。"
        )

    step2 = GukeiStepAnalysis(
        declaration_tile34=decl_t34,
        around_tiles=around_tiles,
        filtered_out_tiles34=filtered_out_tiles34,
        dangerous_gukei_tiles34=dangerous_gukei_tiles34,
        summary_text="\n".join(s2_lines),
    )

    # ------------------------------------------------------------------
    # ステップ3: 応用・矛盾判定（宣言牌の隣 X-1 / X+1 が4枚見え ＋ 過去捨て牌との整合性）
    # ------------------------------------------------------------------
    step3 = _detect_contradiction_pattern(
        decl_t34=decl_t34,
        visible_counts34=visible_counts34,
        riichi_player=riichi_player,
        genbutsu_elim_set=genbutsu_elim_set,
        early_discards=early_discards,
    )

    # ------------------------------------------------------------------
    # 最終模範解答集合（本命両面筋の牌 ∪ 警戒すべき愚形候補）
    # ※ 壁・矛盾で否定された両面筋はすでに step1.honmei_ryanmen_tiles34 から除外済み
    # ------------------------------------------------------------------
    expected_set: Set[int] = set(honmei_ryanmen_tiles34) | set(dangerous_gukei_tiles34)
    # 4枚見えや現物は絶対に当たり得ないため念のため除外
    expected_target_tiles34 = sorted(
        t for t in expected_set
        if t not in riichi_genbutsu_set and visible_counts34[t] < 4
    )

    return ReadingAnalysis(
        visible_counts34=visible_counts34,
        riichi_genbutsu34=riichi_genbutsu34,
        step1=step1,
        step2=step2,
        step3=step3,
        expected_target_tiles34=expected_target_tiles34,
    )


def _detect_contradiction_pattern(
    decl_t34: int,
    visible_counts34: List[int],
    riichi_player: PlayerRiver,
    genbutsu_elim_set: Set[str],
    early_discards: List[Dict[str, Any]],
) -> ContradictionStepAnalysis:
    """
    上級向け矛盾パターンを検出する:
    宣言牌 X の隣 (X-1 または X+1) が4枚見え（壁）であり、かつ過去の捨て牌（早切り等）との
    整合性から、一見本命に見える同色の両面筋が論理的に否定されるケース。
    """
    if decl_t34 >= 27:
        return ContradictionStepAnalysis(has_contradiction=False)

    suit_idx = decl_t34 // 9
    suit = SUIT_KEYS[suit_idx]
    suit_base = suit_idx * 9
    decl_num = (decl_t34 % 9) + 1

    # 宣言牌 X の隣 (X-1 or X+1) で4枚見えになっている牌を探す
    adjacent_walls: List[int] = []
    for offset in (-1, 1):
        adj_num = decl_num + offset
        if 2 <= adj_num <= 8:
            adj_t34 = suit_base + (adj_num - 1)
            if visible_counts34[adj_t34] >= 4:
                adjacent_walls.append(adj_t34)

    if not adjacent_walls:
        return ContradictionStepAnalysis(has_contradiction=False)

    # 同色の過去捨て牌（特に早切り、または1〜6巡目の数牌）との整合性をチェック
    same_suit_past = [
        d for d in riichi_player.discards
        if not d.is_riichi_declaration and d.tile34 < 27 and (d.tile34 // 9) == suit_idx
    ]
    if not same_suit_past:
        return ContradictionStepAnalysis(has_contradiction=False)

    # 最も説得力の高い (adjacent_wall, past_discard) の組み合わせを選択
    best_match: Optional[Tuple[int, int, List[str], List[str]]] = None
    for adj_t34 in adjacent_walls:
        # この隣接壁によって否定されるが、現物（リーチ者河）では消えていない「一見本命の無スジ両面筋」
        negated_unpassed_suji = [
            s for s in ALL_SUJI_DEFS
            if s.suit_idx == suit_idx
            and adj_t34 in s.taatsu_tiles34
            and s.label not in genbutsu_elim_set
        ]
        if not negated_unpassed_suji:
            continue

        # 過去の捨て牌のうち、その否定された筋を「一見本命（反対側の濃い筋）」に見せている牌を優先
        chosen_past = None
        seemingly_labels = [s.label for s in negated_unpassed_suji]
        for ed in early_discards:
            if (ed["tile34"] // 9) == suit_idx:
                opp_set = set(ed["opposite_strong_suji"])
                if any(lbl in opp_set for lbl in seemingly_labels):
                    chosen_past = ed["tile34"]
                    break
        if chosen_past is None:
            chosen_past = same_suit_past[0].tile34

        negated_labels = [s.label for s in negated_unpassed_suji]
        best_match = (adj_t34, chosen_past, seemingly_labels, negated_labels)
        break

    if best_match is None:
        return ContradictionStepAnalysis(has_contradiction=False)

    adj_t34, past_t34, seemingly_labels, negated_labels = best_match
    decl_code = tile34_to_code(decl_t34)
    adj_code = tile34_to_code(adj_t34)
    past_code = tile34_to_code(past_t34)

    negated_tiles_set: Set[int] = set()
    for lbl in negated_labels:
        s_obj = SUJI_BY_LABEL[lbl]
        negated_tiles_set.add(s_obj.low_tile34)
        negated_tiles_set.add(s_obj.high_tile34)

    past_turn = next(
        (d.turn for d in same_suit_past if d.tile34 == past_t34), 1
    )
    adj_pos_str = "下隣" if adj_t34 < decl_t34 else "上隣"

    # 具体的にどのターツが成立しないか明記
    taatsu_strs = []
    for lbl in negated_labels:
        s_obj = SUJI_BY_LABEL[lbl]
        t_a = (s_obj.taatsu_tiles34[0] % 9) + 1
        t_b = (s_obj.taatsu_tiles34[1] % 9) + 1
        taatsu_strs.append(f"{t_a}-{t_b}{suit}ターツ（{lbl}待ち）")

    summary = (
        f"過去の{past_turn}巡目に **{past_code}** が切られており、無スジの **{', '.join(seemingly_labels)}** は一見すると本命の両面筋に見えます。\n"
        f"しかし、最終手出しである宣言牌 **{decl_code}** の{adj_pos_str}の **{adj_code}** が場と自手で**4枚すべて見えている**ため、"
        f"リーチ者は **{adj_code}** を1枚も保持できず、{'・'.join(taatsu_strs)} は手牌構成上成立しません。\n"
        f"宣言牌 **{decl_code}** を最後まで引っ張っていた事実と併せても、この一見本命筋は論理的に否定されます。"
    )

    return ContradictionStepAnalysis(
        has_contradiction=True,
        wall_adjacent_tile34=adj_t34,
        related_past_discard34=past_t34,
        seemingly_honmei_suji=seemingly_labels,
        negated_suji=negated_labels,
        negated_tiles34=sorted(negated_tiles_set),
        summary_text=summary,
    )
