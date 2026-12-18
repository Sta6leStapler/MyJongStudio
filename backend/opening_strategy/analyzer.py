from typing import Dict, List, Optional, Tuple

from backend.engine import calculate_shanten_detail
from backend.opening_strategy.models import (
    ArchetypeId,
    EarlyRiverInfo,
    RouteId,
    SUIT_KEYS,
    SUIT_NAMES_JA,
    StructuredExplanation,
    TaatsuBreakdown,
)
from backend.tiles import (
    get_dora_tile34,
    is_aka,
    tile34_to_ja,
    tiles136_to_counts34,
)


def _format_num_tile(suit: str, n: int) -> str:
    return f"{n}{suit}"


def _best_suit_decomposition(
    suit: str,
    counts: List[int],
) -> Tuple[int, int, int, int, int, int, List[str]]:
    """
    1つの数牌スート(長さ9)を最適ブロック分解し、
    (mentsu, ryanmen, kanchan, penchan, pairs, isolated, labels) を返す。
    優先順位:
      1. ブロック価値 (mentsu * 20 + ryanmen * 9 + pairs * 7 + kanchan * 5 + penchan * 4)
      2. 完成面子数 -> 両面数 -> 対子数 -> 孤立牌の少なさ
    """
    best_key: Tuple[int, int, int, int, int] = (-1, -1, -1, -1, -1)
    best_res: Tuple[int, int, int, int, int, int, List[str]] = (0, 0, 0, 0, 0, sum(counts), [])
    work = list(counts)

    def dfs(
        idx: int,
        mentsu: int,
        ryanmen: int,
        kanchan: int,
        penchan: int,
        pairs: int,
        isolated: int,
        labels: List[str],
    ) -> None:
        nonlocal best_key, best_res
        while idx < 9 and work[idx] == 0:
            idx += 1
        if idx >= 9:
            val = mentsu * 20 + ryanmen * 9 + pairs * 7 + kanchan * 5 + penchan * 4
            key = (val, mentsu, ryanmen, pairs, -isolated)
            if key > best_key:
                best_key = key
                best_res = (mentsu, ryanmen, kanchan, penchan, pairs, isolated, list(labels))
            return

        # 1. 刻子
        if work[idx] >= 3:
            work[idx] -= 3
            labels.append(f"暗刻({idx + 1}{idx + 1}{idx + 1}{suit})")
            dfs(idx, mentsu + 1, ryanmen, kanchan, penchan, pairs, isolated, labels)
            labels.pop()
            work[idx] += 3

        # 2. 順子
        if idx <= 6 and work[idx] >= 1 and work[idx + 1] >= 1 and work[idx + 2] >= 1:
            work[idx] -= 1
            work[idx + 1] -= 1
            work[idx + 2] -= 1
            labels.append(f"順子({idx + 1}{idx + 2}{idx + 3}{suit})")
            dfs(idx, mentsu + 1, ryanmen, kanchan, penchan, pairs, isolated, labels)
            labels.pop()
            work[idx] += 1
            work[idx + 1] += 1
            work[idx + 2] += 1

        # 3. 対子
        if work[idx] >= 2:
            work[idx] -= 2
            labels.append(f"対子({idx + 1}{idx + 1}{suit})")
            dfs(idx, mentsu, ryanmen, kanchan, penchan, pairs + 1, isolated, labels)
            labels.pop()
            work[idx] += 2

        # 4. 両面 / ペンチャン (idx, idx+1)
        if idx <= 7 and work[idx] >= 1 and work[idx + 1] >= 1:
            work[idx] -= 1
            work[idx + 1] -= 1
            if idx == 0 or idx == 7:
                labels.append(f"ペンチャン({idx + 1}{idx + 2}{suit})")
                dfs(idx, mentsu, ryanmen, kanchan, penchan + 1, pairs, isolated, labels)
            else:
                labels.append(f"両面({idx + 1}{idx + 2}{suit})")
                dfs(idx, mentsu, ryanmen + 1, kanchan, penchan, pairs, isolated, labels)
            labels.pop()
            work[idx] += 1
            work[idx + 1] += 1

        # 5. カンチャン (idx, idx+2)
        if idx <= 6 and work[idx] >= 1 and work[idx + 2] >= 1:
            work[idx] -= 1
            work[idx + 2] -= 1
            labels.append(f"カンチャン({idx + 1}{idx + 3}{suit})")
            dfs(idx, mentsu, ryanmen, kanchan + 1, penchan, pairs, isolated, labels)
            labels.pop()
            work[idx] += 1
            work[idx + 2] += 1

        # 6. 孤立牌として1枚残す
        work[idx] -= 1
        dfs(idx, mentsu, ryanmen, kanchan, penchan, pairs, isolated + 1, labels)
        work[idx] += 1

    dfs(0, 0, 0, 0, 0, 0, 0, [])
    return best_res


