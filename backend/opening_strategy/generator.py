import random
import uuid
from typing import Dict, List, Optional, Set, Tuple

from backend.opening_strategy.analyzer import (
    analyze_opening_hand,
    build_structured_explanation,
    get_yakuhai_tiles34,
)
from backend.opening_strategy.models import (
    ARCHETYPE_LABELS,
    ArchetypeId,
    EarlyRiverInfo,
    OpeningStrategyProblem,
    RouteId,
    SUIT_KEYS,
    SUIT_NAMES_JA,
)
from backend.tiles import (
    AKA_MAN_ID,
    AKA_PIN_ID,
    AKA_SOU_ID,
    get_dora_tile34,
    tile34_to_ja,
)

AKA_BY_SUIT_IDX = {0: AKA_MAN_ID, 1: AKA_PIN_ID, 2: AKA_SOU_ID}


class _DeckAllocator:
    """手牌・ドラ表示牌・他家河で同一牌(tile136)が絶対に重複しないように管理する割当器"""

    def __init__(self, rng: random.Random) -> None:
        self._rng = rng
        self._used: Set[int] = set()

    def take(self, tile34: int, prefer_aka: bool = False, avoid_aka: bool = False) -> int:
        base = tile34 * 4
        candidates = [base + i for i in range(4) if (base + i) not in self._used]
        if not candidates:
            raise ValueError(f"No remaining copy for tile34={tile34}")
        aka_id = AKA_BY_SUIT_IDX.get(tile34 // 9) if (tile34 < 27 and (tile34 % 9) == 4) else None
        if prefer_aka and aka_id is not None and aka_id in candidates:
            chosen = aka_id
        elif avoid_aka and aka_id is not None:
            non_aka = [c for c in candidates if c != aka_id]
            chosen = self._rng.choice(non_aka) if non_aka else candidates[0]
        else:
            chosen = self._rng.choice(candidates)
        self._used.add(chosen)
        return chosen

    def remaining_count(self, tile34: int) -> int:
        base = tile34 * 4
        return sum(1 for i in range(4) if (base + i) not in self._used)


def _suit_tile(suit_idx: int, num_1_to_9: int) -> int:
    return suit_idx * 9 + (num_1_to_9 - 1)


def _pick_winds_and_round(rng: random.Random) -> Tuple[int, int, str]:
    """場風(0:東/1:南)、自風(0..3)、局ラベル(例: 東2局)を返す"""
    round_wind = rng.choice([0, 0, 0, 1])
    kyoku = rng.randint(1, 4)
    seat_wind = rng.randint(0, 3)
    round_label = f"{'東' if round_wind == 0 else '南'}{kyoku}局"
    return round_wind, seat_wind, round_label


def _honor_roles(round_wind: int, seat_wind: int, rng: random.Random) -> Tuple[List[int], List[int]]:
    """(役牌リスト, オタ風リスト) をシャッフルして返す"""
    yakuhai = get_yakuhai_tiles34(round_wind, seat_wind)
    otakaze = [z for z in (27, 28, 29, 30) if z not in yakuhai]
    rng.shuffle(yakuhai)
    rng.shuffle(otakaze)
    return yakuhai, otakaze


def _indicator_for_dora(dora_t34: int) -> int:
    """指定のドラ牌になるドラ表示牌 tile34 を逆算"""
    if dora_t34 < 27:
        s = dora_t34 // 9
        n = dora_t34 % 9
        return s * 9 + ((n - 1) % 9)
    if dora_t34 < 31:
        return 27 + ((dora_t34 - 27 - 1) % 4)
    return 31 + ((dora_t34 - 31 - 1) % 3)


def _pick_neutral_dora_indicator(
    alloc: _DeckAllocator,
    hand_tiles34: Set[int],
    rng: random.Random,
    avoid_suits: Optional[Set[int]] = None,
) -> int:
    """手牌にドラが乗らない中立なドラ表示牌を割り当てる"""
    cands = []
    for ind in range(34):
        dora = get_dora_tile34(ind)
        if dora in hand_tiles34:
            continue
        if avoid_suits and dora < 27 and (dora // 9) in avoid_suits:
            continue
        if alloc.remaining_count(ind) > 0:
            cands.append(ind)
    if not cands:
        cands = [ind for ind in range(34) if alloc.remaining_count(ind) > 0]
    return alloc.take(rng.choice(cands), avoid_aka=True)


def _build_light_opponent_rivers(
    alloc: _DeckAllocator,
    turn: int,
    seat_wind: int,
    rng: random.Random,
    forced_discards: Optional[Dict[int, List[int]]] = None,
    forced_notes: Optional[Dict[int, str]] = None,
    avoid_tiles34: Optional[Set[int]] = None,
) -> List[EarlyRiverInfo]:
    """
    1〜2巡目程度の自然な他家の河を生成する（配牌0巡目の場合は空の河も許可）。
    """
    forced_discards = forced_discards or {}
    forced_notes = forced_notes or {}
    avoid = set(avoid_tiles34 or set())

    seat_names = {1: "下家", 2: "対家", 3: "上家"}
    # 序盤に切りやすい牌（字牌・19牌）のプール
    early_pool = [27, 28, 29, 30, 0, 8, 9, 17, 18, 26, 31, 32, 33]
    rivers: List[EarlyRiverInfo] = []

    for seat in (1, 2, 3):
        s_wind = (seat_wind + seat) % 4
        discards: List[int] = []
        for t34 in forced_discards.get(seat, []):
            if alloc.remaining_count(t34) > 0:
                discards.append(alloc.take(t34, avoid_aka=True))
        target_len = max(len(discards), min(2, turn))
        while len(discards) < target_len:
            opts = [t for t in early_pool if t not in avoid and alloc.remaining_count(t) > 0]
            if not opts:
                opts = [t for t in range(34) if alloc.remaining_count(t) > 0]
            chosen = rng.choice(opts)
            discards.append(alloc.take(chosen, avoid_aka=True))
            avoid.add(chosen)
        rivers.append(
            EarlyRiverInfo(
                seat=seat,
                name=seat_names[seat],
                wind=s_wind,
                discards=discards,
                note=forced_notes.get(seat, ""),
            )
        )
    return rivers


def _generate_pattern_a(rng: random.Random) -> OpeningStrategyProblem:
    """
    パターンA：良形・高打点（正解：メンゼン・リーチ）
    - A1: 1色が8〜9枚と多く「一見ホンイツに見えるが、一盃口・赤ドラ・表ドラ＋良形で染めると損」
    - A2: 3色バランス良形＋ドラ2枚以上の高速勝負手
    """
    alloc = _DeckAllocator(rng)
    round_wind, seat_wind, round_label = _pick_winds_and_round(rng)
    yakuhai, otakaze = _honor_roles(round_wind, seat_wind, rng)

    suits = [0, 1, 2]
    rng.shuffle(suits)
    s_main, s_sub1, s_sub2 = suits
    sub_pattern = rng.choice(["a_rich_suit_trap", "a_rich_suit_trap", "a_fast_high_value"])

    hand136: List[int] = []
    if sub_pattern == "a_rich_suit_trap":
        # 主色9枚(一盃口種+両面+完成順子、例: 234m + 345m + 56m + 7m 的な良形 or 223344m + 67m)
        # ＋副色良形両面(例: 45p 赤5) ＋副色雀頭(例: 77p) ＋孤立オタ風(正解第一打)
        variant = rng.choice([0, 1])
        if variant == 0:
            # 主色8枚: 234 + 345(赤5) + 67 (完成順子2 + 両面1)
            # 副色1 5枚: 45(赤5) + 77 (両面1 + 雀頭1) + オタ風1枚 = 14枚
            main_nums = [2, 3, 4, 3, 4, 5, 6, 7]
            sub1_nums = [4, 5, 7, 7]
            # 12 + 1 = 13 -> 主色に1枚足して9枚(例: 234 + 345 + 678? いや 234 + 345 + 67 + 8 だと3面子)
            # ちょうど14枚: 主色9枚(234 + 345 + 67 + 2 -> 雀頭付き) は強すぎるので、
            # 主色8枚(234 + 456 + 78) + 副色1 3枚(34 + 66 -> 4枚) + 孤立オタ風1枚 + 副色1の...
            # 正確に14枚設計:
            # 主色8枚: 234 + 345(赤5) + 67 (8枚: 順子2 + 両面1 + 一盃口種)
            # 副色1 5枚: 45(赤5) + 88 + 孤立なし -> 8+4=12 + 孤立オタ風1 + 副色2なし? 13枚になる ->
            # 主色9枚: 223344 + 67 + 8? いや 233445(6枚: 順子+両面+一盃口種) + 67(2枚: 両面) + 9は避け、
            # 主色9枚: 223344(6枚) + 567? -> 3面子完成で1シャンテン!
            # 序盤らしい良形2シャンテン〜1シャンテン:
            # 主色9枚: 234 + 455(赤5) + 67 + 8? -> 234 + 456 + 567(9枚)
            # 最高に美しい「一見ホンイツに見える良形高打点」:
            # 主色8枚: 334455(一盃口完成2面子・赤5) + 67(両面) -> 8枚
            # 副色1 5枚: 34(両面) + 77(雀頭) -> 4枚 -> 合計12枚 + 副色1の5(345完成)だと13枚 ->
            # そうだ! 主色9枚: 33445(5枚: 順子+両面+一盃口種) + 67(2枚: 両面) + 88(2枚: 対子) = 9枚
            # 副色1 4枚: 45(赤5・両面) + 6? いや 456(3枚: 順子) + 孤立オタ風1 + 端牌1 = 14枚!
            for n in [3, 3, 4, 4, 5, 6, 7, 8, 8]:
                hand136.append(alloc.take(_suit_tile(s_main, n), prefer_aka=(n == 5)))
            for n in [4, 5, 6]:
                hand136.append(alloc.take(_suit_tile(s_sub1, n), prefer_aka=(n == 5)))
            # 残り2枚: 副色2の良形ではなく、オタ風1枚＋副色1の隣接牌(例:3)で14枚!
            # 副色1を 3456 (4枚: 順子+両面伸び) にすると 9 + 4 + オタ風1 = 14枚!!
            hand136.append(alloc.take(_suit_tile(s_sub1, 3), avoid_aka=True))
            discard_t34 = otakaze[0]
            hand136.append(alloc.take(discard_t34))
            dora_target = _suit_tile(s_main, 6)
        else:
            # 主色8枚: 234 + 567(赤5) + 78 (順子2 + 両面1)
            # 副色1 5枚: 45(赤5・両面) + 345? -> 45(両面) + 77(雀頭) + 8?
            # 8 + 2(両面:45) + 2(雀頭:22) + 1(副色1の6 -> 456順子) + 1(オタ風) = 14枚
            for n in [2, 3, 4, 5, 6, 7, 7, 8]:
                hand136.append(alloc.take(_suit_tile(s_main, n), prefer_aka=(n == 5)))
            for n in [4, 5, 2, 2]:
                hand136.append(alloc.take(_suit_tile(s_sub1, n), prefer_aka=(n == 5)))
            # 主色2枚追加ではなく副色2の両面(34)は枚数オーバー -> 副色1に 34 + 67(4枚) + 雀頭22は6枚
            # 上のループで 8 + 4 = 12枚。残り2枚 = 副色1の 6 (456完成) + オタ風1枚!
            hand136.append(alloc.take(_suit_tile(s_sub1, 6), avoid_aka=True))
            discard_t34 = otakaze[0]
            hand136.append(alloc.take(discard_t34))
            dora_target = _suit_tile(s_main, 7)

        dora_ind136 = alloc.take(_indicator_for_dora(dora_target), avoid_aka=True)
        correct_discards34 = [discard_t34]
        acceptable_discards34 = []
    else:
        # A2: 3色バランス良形＋高打点(メンゼン先制リーチ)
        # 主色: 345(赤5) + 67 (5枚)
        # 副色1: 234 + 56(赤5) (5枚)
        # 副色2: 44 + 78? -> 5+5+2(雀頭)+1(不要オタ風)+1(不要端牌9) = 14枚
        for n in [3, 4, 5, 6, 7]:
            hand136.append(alloc.take(_suit_tile(s_main, n), prefer_aka=(n == 5)))
        for n in [2, 3, 4, 5, 6]:
            hand136.append(alloc.take(_suit_tile(s_sub1, n), prefer_aka=(n == 5)))
        for n in [4, 4]:
            hand136.append(alloc.take(_suit_tile(s_sub2, n), avoid_aka=True))
        discard_t34 = otakaze[0]
        second_trash = _suit_tile(s_sub2, 9)
        hand136.append(alloc.take(discard_t34))
        hand136.append(alloc.take(second_trash))
        dora_ind136 = alloc.take(_indicator_for_dora(_suit_tile(s_main, 6)), avoid_aka=True)
        correct_discards34 = [discard_t34]
        acceptable_discards34 = [second_trash]

    hand136.sort()
    turn = rng.choice([0, 1, 2])
    rivers = _build_light_opponent_rivers(
        alloc, turn=turn, seat_wind=seat_wind, rng=rng,
        avoid_tiles34={t // 4 for t in hand136},
    )
    primary_discard136 = next(t for t in hand136 if (t // 4) == correct_discards34[0])
    analysis = analyze_opening_hand(hand136, dora_ind136, round_wind=round_wind, seat_wind=seat_wind)
    explanation = build_structured_explanation(
        archetype="A",
        sub_pattern=sub_pattern,
        correct_route="menzen",
        correct_discards34=correct_discards34,
        analysis=analysis,
        opponent_rivers=rivers,
    )
    return OpeningStrategyProblem(
        problem_id=uuid.uuid4().hex[:12],
        archetype="A",
        archetype_label=ARCHETYPE_LABELS["A"],
        sub_pattern=sub_pattern,
        round_label=round_label,
        round_wind=round_wind,
        seat_wind=seat_wind,
        turn=turn,
        dora_indicator136=dora_ind136,
        hand136=hand136,
        opponent_rivers=rivers,
        correct_route="menzen",
        acceptable_routes=["menzen"],
        correct_discards34=correct_discards34,
        acceptable_discards34=acceptable_discards34,
        primary_discard136=primary_discard136,
        analysis=analysis,
        explanation=explanation,
    )


def _generate_pattern_b(rng: random.Random) -> OpeningStrategyProblem:
    """
    パターンB：悪形・リーチのみ（正解：ホンイツ / チートイツ）
    - 両面ターツほぼ0、打点も安い（ドラ0・赤0）
    - 1色の数牌(4〜6枚)＋役牌・オタ風の孤立牌/対子
    - 正解第一打は孤立役牌ではなく「他色のバラ牌(2・4・6など)」
    """
    alloc = _DeckAllocator(rng)
    round_wind, seat_wind, round_label = _pick_winds_and_round(rng)
    yakuhai, otakaze = _honor_roles(round_wind, seat_wind, rng)

    suits = [0, 1, 2]
    rng.shuffle(suits)
    s_main, s_sub1, s_sub2 = suits
    sub_pattern = rng.choice(["b_honitsu_bad_shape", "b_honitsu_bad_shape", "b_chiitoitsu_pairs"])

    hand136: List[int] = []
    if sub_pattern == "b_honitsu_bad_shape":
        # 主色6枚（愚形のみ: 12 + 46 + 89 など、両面0）
        # ＋役牌対子1組(2枚) ＋孤立役牌2枚(2枚) ＋オタ風1枚(1枚) -> 主色+字牌=11枚 or 10枚
        # ＋他色バラ牌3枚 (副色1の 2, 6 + 副色2の 4 など孤立中張バラ牌)
        main_shapes = rng.choice([
            [1, 2, 4, 6, 8, 9],
            [1, 3, 5, 7, 9, 9],
            [1, 2, 5, 7, 8, 9],
            [1, 3, 6, 8, 9, 9],
        ])
        for n in main_shapes:
            hand136.append(alloc.take(_suit_tile(s_main, n), avoid_aka=True))
        # 役牌対子1組 + 孤立役牌2枚 + オタ風1枚 = 5枚 (合計11枚)
        y_pair = yakuhai[0]
        y_iso1 = yakuhai[1]
        y_iso2 = yakuhai[2]
        for _ in range(2):
            hand136.append(alloc.take(y_pair))
        hand136.append(alloc.take(y_iso1))
        hand136.append(alloc.take(y_iso2))
        hand136.append(alloc.take(otakaze[0]))

        # 他色の孤立バラ牌3枚 (2, 4, 6 から選択・ターツを作らないよう離す)
        off_tiles = [
            _suit_tile(s_sub1, rng.choice([2, 4])),
            _suit_tile(s_sub1, rng.choice([7, 8])),
            _suit_tile(s_sub2, rng.choice([4, 6])),
        ]
        for t34 in off_tiles:
            hand136.append(alloc.take(t34, avoid_aka=True))

        correct_route: RouteId = "honitsu"
        acceptable_routes: List[RouteId] = ["honitsu"]
        correct_discards34 = sorted(set(off_tiles))
        acceptable_discards34 = []
        primary_t34 = off_tiles[2]  # 孤立している1色単独のバラ牌 (例: 4s/6s) を代表に
    else:
        # B2: チートイツ本線（対子4組＋孤立役牌2枚＋他色バラ牌4枚ではなく、対子4組＋主色孤立2＋孤立役牌2＋他色バラ2）
        # 両面0・カンチャンなし・対子4組（七対子2シャンテン）＋孤立役牌を残して他色バラ牌(2/4/6)切り！
        # 対子4組 (8枚): 主色11, 主色99, 役牌対子, 副色1の22(or 88)
        for n in [1, 1, 9, 9]:
            hand136.append(alloc.take(_suit_tile(s_main, n), avoid_aka=True))
        for _ in range(2):
            hand136.append(alloc.take(yakuhai[0]))
        sub1_pair_n = rng.choice([2, 8])
        for _ in range(2):
            hand136.append(alloc.take(_suit_tile(s_sub1, sub1_pair_n), avoid_aka=True))
        # 主色の孤立1枚 (例: 5 or 4、対子と離す) + 孤立役牌2枚 + オタ風1枚 = 4枚 (計12枚)
        hand136.append(alloc.take(_suit_tile(s_main, 5), avoid_aka=True))
        hand136.append(alloc.take(yakuhai[1]))
        hand136.append(alloc.take(yakuhai[2]))
        hand136.append(alloc.take(otakaze[0]))
        # 他色バラ牌2枚 (副色2の 4 と 7 などターツを作らない中張孤立牌) = 14枚
        off1 = _suit_tile(s_sub2, 4)
        off2 = _suit_tile(s_sub2, 7)
        hand136.append(alloc.take(off1, avoid_aka=True))
        hand136.append(alloc.take(off2, avoid_aka=True))

        correct_route = "chiitoitsu"
        acceptable_routes = ["chiitoitsu"]
        correct_discards34 = sorted([off1, off2])
        acceptable_discards34 = []
        primary_t34 = off1

    hand136.sort()
    hand_t34_set = {t // 4 for t in hand136}
    dora_ind136 = _pick_neutral_dora_indicator(alloc, hand_t34_set, rng, avoid_suits={s_main})
    turn = rng.choice([1, 2])
    # 役牌が河に出ていない（生牌で価値が高い）ことを示す自然な1〜2巡目の河
    rivers = _build_light_opponent_rivers(
        alloc,
        turn=turn,
        seat_wind=seat_wind,
        rng=rng,
        avoid_tiles34=hand_t34_set | set(yakuhai),
        forced_notes={2: f"役牌（{tile34_to_ja(yakuhai[1])}・{tile34_to_ja(yakuhai[2])}）は場に生牌"},
    )
    primary_discard136 = next(t for t in hand136 if (t // 4) == primary_t34)
    analysis = analyze_opening_hand(hand136, dora_ind136, round_wind=round_wind, seat_wind=seat_wind)
    explanation = build_structured_explanation(
        archetype="B",
        sub_pattern=sub_pattern,
        correct_route=correct_route,
        correct_discards34=correct_discards34,
        analysis=analysis,
        opponent_rivers=rivers,
    )
    return OpeningStrategyProblem(
        problem_id=uuid.uuid4().hex[:12],
        archetype="B",
        archetype_label=ARCHETYPE_LABELS["B"],
        sub_pattern=sub_pattern,
        round_label=round_label,
        round_wind=round_wind,
        seat_wind=seat_wind,
        turn=turn,
        dora_indicator136=dora_ind136,
        hand136=hand136,
        opponent_rivers=rivers,
        correct_route=correct_route,
        acceptable_routes=acceptable_routes,
        correct_discards34=correct_discards34,
        acceptable_discards34=acceptable_discards34,
        primary_discard136=primary_discard136,
        analysis=analysis,
        explanation=explanation,
    )


def _generate_pattern_c(rng: random.Random) -> OpeningStrategyProblem:
    """
    パターンC：一見きれいな罠役（正解：ホンイツ寄せ）
    - C1: チャンタの罠（1-3, 7-9, 1-2 のような苦しい愚形ターツだらけ）
    - C2: 三色同順の罠（全色 1-3 や 7-9 のピンポイント愚形だらけ）
    → 罠役を追わず、字牌を残して他色の愚形数牌から払う
    """
    alloc = _DeckAllocator(rng)
    round_wind, seat_wind, round_label = _pick_winds_and_round(rng)
    yakuhai, otakaze = _honor_roles(round_wind, seat_wind, rng)

    suits = [0, 1, 2]
    rng.shuffle(suits)
    s_main, s_sub1, s_sub2 = suits
    sub_pattern = rng.choice(["c_chanta_trap", "c_sanshoku_trap"])

    hand136: List[int] = []
    if sub_pattern == "c_chanta_trap":
        trap_name = "チャンタ"
        # 主色6枚: 12 + 79 + 99 (ペンチャン+カンチャン+対子)
        # 字牌4枚: 役牌対子1組 + 孤立役牌2枚 (主色+字牌 = 10枚!)
        # 副色1: 13 (カン2の苦しい愚形・2枚)
        # 副色2: 79 (カン8の苦しい愚形・2枚) -> 合計14枚！一見綺麗なチャンタ手だが両面0・愚形4箇所！
        for n in [1, 2, 7, 9, 9]:
            hand136.append(alloc.take(_suit_tile(s_main, n), avoid_aka=True))
        # 主色もう1枚 (3 ではなく 8 は良形になる -> 112 + 79 + 9 ではなく 13 + 79 + 99 = 6枚!)
        hand136.clear()
        alloc = _DeckAllocator(rng)
        for n in [1, 3, 7, 9, 9, 9]:
            hand136.append(alloc.take(_suit_tile(s_main, n), avoid_aka=True))
        # 役牌対子 + 孤立役牌2枚 = 4枚 (主色+字牌=10枚)
        for _ in range(2):
            hand136.append(alloc.take(yakuhai[0]))
        hand136.append(alloc.take(yakuhai[1]))
        hand136.append(alloc.take(yakuhai[2]))
        # 副色愚形4枚: 副色1の 1,3 + 副色2の 7,9
        off_gukei = [
            _suit_tile(s_sub1, 1),
            _suit_tile(s_sub1, 3),
            _suit_tile(s_sub2, 7),
            _suit_tile(s_sub2, 9),
        ]
        for t34 in off_gukei:
            hand136.append(alloc.take(t34, avoid_aka=True))
        # 第一打は他色の愚形から払う（特に中寄りの 3 や 7、または 1/9 のどれから切っても染め方向）
        correct_discards34 = sorted(off_gukei)
        acceptable_discards34 = []
        primary_t34 = _suit_tile(s_sub1, 3)
    else:
        trap_name = "三色同順"
        high_side = rng.choice([False, True])
        if not high_side:
            # 123三色の罠:
            # 主色6枚: 13 + 68 + 99 (愚形中心)
            # 字牌4枚: 役牌対子 + 孤立役牌2枚 (主色+字牌=10枚)
            # 副色1: 13 (カン2愚形), 副色2: 12 (ペン3愚形) -> 合計14枚!
            for n in [1, 3, 6, 8, 9, 9]:
                hand136.append(alloc.take(_suit_tile(s_main, n), avoid_aka=True))
            for _ in range(2):
                hand136.append(alloc.take(yakuhai[0]))
            hand136.append(alloc.take(yakuhai[1]))
            hand136.append(alloc.take(yakuhai[2]))
            off_gukei = [
                _suit_tile(s_sub1, 1),
                _suit_tile(s_sub1, 3),
                _suit_tile(s_sub2, 1),
                _suit_tile(s_sub2, 2),
            ]
            primary_t34 = _suit_tile(s_sub2, 2)
        else:
            # 789三色の罠:
            # 主色6枚: 11 + 24 + 79
            # 字牌4枚: 役牌対子 + 孤立役牌2枚
            # 副色1: 79 (カン8愚形), 副色2: 89 (ペン7愚形)
            for n in [1, 1, 2, 4, 7, 9]:
                hand136.append(alloc.take(_suit_tile(s_main, n), avoid_aka=True))
            for _ in range(2):
                hand136.append(alloc.take(yakuhai[0]))
            hand136.append(alloc.take(yakuhai[1]))
            hand136.append(alloc.take(yakuhai[2]))
            off_gukei = [
                _suit_tile(s_sub1, 7),
                _suit_tile(s_sub1, 9),
                _suit_tile(s_sub2, 8),
                _suit_tile(s_sub2, 9),
            ]
            primary_t34 = _suit_tile(s_sub2, 8)
        for t34 in off_gukei:
            hand136.append(alloc.take(t34, avoid_aka=True))
        correct_discards34 = sorted(off_gukei)
        acceptable_discards34 = []

    hand136.sort()
    hand_t34_set = {t // 4 for t in hand136}
    dora_ind136 = _pick_neutral_dora_indicator(alloc, hand_t34_set, rng, avoid_suits={s_main})
    turn = rng.choice([0, 1, 2])
    rivers = _build_light_opponent_rivers(
        alloc,
        turn=turn,
        seat_wind=seat_wind,
        rng=rng,
        avoid_tiles34=hand_t34_set | set(yakuhai),
        forced_notes={3: f"上家も{SUIT_NAMES_JA[SUIT_KEYS[s_main]]}以外を処理する進行"},
    )
    primary_discard136 = next(t for t in hand136 if (t // 4) == primary_t34)
    analysis = analyze_opening_hand(hand136, dora_ind136, round_wind=round_wind, seat_wind=seat_wind)
    explanation = build_structured_explanation(
        archetype="C",
        sub_pattern=sub_pattern,
        correct_route="honitsu",
        correct_discards34=correct_discards34,
        analysis=analysis,
        opponent_rivers=rivers,
        trap_yaku_name=trap_name,
    )
    return OpeningStrategyProblem(
        problem_id=uuid.uuid4().hex[:12],
        archetype="C",
        archetype_label=ARCHETYPE_LABELS["C"],
        sub_pattern=sub_pattern,
        round_label=round_label,
        round_wind=round_wind,
        seat_wind=seat_wind,
        turn=turn,
        dora_indicator136=dora_ind136,
        hand136=hand136,
        opponent_rivers=rivers,
        correct_route="honitsu",
        acceptable_routes=["honitsu"],
        correct_discards34=correct_discards34,
        acceptable_discards34=acceptable_discards34,
        primary_discard136=primary_discard136,
        analysis=analysis,
        explanation=explanation,
    )


def _generate_pattern_d(rng: random.Random) -> OpeningStrategyProblem:
    """
    パターンD：バランス・くっつき型（正解：柔軟な構え / tanyao_balance）
    - タンヤオとホンイツの両方が見える手牌
    - 他色の強い「くっつき候補牌（3〜7の孤立牌・赤5等）」を残し、
      不要なオタ風・端牌（または他家河ですでに切られた枯れ役牌）を処理する
    """
    alloc = _DeckAllocator(rng)
    round_wind, seat_wind, round_label = _pick_winds_and_round(rng)
    yakuhai, otakaze = _honor_roles(round_wind, seat_wind, rng)

    suits = [0, 1, 2]
    rng.shuffle(suits)
    s_main, s_sub1, s_sub2 = suits
    sub_pattern = rng.choice(["d_tanyao_honitsu_balance", "d_dead_yakuhai_balance"])

    hand136: List[int] = []
    forced_discards: Dict[int, List[int]] = {}
    forced_notes: Dict[int, str] = {}

    if sub_pattern == "d_tanyao_honitsu_balance":
        # 主色7枚（中張中心: 34 + 56(赤5) + 77 + 2 -> タンヤオにもホンイツにも伸びる）
        # ＋副色1に強いくっつき牌2枚（例: 4, 6 or 5赤）＋副色2に強いくっつき牌2枚（例: 4, 5赤）
        # ＋不要なオタ風2枚＋端牌1枚? -> 合計14枚:
        # 主色7枚: 34 + 56(赤5) + 77 + 8 (両面2 + 対子1 + 伸び)
        # 副色1 2枚: 5(赤5) + 7 (中張くっつき/カンチャン種) -> 強いくっつき単独: 副色1に 5(赤5) (1枚), 副色2に 4, 6?
        # 明確な形:
        # 主色8枚: 23 + 45(赤5) + 67 + 77 -> 両面3でパターンAに近づきすぎるので、
        # 主色7枚: 34 + 55(赤5) + 68 + 8 (両面1 + カンチャン1 + 対子1 + 中張)
        # 副色1 2枚: 4, 5(赤5) (良形両面タンヤオ種!) -> ではなく「くっつき候補牌(3〜7孤立牌)」を明示!
        # 主色8枚: 23 + 55(赤5) + 68 + 77 (8枚) -> 副色1の 5(赤5)(1枚), 副色2の 4(1枚), 副色1の 8?(いや孤立3〜7を3枚!)
        # 最高に分かりやすいバランス手(14枚):
        # 主色7枚: 34 + 56(赤5) + 78? -> 6枚: 34 + 56(赤5) + 77 (両面2+対子1) + 主色2 (計7枚)
        # 副色1: 5(赤5) (孤立くっつき1枚) + 副色2: 4 (孤立くっつき1枚), 7 (孤立くっつき1枚) -> 計10枚
        # 残り4枚: 役牌対子ではなく、主色の 24(カン3) を足すと12枚 + オタ風2枚 = 14枚！
        # いやシンプルに:
        # 主色7枚: 24 + 55(赤5) + 67 + 8 (7枚: カンチャン+対子+両面)
        # 副色1: 5(赤5) (強いくっつき1枚), 副色2: 4 (強いくっつき1枚), 副色2: 7 (強いくっつき1枚) -> 10枚
        # 字牌: 役牌孤立1枚 + オタ風2枚(別種) + 副色1の1(端牌) = 14枚！
        # → オタ風2枚（あるいは端牌1）が最善第一打！副色の赤5・4・7を切らずにタンヤオとホンイツを両天秤！
        for n in [2, 4, 5, 5, 6, 7, 8]:
            hand136.append(alloc.take(_suit_tile(s_main, n), prefer_aka=(n == 5)))
        keep1 = _suit_tile(s_sub1, 5)
        keep2 = _suit_tile(s_sub2, 4)
        keep3 = _suit_tile(s_sub2, 7)
        hand136.append(alloc.take(keep1, prefer_aka=True))
        hand136.append(alloc.take(keep2, avoid_aka=True))
        hand136.append(alloc.take(keep3, avoid_aka=True))
        # 残り4枚: 孤立役牌1枚（ホンイツ変化の種）＋オタ風2枚（不要）＋端牌1枚（不要）
        hand136.append(alloc.take(yakuhai[0]))
        trash_ota1 = otakaze[0]
        trash_ota2 = otakaze[1] if len(otakaze) > 1 else _suit_tile(s_sub1, 9)
        trash_edge = _suit_tile(s_sub1, 1)
        hand136.append(alloc.take(trash_ota1))
        hand136.append(alloc.take(trash_ota2))
        hand136.append(alloc.take(trash_edge))

        correct_discards34 = sorted({trash_ota1, trash_ota2})
        acceptable_discards34 = [trash_edge] if trash_edge not in correct_discards34 else []
        primary_t34 = trash_ota1
        keep_note = (
            f"他色の強いくっつき牌（{tile34_to_ja(keep1, True)}・{tile34_to_ja(keep2)}・{tile34_to_ja(keep3)}）を切らずに残しつつ、"
        )
    else:
        # D2: 他家の河で役牌がすでに1〜2枚切れている（ホンイツ用の役牌価値低下）＋他色に強いくっつき牌(3〜7)あり
        # 主色7枚: 34 + 56(赤5) + 88 + 2 (中張中心)
        # 副色1: 4 (くっつき), 副色2: 5(赤5) (くっつき), 副色2: 6? いや孤立 3, 6 にする
        # 残り4枚: 1枚切れの枯れ役牌1枚(正解第一打) + オタ風1枚(正解第一打) + 副色1の 6(くっつき) + 主色の 6?
        # 正確に14枚:
        # 主色7枚: 23 + 46 + 55(赤5) + 7 (7枚)
        # 副色1 2枚: 4, 7 (強いくっつき2枚)
        # 副色2 2枚: 5(赤5), 3 (強いくっつき2枚)
        # 字牌3枚: 生牌役牌1枚(残す候補) + 2枚切れの枯れ役牌1枚(正解第一打!) + オタ風1枚(正解第一打!) -> 7+2+2+3 = 14枚!
        for n in [2, 3, 4, 5, 5, 6, 7]:
            hand136.append(alloc.take(_suit_tile(s_main, n), prefer_aka=(n == 5)))
        keep1 = _suit_tile(s_sub1, 4)
        keep2 = _suit_tile(s_sub1, 7)
        keep3 = _suit_tile(s_sub2, 5)
        keep4 = _suit_tile(s_sub2, 3)
        for k, aka_flag in [(keep1, False), (keep2, False), (keep3, True), (keep4, False)]:
            hand136.append(alloc.take(k, prefer_aka=aka_flag, avoid_aka=not aka_flag))

        live_y = yakuhai[0]
        dead_y = yakuhai[1]
        trash_ota = otakaze[0]
        hand136.append(alloc.take(live_y))
        hand136.append(alloc.take(dead_y))
        hand136.append(alloc.take(trash_ota))

        # 他家の河に dead_y を2枚配置して「すでに2枚切れの役牌」と明示！
        forced_discards = {1: [dead_y], 3: [dead_y]}
        forced_notes = {
            1: f"役牌「{tile34_to_ja(dead_y)}」が場に2枚切れ（重なりにくい）",
        }
        correct_discards34 = sorted([dead_y, trash_ota])
        acceptable_discards34 = []
        primary_t34 = dead_y
        keep_note = (
            f"他家の河で「{tile34_to_ja(dead_y)}」がすでに2枚切れており価値が低いため、"
            f"他色の強いくっつき牌（{tile34_to_ja(keep3, True)}・{tile34_to_ja(keep1)}等）を残しつつ、"
        )

    hand136.sort()
    hand_t34_set = {t // 4 for t in hand136}
    dora_ind136 = _pick_neutral_dora_indicator(alloc, hand_t34_set, rng)
    turn = rng.choice([1, 2]) if not forced_discards else 2
    rivers = _build_light_opponent_rivers(
        alloc,
        turn=turn,
        seat_wind=seat_wind,
        rng=rng,
        forced_discards=forced_discards,
        forced_notes=forced_notes,
        avoid_tiles34=hand_t34_set,
    )
    primary_discard136 = next(t for t in hand136 if (t // 4) == primary_t34)
    analysis = analyze_opening_hand(hand136, dora_ind136, round_wind=round_wind, seat_wind=seat_wind)
    explanation = build_structured_explanation(
        archetype="D",
        sub_pattern=sub_pattern,
        correct_route="tanyao_balance",
        correct_discards34=correct_discards34,
        analysis=analysis,
        opponent_rivers=rivers,
        keep_tiles_note=keep_note,
    )
    return OpeningStrategyProblem(
        problem_id=uuid.uuid4().hex[:12],
        archetype="D",
        archetype_label=ARCHETYPE_LABELS["D"],
        sub_pattern=sub_pattern,
        round_label=round_label,
        round_wind=round_wind,
        seat_wind=seat_wind,
        turn=turn,
        dora_indicator136=dora_ind136,
        hand136=hand136,
        opponent_rivers=rivers,
        correct_route="tanyao_balance",
        acceptable_routes=["tanyao_balance"],
        correct_discards34=correct_discards34,
        acceptable_discards34=acceptable_discards34,
        primary_discard136=primary_discard136,
        analysis=analysis,
        explanation=explanation,
    )


def _validate_problem(prob: OpeningStrategyProblem) -> bool:
    """生成された問題が14枚・牌重複なし・アーキタイプ要件を満たすか厳密チェック"""
    if len(prob.hand136) != 14:
        return False
    all_ids = list(prob.hand136) + [prob.dora_indicator136]
    for rv in prob.opponent_rivers:
        all_ids.extend(rv.discards)
    if len(all_ids) != len(set(all_ids)):
        return False
    hand_t34 = {t // 4 for t in prob.hand136}
    if not prob.correct_discards34 or not any(t in hand_t34 for t in prob.correct_discards34):
        return False
    a = prob.analysis
    if prob.archetype == "A":
        return a.ryanmen_count >= 1 and a.completed_mentsu >= 2 and a.menzen_expected_han >= 3
    if prob.archetype == "B":
        return a.ryanmen_count == 0 and a.dora_count <= 1
    if prob.archetype == "C":
        return a.ryanmen_count == 0 and a.gukei_total >= 3 and a.dominant_with_honors >= 9
    if prob.archetype == "D":
        return a.suit_counts["m"] + a.suit_counts["p"] + a.suit_counts["s"] >= 10
    return True


def generate_opening_strategy_problem(
    archetype: str = "mixed",
    seed: Optional[int] = None,
) -> OpeningStrategyProblem:
    """
    パターン別（アーキタイプ A/B/C/D または mixed）に明確な根拠のある
    配牌・序盤の進行判断問題を生成する。
    """
    rng = random.Random(seed)
    key = (archetype or "mixed").upper()
    if key not in ("A", "B", "C", "D"):
        key = rng.choice(["A", "B", "C", "D"])

    builders = {
        "A": _generate_pattern_a,
        "B": _generate_pattern_b,
        "C": _generate_pattern_c,
        "D": _generate_pattern_d,
    }
    builder = builders[key]

    last_prob: Optional[OpeningStrategyProblem] = None
    for _ in range(12):
        prob = builder(rng)
        last_prob = prob
        if _validate_problem(prob):
            return prob
    assert last_prob is not None
    return last_prob
