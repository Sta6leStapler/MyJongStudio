from functools import lru_cache
from typing import List, Dict, Tuple, Optional
from mahjong.hand_calculating.hand import HandCalculator
from mahjong.hand_calculating.hand_config import HandConfig, OptionalRules
from mahjong.meld import Meld
from mahjong.constants import EAST, SOUTH, WEST, NORTH

from backend.tiles import (
    tile136_to_34,
    is_aka,
    tile34_to_dict,
    tile136_to_dict,
    tiles136_to_counts34,
    get_dora_tile34,
)

# 役名の日本語マッピング
YAKU_JA_MAP = {
    "Menzen Tsumo": "門前清自摸和",
    "Riichi": "立直",
    "Double Riichi": "両立直",
    "Ippatsu": "一発",
    "Pinfu": "平和",
    "Iipeiko": "一盃口",
    "Ryanpeikou": "二盃口",
    "Tanyao": "断么九",
    "Yakuhai (wind of place)": "自風牌",
    "Yakuhai (wind of round)": "場風牌",
    "Yakuhai (east)": "役牌 東",
    "Yakuhai (south)": "役牌 南",
    "Yakuhai (west)": "役牌 西",
    "Yakuhai (north)": "役牌 北",
    "Yakuhai (haku)": "役牌 白",
    "Yakuhai (hatsu)": "役牌 發",
    "Yakuhai (chun)": "役牌 中",
    "Sanshoku Doujun": "三色同順",
    "Sanshoku Doukou": "三色同刻",
    "Ittsu": "一気通貫",
    "Chanta": "混全帯么九",
    "Junchan": "純全帯么九",
    "Toitoi": "対々和",
    "San Ankou": "三暗刻",
    "San Kantsu": "三槓子",
    "Shou Sangen": "小三元",
    "Honroutou": "混老頭",
    "Chiitoitsu": "七対子",
    "Honitsu": "混一色",
    "Chinitsu": "清一色",
    "Haitei Raoyue": "海底摸月",
    "Houtei Raoyui": "河底撈魚",
    "Rinshan Kaihou": "嶺上開花",
    "Chankan": "槍槓",
    "Dora": "ドラ",
    "Aka Dora": "赤ドラ",
    "Ura Dora": "裏ドラ",
    "Kokushi Musou": "国士無双",
    "Kokushi Musou Juusanmen Matchi": "国士無双十三面待ち",
    "Suu Ankou": "四暗刻",
    "Suu Ankou Tanki": "四暗刻単騎",
    "Dai Sangen": "大三元",
    "Daisangen": "大三元",
    "Shousuushii": "小四喜",
    "Shou Suushii": "小四喜",
    "Daisuushii": "大四喜",
    "Dai Suushii": "大四喜",
    "Tsuuiisou": "字一色",
    "Tsuu Iisou": "字一色",
    "Chinroutou": "清老頭",
    "Ryuuiisou": "緑一色",
    "Chuuren Poutou": "九蓮宝燈",
    "Junsei Chuuren Poutou": "純正九蓮宝燈",
    "Daburu Chuuren Poutou": "純正九蓮宝燈",
    "Suu Kantsu": "四槓子",
    "Tenhou": "天和",
    "Chiihou": "地和",
}