def _count_iipeiko_potential(counts34: List[int]) -> bool:
    """同一順子2組、または一盃口を含みやすい連続重複形(例: 22334 / 334455 等)を検出"""
    for s_idx in range(3):
        base = s_idx * 9
        for i in range(7):
            if counts34[base + i] >= 2 and counts34[base + i + 1] >= 2 and counts34[base + i + 2] >= 2:
                return True
        # 2連対子＋隣接牌(例: 33445)など強い一盃口種
        for i in range(7):
            seg = [counts34[base + i], counts34[base + i + 1], counts34[base + i + 2]]
            if sum(1 for x in seg if x >= 2) >= 2 and all(x >= 1 for x in seg):
                return True
    return False


def _calculate_honitsu_shanten(counts34: List[int], target_suit_idx: int) -> int:
    """指定スート＋字牌のみを有効牌としてホンイツのシャンテン数目安を計算"""
    filtered = [0] * 34
    base = target_suit_idx * 9
    for i in range(9):
        filtered[base + i] = counts34[base + i]
    for z in range(27, 34):
        filtered[z] = counts34[z]

    # 面子・ターツの最大値から 8 - 2*mentsu - taatsu - pair を算出
    m, r, k, p, pr, _, _ = _best_suit_decomposition(SUIT_KEYS[target_suit_idx], filtered[base:base + 9])
    z_mentsu = 0
    z_pairs = 0
    for z in range(27, 34):
        if filtered[z] >= 3:
            z_mentsu += 1
        elif filtered[z] == 2:
            z_pairs += 1

    total_mentsu = min(4, m + z_mentsu)
    total_pairs = pr + z_pairs
    has_head = 1 if total_pairs >= 1 else 0
    extra_pairs = max(0, total_pairs - 1)
    total_taatsu = min(4 - total_mentsu, r + k + p + extra_pairs)
    return max(0, 8 - 2 * total_mentsu - total_taatsu - has_head)


def get_yakuhai_tiles34(round_wind: int, seat_wind: int) -> List[int]:
    """場風・自風・三元牌の tile34 一覧"""
    ys = {27 + (round_wind % 4), 27 + (seat_wind % 4), 31, 32, 33}
    return sorted(ys)


