import random
import uuid
from typing import Dict, List, Optional, Set, Tuple

from backend.engine import calculate_shanten, get_ukeire_for_13_tiles
from backend.tiles import tiles136_to_counts34, get_dora_tile34, is_aka
from backend.riichi_reading.models import (
    DiscardTile,
    PlayerRiver,
    RiichiReadingProblem,
    SUIT_KEYS,
)
from backend.riichi_reading.analyzer import (
    ALL_SUJI_DEFS,
    SUJI_BY_LABEL,
    analyze_riichi_board,
)

PLAYER_NAMES = {
    0: "自家",
    1: "下家",
    2: "対面",
    3: "上家",
}


class TilePool:
    """
    136枚の牌山を厳密管理するプール。
    全領域で同一牌IDの重複や1牌種5枚以上の矛盾を構造的に防止する。
    """

    def __init__(self, rng: random.Random):
        self._rng = rng
        self._by_34: Dict[int, List[int]] = {}
        for t34 in range(34):
            ids = [t34 * 4 + i for i in range(4)]
            self._rng.shuffle(ids)
            self._by_34[t34] = ids

    def remaining(self, tile34: int) -> int:
        return len(self._by_34[tile34])

    def can_take(self, counts: Dict[int, int]) -> bool:
        return all(self.remaining(t34) >= cnt for t34, cnt in counts.items())

    def take(self, tile34: int) -> Optional[int]:
        if not self._by_34[tile34]:
            return None
        return self._by_34[tile34].pop()

    def take_many(self, tile34: int, count: int) -> Optional[List[int]]:
        if self.remaining(tile34) < count:
            return None
        return [self._by_34[tile34].pop() for _ in range(count)]

    def put_back(self, tile136: int) -> None:
        self._by_34[tile136 // 4].append(tile136)

    def all_remaining_34(self) -> List[int]:
        return [t34 for t34 in range(34) if self._by_34[t34]]


def _is_yakuhai(tile34: int, round_wind: int, player_wind: int) -> bool:
    if tile34 < 27:
        return False
    if tile34 >= 31:  # 白發中
        return True
    wind_idx = tile34 - 27
    return wind_idx == (round_wind % 4) or wind_idx == (player_wind % 4)


def _tile_natural_discard_tier(
    tile136: int,
    round_wind: int,
    player_wind: int,
    dora_tile34: int,
) -> Tuple[int, int]:
    """
    現実の麻雀における一般的な切り出し優先順 (tier, sub_order) を返す（小さいほど序盤に切られやすい）。
      Tier 0: オタ風（客風・非ドラ）
      Tier 1: 孤立 1・9 端牌（非ドラ）
      Tier 2: 役牌（場風・自風・三元牌・非ドラ）
      Tier 3: 孤立 2・8 準端牌（非ドラ）
      Tier 4: 3・7 外側寄り中張牌（非ドラ）
      Tier 5: 4・6 中張牌（非ドラ）
      Tier 6: 5 中張牌（非ドラ・非赤）
      Tier 7: ドラ牌・赤5牌（極力終盤・後半まで引っ張る）
    """
    t34 = tile136 // 4
    if t34 == dora_tile34 or is_aka(tile136):
        return (7, t34)
    if t34 >= 27:
        if not _is_yakuhai(t34, round_wind, player_wind):
            return (0, t34)
        return (2, t34)

    num = (t34 % 9) + 1
    dist_from_edge = min(num - 1, 9 - num)  # 1,9->0 / 2,8->1 / 3,7->2 / 4,6->3 / 5->4
    if dist_from_edge == 0:
        return (1, num)
    if dist_from_edge == 1:
        return (3, num)
    if dist_from_edge == 2:
        return (4, num)
    if dist_from_edge == 3:
        return (5, num)
    return (6, num)


def _group_realistic_blocks(
    tiles136: List[int],
    round_wind: int,
    player_wind: int,
    dora_tile34: int,
    rng: random.Random,
) -> List[List[Tuple[int, str]]]:
    """
    中盤以降の捨て牌群から、現実の麻雀らしいまとまり（トイツ落とし・ペンチャン/カンチャン落とし・単発打牌）
    を抽出してブロック化する。各要素は (tile136, kind) で kind は 'normal' | 'pair_drop' | 'taatsu_drop'。
    """
    remaining = list(tiles136)
    blocks: List[List[Tuple[int, str]]] = []

    # 1. 同種2枚がある場合はトイツ落とし or 後ツモ切りとして扱う（45%でトイツ落とし）
    by_34: Dict[int, List[int]] = {}
    for tid in remaining:
        by_34.setdefault(tid // 4, []).append(tid)

    used_ids: Set[int] = set()
    for t34, ids in list(by_34.items()):
        if len(ids) >= 2 and rng.random() < 0.45:
            pair_ids = ids[:2]
            blocks.append([(pair_ids[0], "pair_drop"), (pair_ids[1], "pair_drop")])
            used_ids.update(pair_ids)

    leftovers = [tid for tid in remaining if tid not in used_ids]

    # 2. 同スートの隣接/ペンチャン/カンチャン（距離1〜2）が2枚あれば、外側→内側のターツ落としにまとめる
    by_suit: Dict[int, List[int]] = {0: [], 1: [], 2: []}
    honors: List[int] = []
    for tid in leftovers:
        t34 = tid // 4
        if t34 < 27:
            by_suit[t34 // 9].append(tid)
        else:
            honors.append(tid)

    for s_idx in range(3):
        s_tiles = sorted(by_suit[s_idx], key=lambda x: (x // 4) % 9)
        taken_idx: Set[int] = set()
        for i in range(len(s_tiles)):
            if i in taken_idx:
                continue
            n1 = ((s_tiles[i] // 4) % 9) + 1
            paired_j = None
            for j in range(i + 1, len(s_tiles)):
                if j in taken_idx:
                    continue
                n2 = ((s_tiles[j] // 4) % 9) + 1
                # 現実の麻雀で落とされやすい愚形ターツ（ペンチャン 1-2 / 8-9、またはカンチャン 距離2）のみをターツ落としにまとめる
                is_penchan = (n1 == 1 and n2 == 2) or (n1 == 8 and n2 == 9)
                is_kanchan = (n2 - n1 == 2)
                if (is_penchan or is_kanchan) and s_tiles[i] // 4 != dora_tile34 and s_tiles[j] // 4 != dora_tile34:
                    paired_j = j
                    break
            if paired_j is not None and rng.random() < 0.6:
                t1, t2 = s_tiles[i], s_tiles[paired_j]
                n2 = ((t2 // 4) % 9) + 1
                # 外側を先に切る（例: 1m->2m, 9p->8p, 2s->4s, 8s->6s）
                d1 = min(n1 - 1, 9 - n1)
                d2 = min(n2 - 1, 9 - n2)
                if d1 <= d2:
                    blocks.append([(t1, "taatsu_drop"), (t2, "taatsu_drop")])
                else:
                    blocks.append([(t2, "taatsu_drop"), (t1, "taatsu_drop")])
                taken_idx.add(i)
                taken_idx.add(paired_j)
            else:
                blocks.append([(s_tiles[i], "normal")])
                taken_idx.add(i)

    for tid in honors:
        blocks.append([(tid, "normal")])

    def block_sort_key(blk: List[Tuple[int, str]]) -> Tuple[float, float]:
        # ブロック内の平均ティアにわずかな揺らぎを加えて単調になりすぎないようにする
        tiers = [
            _tile_natural_discard_tier(tid, round_wind, player_wind, dora_tile34)[0]
            for tid, _ in blk
        ]
        avg_tier = sum(tiers) / len(tiers)
        # ターツ落としは中盤寄り
        if blk[0][1] in ("taatsu_drop", "pair_drop"):
            avg_tier = max(avg_tier, 3.8)
        return (avg_tier + rng.uniform(-0.35, 0.35), rng.random())

    blocks.sort(key=block_sort_key)
    return blocks


def build_realistic_discards(
    tiles136: List[int],
    round_wind: int,
    player_wind: int,
    dora_tile34: int,
    rng: random.Random,
    early_forced_tiles136: Optional[List[int]] = None,
    declaration_tile136: Optional[int] = None,
) -> List[DiscardTile]:
    """
    与えられた捨て牌集合を、現実の麻雀で自然な切り順（オタ風→端牌→役牌→準端牌→早切り→中盤手組み/ターツ落とし）
    および自然な手出し・ツモ切りパターンに整列して DiscardTile リストを構築する。
    early_forced_tiles136 が指定された場合、それらの牌は必ず 1〜4巡目（かつオタ風・端牌の後ろ）に配置する。
    """
    forced_early = list(early_forced_tiles136 or [])
    forced_set = set(forced_early)
    pool_rest = [t for t in tiles136 if t not in forced_set]

    # 1〜4巡目スロットにふさわしい序盤牌（Tier 0〜3: オタ風・1/9・役牌・2/8）を分離
    # ただしドラや赤5は絶対に序盤枠へ入れない
    early_cands: List[int] = []
    mid_cands: List[int] = []
    seen_early_34: Set[int] = set()

    # 優先度順にソートして、序盤に自然な牌から最大 (4 - len(forced_early)) 枚を選ぶ
    pool_rest_sorted = sorted(
        pool_rest,
        key=lambda tid: (
            _tile_natural_discard_tier(tid, round_wind, player_wind, dora_tile34)[0],
            rng.random(),
        ),
    )
    max_early_fill = max(0, 4 - len(forced_early))
    for tid in pool_rest_sorted:
        t34 = tid // 4
        tier = _tile_natural_discard_tier(tid, round_wind, player_wind, dora_tile34)[0]
        if (
            len(early_cands) < max_early_fill
            and tier <= 3
            and t34 not in seen_early_34
        ):
            early_cands.append(tid)
            seen_early_34.add(t34)
        else:
            mid_cands.append(tid)

    # もし序盤枠が4枚未満で forced_early があるなら、forced_early が 2〜4巡目に収まるようそのまま結合
    # 序盤内の整列: オタ風(0) -> 1/9(1) -> 役牌(2) -> 2/8(3) -> forced_early(3,4,6,7早切り)
    early_cands.sort(
        key=lambda tid: (
            _tile_natural_discard_tier(tid, round_wind, player_wind, dora_tile34)[0],
            rng.random() * 0.4,
        )
    )
    forced_early.sort(
        key=lambda tid: (
            _tile_natural_discard_tier(tid, round_wind, player_wind, dora_tile34)[0],
            rng.random(),
        )
    )
    early_ordered: List[Tuple[int, str]] = (
        [(tid, "early") for tid in early_cands]
        + [(tid, "early_forced") for tid in forced_early]
    )

    # 中盤以降の整列（ターツ落とし・トイツ落とし・外側→内側）
    # ※ 後半に残ったオタ風・1/9牌は「後から引いてそのまま切ったツモ切り」として自然に分散配置する
    late_tsumogiri_cands: List[int] = []
    mid_main_cands: List[int] = []
    for tid in mid_cands:
        tier = _tile_natural_discard_tier(tid, round_wind, player_wind, dora_tile34)[0]
        if tier in (0, 1):
            late_tsumogiri_cands.append(tid)
        else:
            mid_main_cands.append(tid)

    mid_blocks = _group_realistic_blocks(
        mid_main_cands, round_wind, player_wind, dora_tile34, rng
    )
    mid_ordered: List[Tuple[int, str]] = []
    for blk in mid_blocks:
        mid_ordered.extend(blk)

    # 後半に残ったオタ風・1/9牌を中盤以降へランダムに差し込む（ツモ切りタグ付き）
    rng.shuffle(late_tsumogiri_cands)
    for tid in late_tsumogiri_cands:
        insert_pos = rng.randint(0, len(mid_ordered))
        mid_ordered.insert(insert_pos, (tid, "late_tsumogiri"))

    combined = early_ordered + mid_ordered

    # 手出し / ツモ切りフラグを麻雀のセオリーに沿って付与
    discards: List[DiscardTile] = []
    seen_before_34: Set[int] = set()
    for idx, (tid, kind) in enumerate(combined):
        turn_num = idx + 1
        t34 = tid // 4
        tier = _tile_natural_discard_tier(tid, round_wind, player_wind, dora_tile34)[0]

        if turn_num == 1:
            # 1巡目は配牌整理の手出し
            is_tsumogiri = False
        elif kind == "early_forced":
            # 早切りはブロック選択による手出しが基本
            is_tsumogiri = False
        elif kind == "pair_drop":
            # トイツ落としは2枚とも手出し
            is_tsumogiri = False
        elif t34 in seen_before_34:
            # 以前切った牌をもう一度切る場合はツモ切りが自然
            is_tsumogiri = True
        elif kind == "taatsu_drop":
            # ペンチャン・カンチャン落としは手出し
            is_tsumogiri = False
        elif kind == "late_tsumogiri":
            # 5巡目以降に切られるオタ風・1/9端牌は不要ツモ切りで完全に自然
            is_tsumogiri = True
        elif kind == "early":
            # 2〜4巡目の配牌整理は大部分が手出し（たまに不要字牌ツモ切り）
            is_tsumogiri = (tier == 0 and turn_num >= 3 and rng.random() < 0.35)
        else:
            # 中盤の通常数牌: 手出し多め＋適度なツモ切り（約25〜30%）
            # ドラや赤5は手出し（不要判断）が自然
            if tier == 7:
                is_tsumogiri = (rng.random() < 0.20)
            else:
                is_tsumogiri = (rng.random() < 0.28)

        discards.append(
            DiscardTile(
                tile136=tid,
                turn=turn_num,
                is_tsumogiri=is_tsumogiri,
                is_riichi_declaration=False,
            )
        )
        seen_before_34.add(t34)

    if declaration_tile136 is not None:
        discards.append(
            DiscardTile(
                tile136=declaration_tile136,
                turn=len(discards) + 1,
                is_tsumogiri=False,
                is_riichi_declaration=True,
            )
        )

    return discards
def _make_tile34(suit_idx: int, num_1to9: int) -> int:
    return suit_idx * 9 + (num_1to9 - 1)


def _extract_wait_tiles34(hand136: List[int]) -> List[int]:
    c34 = tiles136_to_counts34(hand136)
    if calculate_shanten(c34) != 0:
        return []
    uk = get_ukeire_for_13_tiles(c34)
    return sorted(item["tile34"] for item in uk["tiles"])


def _build_complete_mentsu_and_pair(
    pool: TilePool,
    rng: random.Random,
    forbidden_tiles34: Set[int],
    need_mentsu: int,
    need_pair: bool,
) -> Optional[List[int]]:
    """
    指定した禁止牌を避けつつ、完成面子(need_mentsu個)と雀頭(need_pair)をプールから構築する。
    """
    taken: List[int] = []

    def rollback() -> None:
        for tid in taken:
            pool.put_back(tid)

    # 1. 雀頭
    if need_pair:
        pair_candidates = [
            t34 for t34 in range(34)
            if t34 not in forbidden_tiles34 and pool.remaining(t34) >= 2
        ]
        rng.shuffle(pair_candidates)
        picked_pair = False
        for t34 in pair_candidates:
            res = pool.take_many(t34, 2)
            if res is not None:
                taken.extend(res)
                picked_pair = True
                break
        if not picked_pair:
            rollback()
            return None

    # 2. 完成面子（順子多め＋たまに刻子）
    for _ in range(need_mentsu):
        placed = False
        # 候補順子・刻子リスト
        options: List[Tuple[str, List[int]]] = []
        for s_idx in range(3):
            for n in range(1, 8):
                seq = [_make_tile34(s_idx, n), _make_tile34(s_idx, n + 1), _make_tile34(s_idx, n + 2)]
                if all(t not in forbidden_tiles34 and pool.remaining(t) >= 1 for t in seq):
                    options.append(("shuntsu", seq))
        for t34 in range(34):
            if t34 not in forbidden_tiles34 and pool.remaining(t34) >= 3:
                options.append(("koutsu", [t34, t34, t34]))

        if not options:
            rollback()
            return None

        # 順子を優先的に選ぶ（実戦的な手牌にする）
        shuntsu_opts = [o for o in options if o[0] == "shuntsu"]
        koutsu_opts = [o for o in options if o[0] == "koutsu"]
        if shuntsu_opts and (not koutsu_opts or rng.random() < 0.78):
            _, tiles_needed = rng.choice(shuntsu_opts)
        else:
            _, tiles_needed = rng.choice(koutsu_opts)

        req_counts: Dict[int, int] = {}
        for t in tiles_needed:
            req_counts[t] = req_counts.get(t, 0) + 1
        if pool.can_take(req_counts):
            for t in tiles_needed:
                tid = pool.take(t)
                assert tid is not None
                taken.append(tid)
            placed = True

        if not placed:
            rollback()
            return None

    return taken


def _construct_riichi_hand_and_declaration(
    pool: TilePool,
    rng: random.Random,
    wait_category: str,
    difficulty: str,
) -> Optional[Dict]:
    """
    ステップ1: リーチ者の13枚テンパイ手牌と、最終手出しであるリーチ宣言牌 X を先に決定する。
    上級モードの場合は、宣言牌隣接牌 W (X-1 or X+1) を4枚見え壁として予約する。
    """
    suits = [0, 1, 2]
    rng.shuffle(suits)
    wait_suit = suits[0]

    # 上級モード用の矛盾予約情報
    adv_spec: Optional[Dict] = None
    reserved_wall_tiles34: Set[int] = set()
    forbidden_in_riichi_hand: Set[int] = set()

    if difficulty == "advanced":
        # 宣言牌 X, 隣接壁 W (X±1), 過去早切り E, 一見本命だが矛盾で否定される筋
        # 例:
        #   X=7, W=6, E=3 -> 5-8(6壁) が 3早切り反対側の本命筋に見えるのに否定
        #   X=3, W=4, E=7 -> 2-5(4壁) が 7早切り反対側の本命筋に見えるのに否定
        #   X=6, W=5, E=3 -> 4-7(5壁) が無スジ本命に見えるのに否定
        #   X=4, W=5, E=7 -> 3-6(5壁) が無スジ本命に見えるのに否定
        adv_templates = [
            {"decl_num": 7, "wall_num": 6, "early_num": 3, "trap_suji": (5, 8)},
            {"decl_num": 3, "wall_num": 4, "early_num": 7, "trap_suji": (2, 5)},
            {"decl_num": 6, "wall_num": 5, "early_num": 3, "trap_suji": (4, 7)},
            {"decl_num": 4, "wall_num": 5, "early_num": 7, "trap_suji": (3, 6)},
        ]
        tpl = rng.choice(adv_templates)
        # 矛盾スートは、両面待ちなら別スートにする（愚形なら同スートも可だが別スートだと干渉ゼロで安全）
        adv_suit = suits[1] if wait_category == "ryanmen" else suits[0]
        decl_t34 = _make_tile34(adv_suit, tpl["decl_num"])
        wall_t34 = _make_tile34(adv_suit, tpl["wall_num"])
        early_t34 = _make_tile34(adv_suit, tpl["early_num"])
        trap_low = _make_tile34(adv_suit, tpl["trap_suji"][0])
        trap_high = _make_tile34(adv_suit, tpl["trap_suji"][1])

        reserved_wall_tiles34.add(wall_t34)
        forbidden_in_riichi_hand.add(wall_t34)
        adv_spec = {
            "suit_idx": adv_suit,
            "decl_t34": decl_t34,
            "wall_t34": wall_t34,
            "early_t34": early_t34,
            "trap_end_tiles34": {trap_low, trap_high},
        }
        if wait_category != "ryanmen":
            wait_suit = adv_suit

    # 待ち部分の構築
    wait_tiles_in_hand: List[int] = []
    expected_waits34: List[int] = []
    decl_t34_chosen: Optional[int] = None
    need_pair = True
    need_mentsu = 3

    if wait_category == "ryanmen":
        # 両面待ちターツ (a, a+1) where a in 2..7 -> 待ちは (a-1, a+2)
        a_candidates = [2, 3, 4, 5, 6, 7]
        rng.shuffle(a_candidates)
        a = a_candidates[0]
        t_a = _make_tile34(wait_suit, a)
        t_b = _make_tile34(wait_suit, a + 1)
        w_low = _make_tile34(wait_suit, a - 1)
        w_high = _make_tile34(wait_suit, a + 2)
        expected_waits34 = sorted([w_low, w_high])
        wait_tiles_in_hand = [t_a, t_b]

        # 干渉防止のため、待ちスートの周辺牌を完成面子から避ける
        for n in range(max(1, a - 2), min(9, a + 3) + 1):
            forbidden_in_riichi_hand.add(_make_tile34(wait_suit, n))

        if adv_spec is not None:
            decl_t34_chosen = adv_spec["decl_t34"]
        else:
            decl_suit = suits[1]
            decl_num = rng.choice([3, 4, 5, 6, 7])
            decl_t34_chosen = _make_tile34(decl_suit, decl_num)

    elif wait_category == "kanchan":
        if adv_spec is not None:
            # 宣言牌 X の周辺 (X±1, X±2) にカンチャン待ちを置く（ただし壁Wは使えない）
            adv_suit = adv_spec["suit_idx"]
            d_num = (adv_spec["decl_t34"] % 9) + 1
            w_num = (adv_spec["wall_t34"] % 9) + 1
            # 待ち牌 n (2..8) を選び、(n-1, n+1) が壁Wと被らず、n が d_num±1 or d_num±2 に入る
            kanchan_cands = []
            for offset in (-2, -1, 1, 2):
                n = d_num + offset
                if 2 <= n <= 8 and (n - 1) != w_num and (n + 1) != w_num and n != w_num:
                    if n != (adv_spec["early_t34"] % 9) + 1:
                        kanchan_cands.append(n)
            if not kanchan_cands:
                return None
            n = rng.choice(kanchan_cands)
            t_a = _make_tile34(adv_suit, n - 1)
            t_b = _make_tile34(adv_suit, n + 1)
            w_mid = _make_tile34(adv_suit, n)
            expected_waits34 = [w_mid]
            wait_tiles_in_hand = [t_a, t_b]
            decl_t34_chosen = adv_spec["decl_t34"]
            for k in range(max(1, n - 2), min(9, n + 2) + 1):
                forbidden_in_riichi_hand.add(_make_tile34(adv_suit, k))
        else:
            n = rng.choice([3, 4, 5, 6, 7])
            t_a = _make_tile34(wait_suit, n - 1)
            t_b = _make_tile34(wait_suit, n + 1)
            w_mid = _make_tile34(wait_suit, n)
            expected_waits34 = [w_mid]
            wait_tiles_in_hand = [t_a, t_b]
            # 宣言牌 X は n±1 or n±2（カンチャンフォロー外しやリャンカン選択）
            decl_offsets = [o for o in (-2, -1, 1, 2) if 1 <= n + o <= 9]
            decl_t34_chosen = _make_tile34(wait_suit, n + rng.choice(decl_offsets))
            for k in range(max(1, n - 2), min(9, n + 2) + 1):
                forbidden_in_riichi_hand.add(_make_tile34(wait_suit, k))

    elif wait_category == "penchan":
        if adv_spec is not None:
            adv_suit = adv_spec["suit_idx"]
            d_num = (adv_spec["decl_t34"] % 9) + 1
            w_num = (adv_spec["wall_t34"] % 9) + 1
            # 1-2(3待ち) または 8-9(7待ち) で、待ちが d_num±1 or d_num±2 に入る側を選ぶ
            pen_opts = []
            if abs(3 - d_num) in (1, 2) and w_num not in (1, 2, 3):
                pen_opts.append(([1, 2], 3))
            if abs(7 - d_num) in (1, 2) and w_num not in (7, 8, 9):
                pen_opts.append(([8, 9], 7))
            if not pen_opts:
                # もしテンプレートと噛み合わなければ別スートのペンチャン + 宣言牌周辺愚形にする
                return None
            pair_nums, wait_num = rng.choice(pen_opts)
            wait_tiles_in_hand = [_make_tile34(adv_suit, x) for x in pair_nums]
            expected_waits34 = [_make_tile34(adv_suit, wait_num)]
            decl_t34_chosen = adv_spec["decl_t34"]
            for k in range(max(1, wait_num - 2), min(9, wait_num + 2) + 1):
                forbidden_in_riichi_hand.add(_make_tile34(adv_suit, k))
        else:
            if rng.random() < 0.5:
                wait_tiles_in_hand = [_make_tile34(wait_suit, 1), _make_tile34(wait_suit, 2)]
                expected_waits34 = [_make_tile34(wait_suit, 3)]
                decl_t34_chosen = _make_tile34(wait_suit, rng.choice([4, 5]))
                for k in range(1, 6):
                    forbidden_in_riichi_hand.add(_make_tile34(wait_suit, k))
            else:
                wait_tiles_in_hand = [_make_tile34(wait_suit, 8), _make_tile34(wait_suit, 9)]
                expected_waits34 = [_make_tile34(wait_suit, 7)]
                decl_t34_chosen = _make_tile34(wait_suit, rng.choice([5, 6]))
                for k in range(5, 10):
                    forbidden_in_riichi_hand.add(_make_tile34(wait_suit, k))

    elif wait_category == "shanpon":
        need_pair = False
        need_mentsu = 3
        if adv_spec is not None:
            adv_suit = adv_spec["suit_idx"]
            d_num = (adv_spec["decl_t34"] % 9) + 1
            w_num = (adv_spec["wall_t34"] % 9) + 1
            early_num = (adv_spec["early_t34"] % 9) + 1
            # 宣言牌 X の周辺 (X±1, X±2) に2つの対子を置く（互いに連続せず、壁W・早切りEと被らない）
            cands = [
                d_num + o for o in (-2, -1, 1, 2)
                if 1 <= d_num + o <= 9 and (d_num + o) != w_num and (d_num + o) != early_num
            ]
            pair_choices = [
                (cands[i], cands[j])
                for i in range(len(cands))
                for j in range(i + 1, len(cands))
                if abs(cands[i] - cands[j]) >= 2
            ]
            if not pair_choices:
                return None
            n1, n2 = rng.choice(pair_choices)
            t1 = _make_tile34(adv_suit, n1)
            t2 = _make_tile34(adv_suit, n2)
            wait_tiles_in_hand = [t1, t1, t2, t2]
            expected_waits34 = sorted([t1, t2])
            decl_t34_chosen = adv_spec["decl_t34"]
            for k in range(max(1, min(n1, n2) - 1), min(9, max(n1, n2) + 1) + 1):
                forbidden_in_riichi_hand.add(_make_tile34(adv_suit, k))
        else:
            # 例: 33455 から 4 切りで 3・5 のシャンポン待ち（どちらも宣言牌の ±1）
            mid = rng.choice([3, 4, 5, 6, 7])
            t1 = _make_tile34(wait_suit, mid - 1)
            t2 = _make_tile34(wait_suit, mid + 1)
            wait_tiles_in_hand = [t1, t1, t2, t2]
            expected_waits34 = sorted([t1, t2])
            decl_t34_chosen = _make_tile34(wait_suit, mid)
            for k in range(max(1, mid - 2), min(9, mid + 2) + 1):
                forbidden_in_riichi_hand.add(_make_tile34(wait_suit, k))
    else:
        return None

    assert decl_t34_chosen is not None

    # 宣言牌と待ち牌が同じにならないようにする
    if decl_t34_chosen in expected_waits34:
        return None

    # 待ち部分 + 宣言牌をプールから確保
    req_init: Dict[int, int] = {decl_t34_chosen: 1}
    for t in wait_tiles_in_hand:
        req_init[t] = req_init.get(t, 0) + 1
    if not pool.can_take(req_init):
        return None

    decl_tile136 = pool.take(decl_t34_chosen)
    assert decl_tile136 is not None
    hand136: List[int] = []
    for t in wait_tiles_in_hand:
        tid = pool.take(t)
        assert tid is not None
        hand136.append(tid)

    # 残りの完成面子と雀頭を構築（待ち牌自体は手牌に混ぜない）
    for w in expected_waits34:
        forbidden_in_riichi_hand.add(w)
    # 宣言牌も壁予約に干渉しないようにしておく
    rest_tiles = _build_complete_mentsu_and_pair(
        pool=pool,
        rng=rng,
        forbidden_tiles34=forbidden_in_riichi_hand,
        need_mentsu=need_mentsu,
        need_pair=need_pair,
    )
    if rest_tiles is None:
        return None
    hand136.extend(rest_tiles)
    hand136.sort()

    # 厳密検証: 13枚テンパイかつ待ちが期待と完全一致すること
    actual_waits = _extract_wait_tiles34(hand136)
    if actual_waits != sorted(expected_waits34):
        return None

    return {
        "riichi_hand136": hand136,
        "declaration_tile136": decl_tile136,
        "actual_waits34": actual_waits,
        "wait_category": wait_category,
        "reserved_wall_tiles34": reserved_wall_tiles34,
        "adv_spec": adv_spec,
    }


def _try_generate_once(
    difficulty: str,
    wait_type: str,
    rng: random.Random,
) -> Optional[RiichiReadingProblem]:
    pool = TilePool(rng)

    if wait_type == "mixed":
        if difficulty == "advanced":
            wait_category = rng.choices(
                ["ryanmen", "kanchan", "penchan", "shanpon"],
                weights=[0.50, 0.22, 0.10, 0.18],
            )[0]
        else:
            wait_category = rng.choices(
                ["ryanmen", "kanchan", "penchan", "shanpon"],
                weights=[0.52, 0.20, 0.12, 0.16],
            )[0]
    elif wait_type == "gukei":
        wait_category = rng.choice(["kanchan", "penchan", "shanpon"])
    elif wait_type in ("ryanmen", "kanchan", "penchan", "shanpon"):
        wait_category = wait_type
    else:
        wait_category = "ryanmen"

    # ------------------------------------------------------------------
    # 1. リーチ者の手牌13枚＋宣言牌 X を逆算確定
    # ------------------------------------------------------------------
    core = _construct_riichi_hand_and_declaration(pool, rng, wait_category, difficulty)
    if core is None:
        return None

    riichi_hand136: List[int] = core["riichi_hand136"]
    decl_tile136: int = core["declaration_tile136"]
    decl_t34: int = decl_tile136 // 4
    actual_waits34: List[int] = core["actual_waits34"]
    actual_wait_set: Set[int] = set(actual_waits34)
    adv_spec: Optional[Dict] = core["adv_spec"]

    riichi_hand_counts = tiles136_to_counts34(riichi_hand136)

    # リーチ者の実際の待ちが両面筋に該当する場合、その筋を特定
    actual_wait_suji_labels: Set[str] = set()
    if wait_category == "ryanmen":
        for s in ALL_SUJI_DEFS:
            if {s.low_tile34, s.high_tile34} == actual_wait_set:
                actual_wait_suji_labels.add(s.label)

    # ------------------------------------------------------------------
    # 2. 基本卓設定（席・局・本場・供託・持ち点・巡目・ドラ表示牌）
    # ------------------------------------------------------------------
    round_wind = rng.choice([0, 1])  # 東場 or 南場
    round_number = rng.randint(1, 4)
    seat_wind = rng.randint(0, 3)
    riichi_seat = rng.choice([1, 2, 3])
    riichi_turn = rng.randint(8, 10)
    current_turn = riichi_turn

    is_opening = (round_wind == 0 and round_number == 1)
    honba = 0 if is_opening else rng.choices([0, 1, 2], weights=[0.55, 0.32, 0.13])[0]
    carry_sticks = 0 if is_opening else rng.choices([0, 1], weights=[0.75, 0.25])[0]
    riichi_sticks = 1 + carry_sticks  # リーチ者分の1本 + 前局持ち越し

    # 4人の持ち点を合計 100,000 - riichi_sticks * 1000 点に整合させて生成
    scores = [25000, 25000, 25000, 25000]
    if not is_opening:
        # リアルな点棒移動を数回シミュレート（1000点〜8000点幅）
        spread = 3 if round_wind == 0 else 5
        for _ in range(spread):
            winner = rng.randint(0, 3)
            loser = rng.choice([s for s in range(4) if s != winner])
            delta = rng.choice([1000, 1300, 2000, 2600, 3900, 5200, 8000])
            if scores[loser] - delta >= 6000:
                scores[winner] += delta
                scores[loser] -= delta
    # 持ち越し供託分を適当なプレイヤーから差し引き、今局リーチ者から1000点差し引く
    for _ in range(carry_sticks):
        payer = rng.choice([s for s in range(4) if scores[s] >= 5000])
        scores[payer] -= 1000
    scores[riichi_seat] -= 1000

    # ドラ表示牌（リーチ者待ちや宣言牌周辺と干渉しない牌を優先）
    decl_around_set: Set[int] = set()
    if decl_t34 < 27:
        sb = (decl_t34 // 9) * 9
        dn = (decl_t34 % 9) + 1
        for off in (-2, -1, 1, 2):
            if 1 <= dn + off <= 9:
                decl_around_set.add(sb + (dn + off - 1))

    dora_candidates = [
        t34 for t34 in range(34)
        if pool.remaining(t34) >= 1
        and t34 not in actual_wait_set
        and t34 not in decl_around_set
        and t34 not in core["reserved_wall_tiles34"]
    ]
    if not dora_candidates:
        return None
    dora_ind136 = pool.take(rng.choice(dora_candidates))
    assert dora_ind136 is not None
    dora_t34 = get_dora_tile34(dora_ind136 // 4)
    riichi_wind = (seat_wind + riichi_seat) % 4

    # リーチ者河の禁止牌（フリテンになる待ち牌＋上級時のトラップ筋両端）
    riichi_river_forbidden: Set[int] = set(actual_wait_set)
    if adv_spec is not None:
        riichi_river_forbidden |= adv_spec["trap_end_tiles34"]

    # ------------------------------------------------------------------
    # 3. 消去法が機能する要素を計画し、各領域（4家河・自家手牌）へ配分
    # ------------------------------------------------------------------
    # 各席の捨て牌スロットと自家手牌スロット
    user_hand_target_len = rng.choice([13, 14])
    user_hand136: List[int] = []
    riichi_early_pool: List[int] = []   # 1〜4巡目用
    riichi_mid_pool: List[int] = []     # 5〜(riichi_turn-1)巡目用
    other_rivers_pool: Dict[int, List[int]] = {s: [] for s in range(4) if s != riichi_seat}
    other_seats = [s for s in range(4) if s != riichi_seat]

    # 見え枚数トラッカー（ドラ表示＋これから置く4家河＋自家手牌）
    visible_counts = [0] * 34
    visible_counts[dora_ind136 // 4] += 1

    def add_to_visible_slot(tile136: int, allow_user_hand: bool = True, allow_riichi_mid: bool = False) -> None:
        t34 = tile136 // 4
        visible_counts[t34] += 1
        choices = list(other_seats)
        if allow_user_hand and len(user_hand136) < user_hand_target_len - 2:
            choices.append(-1)  # -1 = 自家手牌
        if allow_riichi_mid and t34 not in riichi_river_forbidden and len(riichi_mid_pool) < (riichi_turn - 5):
            choices.append(riichi_seat)
        dest = rng.choice(choices)
        if dest == -1:
            user_hand136.append(tile136)
        elif dest == riichi_seat:
            riichi_mid_pool.append(tile136)
        else:
            other_rivers_pool[dest].append(tile136)

    # 3-A. 早切り牌の配置（リーチ者の1〜4巡目に外側数牌 3,4,6,7）
    early_discard_candidates: List[int] = []
    if adv_spec is not None:
        e34 = adv_spec["early_t34"]
        if e34 not in riichi_river_forbidden and pool.remaining(e34) >= 1:
            tid = pool.take(e34)
            assert tid is not None
            riichi_early_pool.append(tid)
            visible_counts[e34] += 1
    else:
        # 両面待ちなら待ち筋が「反対側の濃い側」になるような早切りを優先
        if wait_category == "ryanmen":
            w_suit = actual_waits34[0] // 9
            low_n = (actual_waits34[0] % 9) + 1
            if low_n in (5, 6):  # 5-8 or 6-9待ち -> 4 or 3 早切りが完璧！
                early_discard_candidates = [_make_tile34(w_suit, 4), _make_tile34(w_suit, 3)]
            elif low_n in (1, 2):  # 1-4 or 2-5待ち -> 6 or 7 早切りが完璧！
                early_discard_candidates = [_make_tile34(w_suit, 6), _make_tile34(w_suit, 7)]
        # 他スートからも候補を追加
        for s_idx in range(3):
            for num in (4, 6, 3, 7):
                t34 = _make_tile34(s_idx, num)
                if t34 not in riichi_river_forbidden and t34 not in early_discard_candidates:
                    early_discard_candidates.append(t34)

        for e34 in early_discard_candidates:
            # リーチ者の実際の待ち筋を早切りで薄くしてしまわないか確認
            if wait_category == "ryanmen":
                s_idx = e34 // 9
                n = (e34 % 9) + 1
                weak_lbls = (
                    {f"1-4{SUIT_KEYS[s_idx]}", f"2-5{SUIT_KEYS[s_idx]}"}
                    if n in (3, 4)
                    else {f"5-8{SUIT_KEYS[s_idx]}", f"6-9{SUIT_KEYS[s_idx]}"}
                )
                if weak_lbls & actual_wait_suji_labels:
                    continue
            if pool.remaining(e34) >= 1 and e34 not in riichi_river_forbidden:
                tid = pool.take(e34)
                assert tid is not None
                riichi_early_pool.append(tid)
                visible_counts[e34] += 1
                break

    if not riichi_early_pool:
        return None

    # 3-B. 壁（ノーチャンス：4枚見えの数牌 3〜7）を 1〜2 種類構築
    chosen_walls: List[int] = []
    if adv_spec is not None:
        w_adv = adv_spec["wall_t34"]
        if riichi_hand_counts[w_adv] == 0 and (visible_counts[w_adv] + pool.remaining(w_adv)) == 4:
            chosen_walls.append(w_adv)
        else:
            return None

    # 追加の壁候補（数牌3〜7で、リーチ者手牌に0枚・待ち牌でない・両面待ちターツを構成しない牌）
    wall_target_count = rng.choice([1, 2]) if difficulty == "standard" else rng.choice([1, 2])
    wall_cands = []
    for s_idx in range(3):
        for n in range(3, 8):
            t34 = _make_tile34(s_idx, n)
            if t34 in chosen_walls or t34 in actual_wait_set:
                continue
            if riichi_hand_counts[t34] > 0:
                continue
            if visible_counts[t34] + pool.remaining(t34) < 4:
                continue
            # リーチ者の実際の待ち両面筋を壁で殺さない
            kills_actual = any(
                (t34 in s.taatsu_tiles34) and (s.label in actual_wait_suji_labels)
                for s in ALL_SUJI_DEFS
            )
            if kills_actual:
                continue
            wall_cands.append(t34)

    rng.shuffle(wall_cands)
    for w34 in wall_cands:
        if len(chosen_walls) >= wall_target_count:
            break
        # 同じスートに壁が固まりすぎないようにする
        if any((w34 // 9) == (cw // 9) for cw in chosen_walls):
            continue
        chosen_walls.append(w34)

    if not chosen_walls:
        return None

    for w34 in chosen_walls:
        need = 4 - visible_counts[w34]
        ids = pool.take_many(w34, need)
        if ids is None:
            return None
        # 4枚のうち1〜2枚は自分の手牌に、残りは他家河（＋条件許せばリーチ者河）へ分散
        for idx, tid in enumerate(ids):
            if idx == 0 and len(user_hand136) < user_hand_target_len - 3:
                user_hand136.append(tid)
                visible_counts[w34] += 1
            else:
                add_to_visible_slot(
                    tid,
                    allow_user_hand=(idx == 1),
                    allow_riichi_mid=(w34 not in riichi_river_forbidden and idx == len(ids) - 1 and rng.random() < 0.35),
                )

    # 3-C. 愚形フィルタリング（宣言牌 X の周辺 X±1, X±2 のうち非待ち牌を2枚見えに配置）
    if decl_t34 < 27:
        gukei_filter_cands = [
            t34 for t34 in sorted(decl_around_set)
            if t34 not in actual_wait_set and t34 not in chosen_walls
        ]
        rng.shuffle(gukei_filter_cands)
        # 1〜3種類を「ちょうど2枚見え（すでに2枚以上ならそのまま）」にする
        filtered_made = 0
        target_filter_kinds = min(len(gukei_filter_cands), rng.choice([2, 3]))
        for t34 in gukei_filter_cands:
            if filtered_made >= target_filter_kinds:
                break
            if visible_counts[t34] >= 2:
                filtered_made += 1
                continue
            need = 2 - visible_counts[t34]
            if pool.remaining(t34) >= need:
                ids = pool.take_many(t34, need)
                assert ids is not None
                for tid in ids:
                    add_to_visible_slot(tid, allow_user_hand=True, allow_riichi_mid=False)
                filtered_made += 1

    # 3-D. 現物消去（リーチ者の河を埋めて、不要な両面筋を効率的に消去）
    # リーチ者の河の目標枚数 = riichi_turn - 1 (宣言牌1枚を最後に足す)
    riichi_non_decl_target = riichi_turn - 1
    riichi_early_target = min(4, riichi_non_decl_target)
    riichi_forced_early = list(riichi_early_pool)  # 1〜4巡目に確実に置く早切り牌

    # まず1〜4巡目の残りを、オタ風 → 1/9端牌 → 役牌 → 2/8（非ドラ優先）でリアルに埋める
    early_filler_cands = [
        t34 for t34 in range(34)
        if t34 not in riichi_river_forbidden
        and t34 != dora_t34
        and (t34 >= 27 or ((t34 % 9) + 1) in (1, 2, 8, 9))
    ]
    # 現実の麻雀の序盤整理順（オタ風→1/9→役牌→2/8）で重み付きソート
    early_filler_cands.sort(
        key=lambda t34: (
            _tile_natural_discard_tier(t34 * 4 + 1, round_wind, riichi_wind, dora_t34)[0],
            rng.random(),
        )
    )
    for t34 in early_filler_cands:
        if len(riichi_early_pool) >= riichi_early_target:
            break
        if pool.remaining(t34) >= 1 and visible_counts[t34] < 3:
            tid = pool.take(t34)
            assert tid is not None
            riichi_early_pool.append(tid)
            visible_counts[t34] += 1

    # 中盤（5巡目〜宣言前）: 残っている不要な両面筋を現物でしっかり消す
    # 現時点で残っている「正解待ちでない＆上級トラップでない」筋を優先的に消せる数牌を選ぶ
    already_riichi_34 = {tid // 4 for tid in riichi_early_pool + riichi_mid_pool} | {decl_t34}
    wall_set = set(chosen_walls)

    while len(riichi_early_pool) + len(riichi_mid_pool) < riichi_non_decl_target:
        # まだ消えていない不要筋を数える
        scored_tiles: List[Tuple[int, int, int]] = []
        for t34 in range(27):
            if t34 in riichi_river_forbidden or t34 in already_riichi_34:
                continue
            if pool.remaining(t34) < 1:
                continue
            # 偶然4枚見えになって意図しない壁や愚形待ち殺しになるのを避ける
            if visible_counts[t34] >= 3:
                continue
            # この牌を切ると何本の「不要筋」を新たに消せるか
            kills = 0
            kills_protected = False
            for s in ALL_SUJI_DEFS:
                if t34 in (s.low_tile34, s.high_tile34):
                    if s.label in actual_wait_suji_labels:
                        kills_protected = True
                        break
                    if adv_spec is not None and (s.low_tile34 in adv_spec["trap_end_tiles34"] and s.high_tile34 in adv_spec["trap_end_tiles34"]):
                        kills_protected = True
                        break
                    already_killed = (
                        s.low_tile34 in already_riichi_34
                        or s.high_tile34 in already_riichi_34
                        or s.taatsu_tiles34[0] in wall_set
                        or s.taatsu_tiles34[1] in wall_set
                    )
                    if not already_killed:
                        kills += 1
            if kills_protected:
                continue
            if kills > 0:
                # ドラ牌は極力切り候補の優先度を下げる
                dora_pen = 1 if t34 == dora_t34 else 0
                scored_tiles.append((dora_pen, -kills, t34))

        if scored_tiles:
            scored_tiles.sort(key=lambda x: (x[0], x[1], rng.random()))
            # 上位候補から選択して適度にバリエーションを出す
            top_k = scored_tiles[: min(4, len(scored_tiles))]
            _, _, pick_t34 = rng.choice(top_k)
        else:
            # すでに十分筋が消えていれば非ドラの字牌や端牌・安全牌を切る
            fallback = [
                t34 for t34 in range(34)
                if t34 not in riichi_river_forbidden
                and t34 != dora_t34
                and pool.remaining(t34) >= 1
                and visible_counts[t34] < 3
            ]
            if not fallback:
                fallback = [
                    t34 for t34 in range(34)
                    if t34 not in riichi_river_forbidden
                    and pool.remaining(t34) >= 1
                    and visible_counts[t34] < 3
                ]
            if not fallback:
                return None
            pick_t34 = rng.choice(fallback)

        tid = pool.take(pick_t34)
        assert tid is not None
        riichi_mid_pool.append(tid)
        already_riichi_34.add(pick_t34)
        visible_counts[pick_t34] += 1

    # 3-E. 自家手牌と他家河の残りスロットを充填（制約を守りつつ）
    def can_safely_expose(t34: int) -> bool:
        if pool.remaining(t34) < 1:
            return False
        # リーチ者の実際の待ち牌は、愚形フィルタで除外されないよう見え枚数上限を1枚に抑える
        if t34 in actual_wait_set and visible_counts[t34] >= 1:
            return False
        # 意図しない4枚見え（壁）を作らない（壁は chosen_walls のみ）
        if t34 not in wall_set and visible_counts[t34] >= 3:
            return False
        # リーチ者の両面待ちターツを構成する牌は3枚以下にする（4枚見え禁止は上で担保）
        return True

    # 自家手牌を13〜14枚まで補充
    fill_order = list(range(34))
    rng.shuffle(fill_order)
    # 数牌が多めになるよう重み付け
    while len(user_hand136) < user_hand_target_len:
        cands = [t34 for t34 in range(34) if can_safely_expose(t34)]
        if not cands:
            return None
        num_cands = [t for t in cands if t < 27]
        pick = rng.choice(num_cands) if (num_cands and rng.random() < 0.85) else rng.choice(cands)
        tid = pool.take(pick)
        assert tid is not None
        user_hand136.append(tid)
        visible_counts[pick] += 1
    user_hand136.sort()

    # 他家・自家の河を自然な巡目枚数まで補充（序盤用の非ドラ字牌・端牌を3〜4枚確保）
    for seat in other_seats:
        target_len = riichi_turn if seat < riichi_seat else max(riichi_turn - 1, 7)
        seat_w = (seat_wind + seat) % 4
        desired_early_tiles = rng.choice([3, 4])
        while len(other_rivers_pool[seat]) < target_len:
            cands = [t34 for t34 in range(34) if can_safely_expose(t34)]
            if not cands:
                return None
            # 現在この河に入っている序盤向け牌（Tier 0〜3）の枚数
            cur_early_cnt = sum(
                1 for tid in other_rivers_pool[seat]
                if _tile_natural_discard_tier(tid, round_wind, seat_w, dora_t34)[0] <= 3
            )
            if cur_early_cnt < desired_early_tiles:
                early_pref = [
                    t for t in cands
                    if t != dora_t34 and (t >= 27 or ((t % 9) + 1) in (1, 2, 8, 9))
                ]
                pick = rng.choice(early_pref) if (early_pref and rng.random() < 0.88) else rng.choice(cands)
            else:
                non_dora = [t for t in cands if t != dora_t34]
                pick = rng.choice(non_dora) if (non_dora and rng.random() < 0.92) else rng.choice(cands)
            tid = pool.take(pick)
            assert tid is not None
            other_rivers_pool[seat].append(tid)
            visible_counts[pick] += 1

    # ------------------------------------------------------------------
    # 4. PlayerRiver の組み立て（現実の麻雀に沿った自然な切り順＆手出し/ツモ切り）
    # ------------------------------------------------------------------
    riichi_all_non_decl = list(riichi_early_pool) + list(riichi_mid_pool)
    riichi_discards = build_realistic_discards(
        tiles136=riichi_all_non_decl,
        round_wind=round_wind,
        player_wind=riichi_wind,
        dora_tile34=dora_t34,
        rng=rng,
        early_forced_tiles136=riichi_forced_early,
        declaration_tile136=decl_tile136,
    )

    players: List[PlayerRiver] = []
    for seat in range(4):
        wind = (seat_wind + seat) % 4
        if seat == riichi_seat:
            players.append(
                PlayerRiver(
                    seat=seat,
                    name=f"{PLAYER_NAMES[seat]}（リーチ）",
                    wind=wind,
                    score=scores[seat],
                    is_riichi=True,
                    riichi_turn=len(riichi_discards),
                    discards=riichi_discards,
                )
            )
        else:
            discards = build_realistic_discards(
                tiles136=other_rivers_pool[seat],
                round_wind=round_wind,
                player_wind=wind,
                dora_tile34=dora_t34,
                rng=rng,
                early_forced_tiles136=None,
                declaration_tile136=None,
            )
            players.append(
                PlayerRiver(
                    seat=seat,
                    name=PLAYER_NAMES[seat],
                    wind=wind,
                    score=scores[seat],
                    is_riichi=False,
                    riichi_turn=None,
                    discards=discards,
                )
            )

    # ------------------------------------------------------------------
    # 5. 厳密自己検証（枚数整合性・非フリテン・推論ロジック成立）
    # ------------------------------------------------------------------
    all_used_ids: List[int] = list(riichi_hand136) + list(user_hand136) + [dora_ind136]
    for p in players:
        all_used_ids.extend(d.tile136 for d in p.discards)
    if len(all_used_ids) != len(set(all_used_ids)):
        return None

    riichi_genbutsu_set = {d.tile34 for d in players[riichi_seat].discards}
    if any(w in riichi_genbutsu_set for w in actual_waits34):
        return None

    analysis = analyze_riichi_board(
        players=players,
        riichi_seat=riichi_seat,
        user_hand136=user_hand136,
        dora_indicator136=dora_ind136,
        declaration_tile136=decl_tile136,
    )

    # 実際の待ちがすべて模範解答（本命筋＋警戒すべき愚形候補）に含まれていること
    expected_set = set(analysis.expected_target_tiles34)
    if not actual_wait_set.issubset(expected_set):
        return None

    # 消去法が機能していることの品質基準チェック
    has_3to7_wall = any(3 <= ((w % 9) + 1) <= 7 for w in analysis.step1.wall_tiles34)
    if not has_3to7_wall:
        return None
    if not analysis.step1.early_discards:
        return None
    if not any(a.status in ("filtered_2plus", "wall_4") for a in analysis.step2.around_tiles):
        return None
    if difficulty == "advanced" and not analysis.step3.has_contradiction:
        return None

    # 模範解答が綺麗に絞り込まれていること（2〜8種類、多すぎる問題は除外）
    if not (2 <= len(analysis.expected_target_tiles34) <= 8):
        return None

    return RiichiReadingProblem(
        problem_id=f"rr_{uuid.uuid4().hex[:10]}",
        difficulty=difficulty,
        wait_category=wait_category,
        round_wind=round_wind,
        round_number=round_number,
        honba=honba,
        riichi_sticks=riichi_sticks,
        seat_wind=seat_wind,
        turn=current_turn,
        dora_indicator136=dora_ind136,
        user_hand136=user_hand136,
        riichi_seat=riichi_seat,
        players=players,
        riichi_hand136=riichi_hand136,
        declaration_tile136=decl_tile136,
        actual_waits34=actual_waits34,
        analysis=analysis,
    )


def generate_riichi_reading_problem(
    difficulty: str = "standard",
    wait_type: str = "mixed",
    seed: Optional[int] = None,
    max_attempts: int = 160,
) -> RiichiReadingProblem:
    """
    逆算生成アルゴリズムにより、矛盾のないリーチ待ち読みトレーニング問題を生成する。

    Args:
        difficulty: "standard" | "advanced" (上級は宣言牌隣接4枚見え＋過去打牌の矛盾パターン必須)
        wait_type: "mixed" | "ryanmen" | "gukei" | "kanchan" | "penchan" | "shanpon"
        seed: 再現用シード（テスト用）
        max_attempts: 最大リトライ回数
    """
    diff = "advanced" if difficulty == "advanced" else "standard"
    rng = random.Random(seed)

    for _ in range(max_attempts):
        prob = _try_generate_once(difficulty=diff, wait_type=wait_type, rng=rng)
        if prob is not None:
            return prob

    # フォールバック: 待ち種別を緩和して必ず有効問題を返す
    for _ in range(max_attempts):
        prob = _try_generate_once(difficulty=diff, wait_type="mixed", rng=rng)
        if prob is not None:
            return prob

    raise RuntimeError(
        f"リーチ待ち読み問題の生成に失敗しました (difficulty={diff}, wait_type={wait_type})"
    )