@lru_cache(maxsize=65536)
def _suit_combinations(suit_tuple: Tuple[int, ...]) -> Tuple[Tuple[int, int, int], ...]:
    """
    1つの数牌スート(長さ9のタプル)から作れる (面子数, ターツ数, 雀頭数[0 or 1]) のパレート最適集合を返す
    """
    counts = list(suit_tuple)
    results = set()

    def dfs(idx: int, mentsu: int, taatsu: int, pair: int):
        while idx < 9 and counts[idx] == 0:
            idx += 1
        if idx >= 9:
            results.add((mentsu, taatsu, pair))
            return

        c = counts[idx]
        # 1. 刻子
        if c >= 3:
            counts[idx] -= 3
            dfs(idx, mentsu + 1, taatsu, pair)
            counts[idx] += 3

        # 2. 順子
        if idx <= 6 and counts[idx + 1] > 0 and counts[idx + 2] > 0:
            counts[idx] -= 1
            counts[idx + 1] -= 1
            counts[idx + 2] -= 1
            dfs(idx, mentsu + 1, taatsu, pair)
            counts[idx] += 1
            counts[idx + 1] += 1
            counts[idx + 2] += 1

        # 3. 雀頭
        if c >= 2 and pair == 0:
            counts[idx] -= 2
            dfs(idx, mentsu, taatsu, 1)
            counts[idx] += 2

        # 4. 対子ターツ
        if c >= 2:
            counts[idx] -= 2
            dfs(idx, mentsu, taatsu + 1, pair)
            counts[idx] += 2

        # 5. 両面・辺張ターツ
        if idx <= 7 and counts[idx + 1] > 0:
            counts[idx] -= 1
            counts[idx + 1] -= 1
            dfs(idx, mentsu, taatsu + 1, pair)
            counts[idx] += 1
            counts[idx + 1] += 1

        # 6. 嵌張ターツ
        if idx <= 6 and counts[idx + 2] > 0:
            counts[idx] -= 1
            counts[idx + 2] -= 1
            dfs(idx, mentsu, taatsu + 1, pair)
            counts[idx] += 1
            counts[idx + 2] += 1

        # 7. この牌を孤立牌としてスキップ
        counts[idx] -= 1
        dfs(idx, mentsu, taatsu, pair)
        counts[idx] += 1

    dfs(0, 0, 0, 0)

    # パレート最適フィルタ: 同じpairに対して (mentsu*2 + taatsu) や mentsu が劣るものを除外
    best_by_key: Dict[Tuple[int, int], int] = {}
    for m, t, p in results:
        key = (m, p)
        if key not in best_by_key or t > best_by_key[key]:
            best_by_key[key] = t
    return tuple((m, t, p) for (m, p), t in best_by_key.items())


def calculate_shanten_detail(counts34: List[int], melds_count: int = 0) -> Dict[str, int]:
    """
    通常手・七対子・国士無双それぞれのシャンテン数と最小シャンテン数を高速計算する
    (-1 = 和了形, 0 = 聴牌, 1 = 一向聴, ...)
    """
    # 1. 字牌の面子・対子カウント
    z_mentsu = 0
    z_pairs = 0
    for i in range(27, 34):
        c = counts34[i]
        if c >= 3:
            z_mentsu += 1
        elif c == 2:
            z_pairs += 1

    m_combos = _suit_combinations(tuple(counts34[0:9]))
    p_combos = _suit_combinations(tuple(counts34[9:18]))
    s_combos = _suit_combinations(tuple(counts34[18:27]))

    min_regular = 8
    needed_mentsu = 4 - melds_count

    for mm, mt, mp in m_combos:
        for pm, pt, pp in p_combos:
            for sm, st, sp in s_combos:
                total_m = mm + pm + sm + z_mentsu
                total_p = mp + pp + sp + z_pairs
                total_t = mt + pt + st
                if total_p > 0:
                    has_pair = 1
                    extra_taatsu = total_p - 1
                else:
                    has_pair = 0
                    extra_taatsu = 0
                t_eff = total_t + extra_taatsu
                if total_m > needed_mentsu:
                    total_m = needed_mentsu
                if total_m + t_eff > needed_mentsu:
                    t_eff = needed_mentsu - total_m
                shanten = 8 - 2 * melds_count - 2 * total_m - t_eff - has_pair
                if shanten < min_regular:
                    min_regular = shanten

    # 副露がある場合は通常手のみ
    if melds_count > 0:
        return {
            "best": min_regular,
            "regular": min_regular,
            "chiitoitsu": 99,
            "kokushi": 99,
        }

    # 2. 七対子シャンテン数
    pairs = 0
    kinds = 0
    for c in counts34:
        if c >= 1:
            kinds += 1
        if c >= 2:
            pairs += 1
    chiitoi = 6 - pairs + max(0, 7 - kinds)

    # 3. 国士無双シャンテン数
    yaochu_indices = (0, 8, 9, 17, 18, 26, 27, 28, 29, 30, 31, 32, 33)
    y_kinds = 0
    y_pair = 0
    for idx in yaochu_indices:
        if counts34[idx] >= 1:
            y_kinds += 1
        if counts34[idx] >= 2:
            y_pair = 1
    kokushi = 13 - y_kinds - y_pair

    best = min(min_regular, chiitoi, kokushi)
    return {
        "best": best,
        "regular": min_regular,
        "chiitoitsu": chiitoi,
        "kokushi": kokushi,
    }