def analyze_opening_hand(
    hand136: List[int],
    dora_indicator136: int,
    round_wind: int = 0,
    seat_wind: int = 0,
) -> TaatsuBreakdown:
    """
    14枚の配牌・序盤手牌を純粋ロジックで分析し、ターツ構成・色バランス・
    シャンテン数・メンゼン進行時の想定打点と役見込みを返す。
    """
    counts34 = tiles136_to_counts34(hand136)
    shanten_detail = calculate_shanten_detail(counts34, melds_count=0)

    total_mentsu = 0
    total_ryanmen = 0
    total_kanchan = 0
    total_penchan = 0
    total_pairs = 0
    total_isolated = 0
    all_labels: List[str] = []

    suit_counts: Dict[str, int] = {"m": 0, "p": 0, "s": 0, "z": 0}
    for s_idx, sk in enumerate(SUIT_KEYS):
        sl = counts34[s_idx * 9:(s_idx + 1) * 9]
        suit_counts[sk] = sum(sl)
        m, r, k, p, pr, iso, lbls = _best_suit_decomposition(sk, sl)
        total_mentsu += m
        total_ryanmen += r
        total_kanchan += k
        total_penchan += p
        total_pairs += pr
        total_isolated += iso
        all_labels.extend(lbls)

    # 字牌の集計
    z_cnt = 0
    for z in range(27, 34):
        c = counts34[z]
        z_cnt += c
        if c >= 3:
            total_mentsu += 1
            all_labels.append(f"字牌暗刻({tile34_to_ja(z)})")
            if c == 4:
                total_isolated += 1
        elif c == 2:
            total_pairs += 1
            all_labels.append(f"字牌対子({tile34_to_ja(z)})")
        elif c == 1:
            total_isolated += 1
    suit_counts["z"] = z_cnt

    # 最多色・ホンイツ素材数
    dom_suit_idx = max(range(3), key=lambda i: suit_counts[SUIT_KEYS[i]])
    dom_suit = SUIT_KEYS[dom_suit_idx]
    dominant_with_honors = suit_counts[dom_suit] + suit_counts["z"]
    shanten_honitsu = _calculate_honitsu_shanten(counts34, dom_suit_idx)

    # 役牌リスト
    yakuhai_set = set(get_yakuhai_tiles34(round_wind, seat_wind))
    yakuhai_in_hand = [z for z in range(27, 34) if counts34[z] > 0 and z in yakuhai_set]

    # ドラ枚数（表ドラ＋赤ドラ）
    dora_t34 = get_dora_tile34(dora_indicator136 // 4)
    dora_count = counts34[dora_t34] + sum(1 for t in hand136 if is_aka(t))

    # 愚形ターツ合計（カンチャン＋ペンチャン＋雀頭以外の余剰対子）
    extra_pairs_for_shanpon = max(0, total_pairs - 1) if total_pairs < 5 else 0
    gukei_total = total_kanchan + total_penchan + extra_pairs_for_shanpon

    # メンゼン想定役・翻数・打点見込み
    expected_yaku: List[str] = ["立直"]
    expected_han = 1

    # 平和見込み: 役牌対子/暗刻なし、両面+完成順子が中心、愚形が少ない
    has_yakuhai_pair_or_trip = any(counts34[z] >= 2 for z in yakuhai_in_hand)
    has_honor_trip = any(counts34[z] >= 3 for z in range(27, 34))
    if not has_yakuhai_pair_or_trip and not has_honor_trip and total_ryanmen >= 1 and gukei_total <= 1:
        expected_yaku.append("平和")
        expected_han += 1

    # タンヤオ見込み: 2〜8の中張牌が10枚以上
    simple_count = sum(
        counts34[s * 9 + n]
        for s in range(3)
        for n in range(1, 8)
    )
    if simple_count >= 11:
        expected_yaku.append("断么九")
        expected_han += 1

    # 一盃口見込み
    if _count_iipeiko_potential(counts34):
        expected_yaku.append("一盃口")
        expected_han += 1

    # 役牌対子・暗刻
    for z in yakuhai_in_hand:
        if counts34[z] >= 2:
            expected_yaku.append(f"役牌({tile34_to_ja(z)})")
            expected_han += 1

    if dora_count > 0:
        expected_yaku.append(f"ドラ{dora_count}")
        expected_han += dora_count

    if expected_han >= 4:
        score_label = f"満貫級（8,000点〜 / {'・'.join(expected_yaku)}見込み）"
    elif expected_han == 3:
        score_label = f"3翻（5,200〜6,400点級 / {'・'.join(expected_yaku)}見込み）"
    elif expected_han == 2:
        score_label = f"2翻（2,600〜3,900点前後 / {'・'.join(expected_yaku)}）"
    else:
        score_label = "リーチのみ（1,300〜2,600点）になりやすい"

    return TaatsuBreakdown(
        completed_mentsu=total_mentsu,
        ryanmen_count=total_ryanmen,
        kanchan_count=total_kanchan,
        penchan_count=total_penchan,
        pair_count=total_pairs,
        isolated_count=total_isolated,
        gukei_total=gukei_total,
        suit_counts=suit_counts,
        dominant_suit=dom_suit,
        dominant_with_honors=dominant_with_honors,
        yakuhai_tiles34=yakuhai_in_hand,
        shanten_standard=shanten_detail["regular"],
        shanten_chiitoitsu=shanten_detail["chiitoitsu"],
        shanten_honitsu=shanten_honitsu,
        dora_count=dora_count,
        menzen_expected_yaku=expected_yaku,
        menzen_expected_han=expected_han,
        menzen_score_label=score_label,
        block_labels=all_labels,
    )


def build_structured_explanation(
    archetype: ArchetypeId,
    sub_pattern: str,
    correct_route: RouteId,
    correct_discards34: List[int],
    analysis: TaatsuBreakdown,
    opponent_rivers: List[EarlyRiverInfo],
    trap_yaku_name: str = "",
    keep_tiles_note: str = "",
) -> StructuredExplanation:
    """
    生成パラメータと実測ターツ分析から、矛盾のない構造化解説テキストを自動生成する。
    """
    dom_ja = SUIT_NAMES_JA.get(analysis.dominant_suit or "", "最多色")
    first_discard_names = "・".join(tile34_to_ja(t) for t in correct_discards34[:2])
    river_notes = [r.note for r in opponent_rivers if r.note]
    river_context_note = " ／ ".join(river_notes)

    gukei_parts: List[str] = []
    if analysis.kanchan_count > 0:
        gukei_parts.append(f"カンチャン{analysis.kanchan_count}")
    if analysis.penchan_count > 0:
        gukei_parts.append(f"ペンチャン{analysis.penchan_count}")
    extra_pairs = max(0, analysis.pair_count - 1) if analysis.pair_count < 5 else 0
    if extra_pairs > 0:
        gukei_parts.append(f"シャンポン要素(対子){analysis.pair_count}組")
    gukei_detail = "・".join(gukei_parts) if gukei_parts else "なし"

    shape_basis = (
        f"完成面子 {analysis.completed_mentsu}組 ／ 両面ターツ {analysis.ryanmen_count}組 vs "
        f"愚形ターツ {analysis.gukei_total}組（{gukei_detail}）、対子 {analysis.pair_count}組。"
        f"このままメンゼンで進めた場合の想定打点は「{analysis.menzen_score_label}」です。"
    )

    if archetype == "A":
        if sub_pattern == "a_rich_suit_trap":
            headline = f"{dom_ja}が多めでも良形＆高打点！染めずにメンゼン・リーチが最善"
            why_route = (
                f"{dom_ja}が{analysis.suit_counts.get(analysis.dominant_suit or 'm', 0)}枚あり一見ホンイツに見えますが、"
                f"すでに完成面子{analysis.completed_mentsu}組＋両面{analysis.ryanmen_count}組と形が非常に良く、"
                f"メンゼンでも{analysis.menzen_score_label}が狙えます。"
                "ここで他色の良形・面子候補を切ってホンイツへ寄せると、受け入れ枚数が激減するうえ鳴きホンイツ(2翻)ではかえって打点・速度ともに損をします。"
            )
        else:
            headline = "良形ターツ＋高打点が見込める勝負手！素直にメンゼン・リーチへ"
            why_route = (
                f"完成面子{analysis.completed_mentsu}組と両面ターツ{analysis.ryanmen_count}組が揃い、"
                f"ドラ{analysis.dora_count}枚や良形手役で{analysis.menzen_score_label}が見込めます。"
                "無理に仕掛けたり染め手に寄せる理由がなく、最短で先制両面リーチを打つのが期待値最大です。"
            )
        why_discard = (
            f"第一打は「{first_discard_names}」を切ることで、良形ターツ・ドラ・手役の種を一切損なわず、"
            "最も受け入れの広いメンゼン進行を維持できます。"
        )
        rejected = {
            "honitsu": "すでに良形＆高打点のため、他色を落として染めると速度・受け入れが大幅に落ち、鳴くと打点まで下がって損になります。",
            "chiitoitsu": "順子・両面が整った面子手であり、わざわざ七対子へ路線変更する必要がありません。",
            "tanyao_balance": "打点・手牌速度ともにメンゼン先制リーチが圧倒的に優秀で、仕掛けて打点を下げる場面ではありません。",
        }

    elif archetype == "B":
        if correct_route == "chiitoitsu":
            headline = "愚形だらけの対子手！孤立役牌を残し他色のバラ牌から切ってチートイツ本線へ"
            why_route = (
                f"両面ターツが{analysis.ryanmen_count}組しかなく、対子が{analysis.pair_count}組（七対子{analysis.shanten_chiitoitsu}シャンテン）あります。"
                f"普通に面子手で進めても{analysis.menzen_score_label}の愚形待ちになりやすいため、"
                "チートイツを本線（重なり次第でホンイツも併用）に据えるのが高打点かつ守備力も高い進行です。"
            )
            why_discard = (
                f"第一打は孤立役牌ではなく、他色の使いづらいバラ牌「{first_discard_names}」から切ります。"
                "役牌や端・字牌は重なった際の価値と単騎待ちの強さが高いため、中張の不要牌から整理するのがセオリーです。"
            )
            rejected = {
                "menzen": "両面が乏しくドラも少ないため、通常面子手でリーチしても愚形リーチのみになりがちです。",
                "honitsu": "ホンイツへの変化は残しつつも、現時点では対子数が多くチートイツ本線の方がはるかに現実的です。",
                "tanyao_balance": "么九牌・字牌の対子が多くタンヤオには不向きな構成です。",
            }
        else:
            headline = f"悪形＆安手はメンゼン不可！孤立字牌を残し他色バラ牌から切って{dom_ja}ホンイツへ"
            why_route = (
                f"両面ターツが{analysis.ryanmen_count}組しかないのに対し、愚形ターツが{analysis.gukei_total}組と苦しく、"
                f"普通に進めても「{analysis.menzen_score_label}」の苦しい愚形リーチになりがちです。"
                f"一方で{dom_ja}＋字牌が{analysis.dominant_with_honors}枚あるため、字牌を残してホンイツ（状況次第でチートイツも併用）へ向かうことで、"
                "鳴いて速度を補いつつ満貫級まで打点を引き上げられます。"
            )
            why_discard = (
                f"孤立した役牌・字牌から切ってしまうとホンイツの芽が消えます。まずは他色のバラ牌「{first_discard_names}」から処理し、"
                "字牌の重なりと染め手への伸びを最大限に残します。"
            )
            rejected = {
                "menzen": "両面がほぼ無く打点も安いため、素直にメンゼンで進めても愚形リーチのみで戦えません。",
                "chiitoitsu": "チートイツ変化は保険として見られますが、対子数より染め素材が揃っておりホンイツ本線が自然です。",
                "tanyao_balance": "他色のタンヤオ向け良形が乏しく、中張牌の孤立を抱えるよりホンイツに絞る方が打点効率に優れます。",
            }

    elif archetype == "C":
        trap_str = trap_yaku_name or "チャンタ・三色"
        headline = f"見た目が綺麗な「{trap_str}」の罠を回避！字牌を残して{dom_ja}ホンイツへ寄せる"
        why_route = (
            f"一見すると「{trap_str}」が狙えそうに見えますが、実際は{gukei_detail}といったピンポイント牌待ちの愚形ばかり（愚形{analysis.gukei_total}組 vs 両面{analysis.ryanmen_count}組）でアガリ率が極めて低い手牌です。"
            f"{dom_ja}＋字牌が{analysis.dominant_with_honors}枚揃っているため、無理に{trap_str}を追わず{dom_ja}のホンイツへ切り替えるのが実戦的です。"
        )
        why_discard = (
            f"第一打は字牌ではなく、{trap_str}への未練となる他色の苦しい数牌「{first_discard_names}」から払います。"
            "役牌・字牌を残すことで鳴きホンイツのルートと守備力を確保できます。"
        )
        rejected = {
            "menzen": f"{trap_str}は特定の1〜2種を引かないと完成せず、結局は愚形だらけの安手・後手になりやすい罠手です。",
            "chiitoitsu": "対子数が不足しており七対子よりホンイツの方が受け入れ・鳴きやすさともに優れます。",
            "tanyao_balance": "端牌（1・9）や字牌が多くタンヤオへ移行するメリットがありません。",
        }

    else:  # archetype == "D"
        headline = "ホンイツに決め打ちすぎず、強いくっつき牌を残すタンヤオ・バランス進行！"
        why_route = (
            f"{dom_ja}＋字牌は{analysis.dominant_with_honors}枚ありますが、手牌全体が中張牌（2〜8）中心でタンヤオ＆両面変化の種も豊富です。"
            "ここで他色の優秀なくっつき候補（3〜7）を早々に切ってホンイツへ決め打つと、好形タンヤオ・リーチのルートを自ら潰してしまいます。"
            "まずは不要な字牌・端牌から処理し、ツモ次第でタンヤオ仕掛け・メンゼン・ホンイツのいずれも選べる柔軟な構えが最適です。"
        )
        why_discard = (
            f"{keep_tiles_note or '他色の3〜7（強いくっつき候補牌）をしっかり残しつつ、'}"
            f"まずは不要な「{first_discard_names}」を切ることで、タンヤオ・両面変化とホンイツ変化のバランスを最大化できます。"
        )
        rejected = {
            "menzen": "メンゼンリーチの可能性は残しますが、赤やタンヤオ仕掛けも柔軟に使える手牌のためリーチ一辺倒に固定する必要はありません。",
            "honitsu": "染め手へ決め打って他色の3〜7を切ると、せっかくのタンヤオ・良形くっつきの受け入れを大きく失います。",
            "chiitoitsu": "対子手ではなく、中張牌のくっつきから面子手を伸ばす方がはるかに効率的です。",
        }

    return StructuredExplanation(
        headline=headline,
        shape_and_value_basis=shape_basis,
        why_this_route=why_route,
        why_this_discard=why_discard,
        rejected_routes=rejected,
        river_context_note=river_context_note,
    )