def calculate_shanten(counts34: List[int], melds_count: int = 0) -> int:
    return calculate_shanten_detail(counts34, melds_count)["best"]


def get_ukeire_for_13_tiles(
    counts34: List[int],
    visible34: Optional[List[int]] = None,
    melds_count: int = 0,
) -> Dict:
    """
    13枚（または副露込みで3n+1枚）の手牌に対する有効牌（受け入れ）を計算する
    """
    if visible34 is None:
        visible34 = [0] * 34
    base_shanten = calculate_shanten(counts34, melds_count)
    ukeire_tiles = []
    total_count = 0

    for t in range(34):
        if counts34[t] >= 4:
            continue
        rem = max(0, 4 - counts34[t] - visible34[t])
        counts34[t] += 1
        new_shanten = calculate_shanten(counts34, melds_count)
        counts34[t] -= 1
        if new_shanten < base_shanten:
            ukeire_tiles.append({
                "tile34": t,
                "tile": tile34_to_dict(t),
                "remaining": rem,
            })
            total_count += rem

    return {
        "shanten": base_shanten,
        "tiles": ukeire_tiles,
        "total_count": total_count,
        "types_count": len(ukeire_tiles),
    }


def analyze_hand_discards(
    tiles136: List[int],
    visible34: Optional[List[int]] = None,
    melds_count: int = 0,
    compute_two_step: bool = True,
) -> Dict:
    """
    14枚（または3n+2枚）の手牌から各牌を切った場合のシャンテン数・受け入れ枚数・
    良形テンパイ率（1シャンテン時）を計算してランキング順に返す
    """
    if visible34 is None:
        visible34 = [0] * 34

    counts34 = tiles136_to_counts34(tiles136)
    current_detail = calculate_shanten_detail(counts34, melds_count)
    current_shanten = current_detail["best"]

    # 手牌内のユニークな打牌候補 (同じ34牌でも赤5と黒5は区別して候補に出す)
    seen_keys = set()
    candidates = []

    for tid in tiles136:
        t34 = tid // 4
        aka = is_aka(tid)
        key = (t34, aka)
        if key in seen_keys:
            continue
        seen_keys.add(key)

        counts34[t34] -= 1
        after_detail = calculate_shanten_detail(counts34, melds_count)
        uk = get_ukeire_for_13_tiles(counts34, visible34, melds_count)

        # 1シャンテン時の2手先（良形テンパイ率・平均待ち枚数）の計算
        good_shape_rate = 0.0
        avg_tenpai_waits = 0.0
        is_good_tenpai = False

        if uk["shanten"] == 0:
            # テンパイ時: 待ち枚数が6枚以上、または数牌2種以上で5枚以上なら良形と判定
            is_good_tenpai = uk["total_count"] >= 6 or (uk["types_count"] >= 2 and uk["total_count"] >= 5)
            good_shape_rate = 100.0 if is_good_tenpai else 0.0
            avg_tenpai_waits = float(uk["total_count"])
        elif uk["shanten"] == 1 and compute_two_step and uk["total_count"] > 0:
            good_draws = 0
            weighted_waits = 0.0
            for u_item in uk["tiles"]:
                draw_t = u_item["tile34"]
                rem = u_item["remaining"]
                if rem <= 0:
                    continue
                counts34[draw_t] += 1
                # draw_tを引いた後、最も待ち枚数が多い打牌を選択した場合の待ち枚数を求める
                best_waits = 0
                for d2 in range(34):
                    if counts34[d2] == 0:
                        continue
                    counts34[d2] -= 1
                    if calculate_shanten(counts34, melds_count) == 0:
                        # テンパイ維持の打牌
                        w_uk = get_ukeire_for_13_tiles(counts34, visible34, melds_count)
                        # 自分で1枚引いた分を補正
                        waits_cnt = w_uk["total_count"] - (1 if any(x["tile34"] == draw_t for x in w_uk["tiles"]) else 0)
                        waits_cnt = max(0, w_uk["total_count"])
                        if waits_cnt > best_waits:
                            best_waits = waits_cnt
                    counts34[d2] += 1
                counts34[draw_t] -= 1
                weighted_waits += rem * best_waits
                if best_waits >= 6:
                    good_draws += rem

            good_shape_rate = round((good_draws / uk["total_count"]) * 100.0, 1)
            avg_tenpai_waits = round(weighted_waits / uk["total_count"], 1)

        counts34[t34] += 1

        candidates.append({
            "tile": tile136_to_dict(tid),
            "shanten_after": uk["shanten"],
            "shanten_detail": after_detail,
            "is_shanten_back": uk["shanten"] > current_shanten,
            "ukeire_count": uk["total_count"],
            "ukeire_types": uk["types_count"],
            "ukeire_tiles": uk["tiles"],
            "good_shape_rate": good_shape_rate,
            "avg_tenpai_waits": avg_tenpai_waits,
            "is_good_tenpai": is_good_tenpai,
        })

    # 牌効率順ソート:
    # 1. シャンテン数が小さい順
    # 2. 受け入れ枚数が多い順
    # 3. 良形率が高い順
    # 4. 赤ドラを温存する順 (aka=Falseが先)
    candidates.sort(
        key=lambda x: (
            x["shanten_after"],
            -x["ukeire_count"],
            -x["good_shape_rate"],
            -x["avg_tenpai_waits"],
            1 if x["tile"]["aka"] else 0,
        )
    )

    return {
        "current_shanten": current_shanten,
        "current_detail": current_detail,
        "candidates": candidates,
    }


_calculator = HandCalculator()

WIND_MAP = {
    0: EAST,
    1: SOUTH,
    2: WEST,
    3: NORTH,
}


KOKUSHI_13_TILES = {0, 8, 9, 17, 18, 26, 27, 28, 29, 30, 31, 32, 33}


def _is_kokushi_13_wait(tiles136: List[int], win_tile136: int, melds: Optional[List[Meld]]) -> bool:
    if melds:
        return False
    rem = list(tiles136)
    if win_tile136 in rem:
        rem.remove(win_tile136)
    else:
        return False
    c34 = tiles136_to_counts34(rem)
    return all(c34[t] == 1 for t in KOKUSHI_13_TILES) and sum(c34) == 13


def _is_junsei_chuuren_9_wait(tiles136: List[int], win_tile136: int, melds: Optional[List[Meld]]) -> bool:
    if melds:
        return False
    rem = list(tiles136)
    if win_tile136 in rem:
        rem.remove(win_tile136)
    else:
        return False
    c34 = tiles136_to_counts34(rem)
    for suit in range(3):
        base = suit * 9
        if sum(c34[base:base + 9]) == 13:
            expected = [3, 1, 1, 1, 1, 1, 1, 1, 3]
            if [c34[base + i] for i in range(9)] == expected:
                return True
    return False


def evaluate_win_hand(
    tiles136: List[int],
    win_tile136: int,
    melds: Optional[List[Meld]] = None,
    dora_indicators136: Optional[List[int]] = None,
    ura_dora_indicators136: Optional[List[int]] = None,
    is_tsumo: bool = True,
    is_riichi: bool = False,
    is_ippatsu: bool = False,
    player_wind: int = 0,
    round_wind: int = 0,
    is_furiten: bool = False,
    double_yakuman_suuankou_daisuushii: bool = True,
    double_yakuman_furiten_13_chuuren: bool = True,
) -> Dict:
    """
    雀魂ルール準拠（赤ドラ・喰いタンあり）＋カスタムダブル役満ルール対応の点数計算
    """
    omote_inds = list(dora_indicators136 or [])
    ura_inds = list(ura_dora_indicators136 or []) if is_riichi else []
    combined_dora_inds = omote_inds + ura_inds

    config = HandConfig(
        is_tsumo=is_tsumo,
        is_riichi=is_riichi,
        is_ippatsu=is_ippatsu,
        player_wind=WIND_MAP.get(player_wind, EAST),
        round_wind=WIND_MAP.get(round_wind, EAST),
        options=OptionalRules(
            has_open_tanyao=True,
            has_aka_dora=True,
            has_double_yakuman=True,
        ),
    )
    res = _calculator.estimate_hand_value(
        tiles=tiles136,
        win_tile=win_tile136,
        melds=melds or [],
        dora_indicators=combined_dora_inds,
        config=config,
    )
    if res.error:
        return {
            "valid": False,
            "error": res.error,
            "han": 0,
            "fu": 0,
            "points_main": 0,
            "points_additional": 0,
            "total_points": 0,
            "yaku": [],
        }

    is_dealer = (player_wind == 0)
    is_open_hand = any(getattr(m, "opened", True) for m in (melds or []))
    has_yakuman = any(getattr(y, "is_yakuman", False) for y in (res.yaku or []))

    # 表ドラ・裏ドラの正確な翻数を個別カウント（ドラ表示と裏ドラ表示を明確に分離）
    omote_dora34s = [get_dora_tile34(ind // 4) for ind in omote_inds]
    ura_dora34s = [get_dora_tile34(ind // 4) for ind in ura_inds]
    omote_dora_han = sum(omote_dora34s.count(t // 4) for t in tiles136)
    ura_dora_han = sum(ura_dora34s.count(t // 4) for t in tiles136) if is_riichi else 0

    yaku_ja = []
    if res.yaku:
        for y in res.yaku:
            name_en = y.name
            y_han = y.han_closed if not is_open_hand else (y.han_open or y.han_closed)

            # ライブラリが表ドラ＋裏ドラを合算した "Dora" を表ドラ・裏ドラへ分離表示
            if name_en == "Dora" and not has_yakuman and (omote_dora_han > 0 or ura_dora_han > 0):
                if omote_dora_han > 0:
                    yaku_ja.append({
                        "name": "ドラ",
                        "name_en": "Dora",
                        "han": omote_dora_han,
                    })
                if ura_dora_han > 0:
                    yaku_ja.append({
                        "name": "裏ドラ",
                        "name_en": "Ura Dora",
                        "han": ura_dora_han,
                    })
                continue

            # 国士無双十三面待ち・純正九蓮宝燈・四暗刻単騎・大四喜のダブル役満ルール反映
            if name_en in ("Kokushi Musou", "Kokushi Musou Juusanmen Matchi"):
                if _is_kokushi_13_wait(tiles136, win_tile136, melds):
                    name_en = "Kokushi Musou Juusanmen Matchi"
                    allow_double = (not is_furiten) or double_yakuman_furiten_13_chuuren
                    y_han = 26 if allow_double else 13
                else:
                    y_han = 13
            elif name_en in ("Chuuren Poutou", "Junsei Chuuren Poutou", "Daburu Chuuren Poutou"):
                if _is_junsei_chuuren_9_wait(tiles136, win_tile136, melds):
                    name_en = "Junsei Chuuren Poutou"
                    allow_double = (not is_furiten) or double_yakuman_furiten_13_chuuren
                    y_han = 26 if allow_double else 13
                else:
                    y_han = 13
            elif name_en == "Suu Ankou Tanki":
                y_han = 26 if double_yakuman_suuankou_daisuushii else 13
            elif name_en in ("Dai Suushii", "Daisuushii"):
                y_han = 26 if double_yakuman_suuankou_daisuushii else 13

            label_ja = YAKU_JA_MAP.get(name_en, name_en)
            if y_han >= 26:
                label_ja = f"{label_ja}（W役満）"

            yaku_ja.append({
                "name": label_ja,
                "name_en": name_en,
                "han": y_han,
            })

    cost = res.cost or {}
    main_pt = cost.get("main", 0)
    add_pt = cost.get("additional", 0)
    total_pt = cost.get("total", main_pt + add_pt * 2 if is_tsumo else main_pt)
    final_han = res.han

    # 役満複合／ダブル役満の点数をルール設定に合わせて厳密再計算
    if has_yakuman:
        final_han = sum(int(y["han"]) for y in yaku_ja)
        mult = max(1, final_han // 13)
        if is_dealer:
            if is_tsumo:
                main_pt = 16000 * mult
                add_pt = 16000 * mult
                total_pt = 48000 * mult
            else:
                main_pt = 48000 * mult
                add_pt = 0
                total_pt = 48000 * mult
        else:
            if is_tsumo:
                main_pt = 16000 * mult
                add_pt = 8000 * mult
                total_pt = 32000 * mult
            else:
                main_pt = 32000 * mult
                add_pt = 0
                total_pt = 32000 * mult

    return {
        "valid": True,
        "han": final_han,
        "fu": res.fu,
        "points_main": main_pt,
        "points_additional": add_pt,
        "total_points": total_pt,
        "yaku": yaku_ja,
    }

