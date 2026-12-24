import random
import uuid
from typing import Any, Dict, List, Optional, Tuple

from backend.ai_brain import evaluate_hand_with_ai
from backend.engine import analyze_hand_discards, calculate_shanten
from backend.nanikiru.shape_detector import (
    NANIKIRU_CATEGORIES,
    detect_nanikiru_tags,
    inspect_suit_clusters,
)
from backend.tiles import (
    get_dora_tile34,
    is_aka,
    tile136_to_dict,
    tile34_to_dict,
    tiles136_to_counts34,
    tiles136_to_hand_string,
)

WIND_NAMES_JA = ["東", "南", "西", "北"]
SEAT_NAMES_JA = ["自家", "下家", "対家", "上家"]


def _generate_realistic_scores(
    rng: random.Random,
    kyoku_index: int,
    force_context: Optional[str] = None,
) -> Tuple[List[int], str]:
    """合計100,000点の自然な4家点棒と点況カテゴリを返す"""
    mode = force_context
    if mode is None:
        if kyoku_index >= 6:
            mode = rng.choice(["close_all", "leading", "trailing", "close_all"])
        elif kyoku_index == 0:
            mode = rng.choice(["flat", "flat", "leading", "trailing"])
        else:
            mode = rng.choice(["flat", "leading", "trailing", "close_all"])

    if mode == "flat":
        deltas = [rng.randint(-25, 25) * 100 for _ in range(3)]
        scores = [25000 + d for d in deltas]
        scores.append(100000 - sum(scores))
        return scores, "flat"

    if mode == "leading":
        my = rng.randint(330, 420) * 100
        rem = 100000 - my
        s1 = rng.randint(210, min(290, rem - 300)) * 100
        s2 = rng.randint(150, min(240, rem - s1 - 100)) * 100
        s3 = 100000 - my - s1 - s2
        return [my, s1, s2, s3], "leading"

    if mode == "trailing":
        my = rng.randint(110, 195) * 100
        s1 = rng.randint(310, 390) * 100
        s2 = rng.randint(240, 300) * 100
        s3 = 100000 - my - s1 - s2
        if s3 < 8000:
            s1 -= (12000 - s3)
            s3 = 12000
        return [my, s1, s2, s3], "trailing"

    # close_all: 接戦（オーラス・南場向け）
    my = rng.randint(215, 285) * 100
    s1 = rng.randint(220, 290) * 100
    s2 = rng.randint(200, 275) * 100
    s3 = 100000 - my - s1 - s2
    if s3 < 15000:
        diff = 18000 - s3
        s1 -= diff
        s3 = 18000
    return [my, s1, s2, s3], "flat"


def _fast_sim_choose_discard(
    hand136: List[int],
    dora_t34: int,
    round_wind: int,
    seat_wind: int,
    visible34: List[int],
    bias_suit: Optional[int] = None,
    prefer_value: bool = False,
    rng: Optional[random.Random] = None,
) -> int:
    """
    配牌からの対局進行シミュレーション用の高速かつ自然な打牌選択。
    bias_suit を指定すると、その色を残しやすく自然な7枚形・10枚形へ進行する。
    """
    counts34 = tiles136_to_counts34(hand136)
    base_sh = calculate_shanten(counts34)

    yakuhai_set = {27 + (round_wind % 4), 27 + (seat_wind % 4), 31, 32, 33}
    best_tid = hand136[-1]
    best_val = -1e9

    seen_key = set()
    for tid in hand136:
        t34 = tid // 4
        aka = is_aka(tid)
        key = (t34, aka)
        if key in seen_key:
            continue
        seen_key.add(key)

        counts34[t34] -= 1
        sh = calculate_shanten(counts34)
        counts34[t34] += 1

        # 基本はシャンテン進行を最優先
        score = -sh * 220.0

        # 同シャンテン内での自然な切り順（オタ風→端牌→孤立牌→ドラ温存）
        if t34 >= 27:
            cnt = counts34[t34]
            if cnt == 1:
                score += 36.0 if t34 not in yakuhai_set else 18.0
            elif cnt == 2:
                score -= 22.0 if t34 in yakuhai_set else 8.0
            else:
                score -= 45.0
        else:
            s_idx = t34 // 9
            n = (t34 % 9) + 1
            # 孤立度
            adj = 0
            if n > 1:
                adj += counts34[t34 - 1]
            if n < 9:
                adj += counts34[t34 + 1]
            if n > 2:
                adj += 0.4 * counts34[t34 - 2]
            if n < 8:
                adj += 0.4 * counts34[t34 + 2]
            adj += 0.8 * (counts34[t34] - 1)

            if adj == 0:
                edge_bonus = 28.0 if n in (1, 9) else (16.0 if n in (2, 8) else 4.0)
                score += edge_bonus
            else:
                score -= adj * 12.0

            # 特定色を残して7枚形・10枚形を自然に育てるモード
            if bias_suit is not None:
                if s_idx == bias_suit:
                    score -= 130.0
                else:
                    score += 85.0

        # ドラ・赤ドラは残す
        if t34 == dora_t34:
            score -= 55.0 if prefer_value else 38.0
        if aka:
            score -= 45.0 if prefer_value else 32.0

        # 少しだけ揺らぎを入れて多様な局面を生成
        if rng is not None:
            score += rng.uniform(-3.5, 3.5)

        if score > best_val:
            best_val = score
            best_tid = tid

    return best_tid


def _compute_rankings(scores: List[int]) -> List[int]:
    """4家の現在順位 (1..4) を返す"""
    order = sorted(range(4), key=lambda s: (-scores[s], s))
    ranks = [1, 1, 1, 1]
    for r, s in enumerate(order, start=1):
        ranks[s] = r
    return ranks


def _score_situation_from_scores(scores: List[int], seat_wind: int) -> str:
    ranks = _compute_rankings(scores)
    my = scores[0]
    if ranks[0] == 1 and my >= 32000:
        return "leading"
    if ranks[0] == 4 and my <= 20000:
        return "trailing"
    if seat_wind == 0 and my >= 24000:
        return "dealer_attack"
    return "flat"


def simulate_real_game_nanikiru(
    target_tag: Optional[str] = None,
    rule_profile: str = "last_avoid",
    use_miai: bool = True,
    seed: Optional[int] = None,
    max_attempts: int = 36,
    strict_difficulty: bool = True,
) -> Dict[str, Any]:
    """
    136枚のランダム配牌から実際に4家でツモ・打牌・リーチを進めた途中局面を生成し、
    他家3人の河・自分の河・点数状況・局・本場・供託・ドラ表示牌をすべて含んだ
    実戦「何切る」問題を生成する。
    """
    rng = random.Random(seed)
    best_fallback: Optional[Dict[str, Any]] = None
    best_fallback_score = -1e9

    for attempt in range(max_attempts):
        # 局・本場・供託・点数状況を設定
        if target_tag == "score_context":
            kyoku_index = rng.choice([4, 5, 6, 7, 7])  # 南1〜オーラス中心
            scores, _ = _generate_realistic_scores(rng, kyoku_index, rng.choice(["leading", "trailing", "close_all"]))
        else:
            kyoku_index = rng.randint(0, 7)
            scores, _ = _generate_realistic_scores(rng, kyoku_index)

        round_wind = kyoku_index // 4
        kyoku_num = (kyoku_index % 4) + 1
        dealer_seat = rng.randint(0, 3)
        seat_wind = (0 - dealer_seat) % 4
        honba = rng.choices([0, 1, 2], weights=[65, 25, 10])[0]
        riichi_sticks = rng.choices([0, 1, 2], weights=[72, 22, 6])[0]

        # 136枚牌山シャッフル＆配牌
        wall = list(range(136))
        rng.shuffle(wall)
        dead_wall = wall[:14]
        live_wall = wall[14:]
        dora_ind136 = dead_wall[4]
        dora_t34 = get_dora_tile34(dora_ind136 // 4)

        hands: List[List[int]] = [sorted(live_wall[s * 13:(s + 1) * 13]) for s in range(4)]
        initial_hands = [list(h) for h in hands]
        wall_pos = 52

        # ターゲット形に応じた自然な打ち回しバイアス（配牌自体は100%ランダム！）
        counts0 = tiles136_to_counts34(hands[0])
        suit_totals = [sum(counts0[s * 9:(s + 1) * 9]) for s in range(3)]
        dom_suit = max(range(3), key=lambda s: suit_totals[s])

        bias_suit0: Optional[int] = None
        if target_tag == "shape_10":
            # 10枚形を目指す時は配牌で最多色が5枚以上の局から自然に染め気味に進める
            if suit_totals[dom_suit] < 5 and attempt < max_attempts - 6:
                continue
            bias_suit0 = dom_suit
        elif target_tag == "shape_7":
            if suit_totals[dom_suit] < 4 and attempt < max_attempts - 6:
                continue
            bias_suit0 = dom_suit

        if target_tag == "push_fold":
            target_turn = rng.randint(7, 11)
        elif target_tag == "shape_10":
            target_turn = rng.randint(6, 11)
        elif target_tag == "shape_7":
            target_turn = rng.randint(5, 10)
        else:
            target_turn = rng.randint(4, 10)

        rivers: List[List[Dict[str, Any]]] = [[], [], [], []]
        is_riichi = [False, False, False, False]
        riichi_turn: List[Optional[int]] = [None, None, None, None]
        visible34 = [0] * 34
        visible34[dora_ind136 // 4] += 1

        # MJAIフルコンテキスト用の実戦イベント履歴
        paifu_events: List[Dict[str, Any]] = []
        scores_start = list(scores)

        cur_seat = dealer_seat
        self_turns_done = 0
        reached_snapshot = False
        drawn_tile_self: Optional[int] = None

        while wall_pos < len(live_wall) - 4:
            drawn = live_wall[wall_pos]
            wall_pos += 1
            hands[cur_seat].append(drawn)
            paifu_events.append({"type": "tsumo", "seat": cur_seat, "tile136": drawn})

            if cur_seat == 0:
                self_turns_done += 1
                sh0 = calculate_shanten(tiles136_to_counts34(hands[0]))
                # もしアガっていたらこの局はやり直し
                if sh0 < 0:
                    break

                # スナップショット到達判定
                want_stop = self_turns_done >= target_turn
                if target_tag == "push_fold":
                    want_stop = want_stop and any(is_riichi[1:])
                    if self_turns_done >= 12:
                        want_stop = True
                elif target_tag == "shape_10":
                    cl = inspect_suit_clusters(tiles136_to_counts34(hands[0]))
                    want_stop = (bool(cl["shape_10_examples"]) and self_turns_done >= 4) or self_turns_done >= 12
                elif target_tag == "shape_7":
                    cl = inspect_suit_clusters(tiles136_to_counts34(hands[0]))
                    want_stop = (bool(cl["shape_7_examples"]) and sh0 <= 2 and self_turns_done >= 4) or self_turns_done >= 11
                elif target_tag == "shape_4":
                    cl = inspect_suit_clusters(tiles136_to_counts34(hands[0]))
                    want_stop = (bool(cl["shape_4_examples"]) and sh0 <= 2 and self_turns_done >= 4) or self_turns_done >= 10

                if want_stop and sh0 in (0, 1, 2):
                    reached_snapshot = True
                    drawn_tile_self = drawn
                    break

                # 自家がまだ進める場合は自然に打牌
                disc = _fast_sim_choose_discard(
                    hands[0],
                    dora_t34=dora_t34,
                    round_wind=round_wind,
                    seat_wind=seat_wind,
                    visible34=visible34,
                    bias_suit=bias_suit0,
                    prefer_value=(target_tag == "speed_vs_value"),
                    rng=rng,
                )
                is_tg = (disc == drawn)
                hands[0].remove(disc)
                hands[0].sort()
                visible34[disc // 4] = min(4, visible34[disc // 4] + 1)
                rivers[0].append({
                    "tile136": disc,
                    "tile": tile136_to_dict(disc),
                    "turn": len(rivers[0]) + 1,
                    "is_tsumogiri": is_tg,
                    "is_riichi": False,
                })
                paifu_events.append({
                    "type": "dahai",
                    "seat": 0,
                    "tile136": disc,
                    "is_tsumogiri": is_tg,
                    "is_riichi": False,
                })
            else:
                # 他家（1..3）の打牌と自然なリーチ宣言
                s_wind = (cur_seat - dealer_seat) % 4
                if is_riichi[cur_seat]:
                    disc = drawn
                    is_tg = True
                    decl_riichi = False
                else:
                    sh_opp = calculate_shanten(tiles136_to_counts34(hands[cur_seat]))
                    if sh_opp < 0:
                        # ロン・ツモで終わる前に別牌を切って局続行（スナップショット生成優先）
                        disc = drawn
                    else:
                        disc = _fast_sim_choose_discard(
                            hands[cur_seat],
                            dora_t34=dora_t34,
                            round_wind=round_wind,
                            seat_wind=s_wind,
                            visible34=visible34,
                            rng=rng,
                        )
                    is_tg = (disc == drawn)
                    # リーチ判定: テンパイした時（またはpush_foldターゲットで6巡目以降の好機）
                    rem_counts = tiles136_to_counts34([t for t in hands[cur_seat] if t != disc])
                    sh_after = calculate_shanten(rem_counts)
                    decl_riichi = False
                    if scores[cur_seat] >= 1000 and len(rivers[cur_seat]) >= 4:
                        if sh_after == 0 and (target_tag == "push_fold" or rng.random() < 0.72):
                            decl_riichi = True
                        elif (
                            target_tag == "push_fold"
                            and not any(is_riichi[1:])
                            and len(rivers[cur_seat]) >= 6
                            and sh_after <= 1
                            and rng.random() < 0.55
                        ):
                            decl_riichi = True

                hands[cur_seat].remove(disc)
                hands[cur_seat].sort()
                visible34[disc // 4] = min(4, visible34[disc // 4] + 1)
                if decl_riichi:
                    is_riichi[cur_seat] = True
                    riichi_turn[cur_seat] = len(rivers[cur_seat]) + 1
                    scores[cur_seat] -= 1000
                    riichi_sticks += 1
                rivers[cur_seat].append({
                    "tile136": disc,
                    "tile": tile136_to_dict(disc),
                    "turn": len(rivers[cur_seat]) + 1,
                    "is_tsumogiri": is_tg,
                    "is_riichi": decl_riichi,
                })
                paifu_events.append({
                    "type": "dahai",
                    "seat": cur_seat,
                    "tile136": disc,
                    "is_tsumogiri": is_tg,
                    "is_riichi": decl_riichi,
                })

            cur_seat = (cur_seat + 1) % 4

        if not reached_snapshot or len(hands[0]) != 14:
            continue

        # 自分手牌を理牌しつつ直近ツモ牌を保持
        hand_sorted = sorted(hands[0])

        # opponents 情報（ai_brain / miai_engine 互換形式）
        opponents: List[Dict[str, Any]] = []
        for s in (1, 2, 3):
            s_wind = (s - dealer_seat) % 4
            rv_tiles = [d["tile136"] for d in rivers[s]]
            safe34 = [t // 4 for t in rv_tiles]
            opponents.append({
                "seat": s,
                "name": f"{SEAT_NAMES_JA[s]}（{WIND_NAMES_JA[s_wind]}家{'・リーチ' if is_riichi[s] else ''}）",
                "short_name": SEAT_NAMES_JA[s],
                "wind": s_wind,
                "wind_name": WIND_NAMES_JA[s_wind],
                "score": scores[s],
                "is_riichi": is_riichi[s],
                "riichi_turn": riichi_turn[s],
                "discards": rv_tiles,
                "river": rivers[s],
                "safe_tiles34": safe34,
                "melds": [],
            })

        score_sit = _score_situation_from_scores(scores, seat_wind)

        # まず高速スクリーニング (use_miai=False: 数ms) でターゲット形・難易度・非自明性を確認し、
        # 合格候補にのみフルコンテキスト MIAI 推論を実行して生成を10倍高速化する
        fast_eval = evaluate_hand_with_ai(
            tiles136=hand_sorted,
            dora_indicators136=[dora_ind136],
            visible34=visible34,
            opponents=opponents,
            round_wind=round_wind,
            seat_wind=seat_wind,
            turn=self_turns_done,
            score_situation=score_sit,
            rule_profile=rule_profile,
            use_miai=False,
        )
        fast_tags = detect_nanikiru_tags(
            tiles136=hand_sorted,
            ai_analysis=fast_eval,
            opponents=opponents,
            round_wind=round_wind,
            kyoku_index=kyoku_index,
            scores=scores,
        )
        f_cands = fast_eval.get("candidates") or []
        f_best = f_cands[0] if f_cands else None
        f_sec = f_cands[1] if len(f_cands) >= 2 else None
        if not f_best or not f_sec:
            continue

        f_top_prob = float(f_best.get("ai_prob", 100.0))
        f_sec_prob = float(f_sec.get("ai_prob", 0.0))
        f_ev_gap = float(f_best.get("ev_score", 0.0)) - float(f_sec.get("ev_score", 0.0))
        f_trivial_honor = f_best["tile"]["tile34"] >= 27 and f_top_prob >= 85.0 and f_ev_gap >= 75.0
        fast_meets_tag = (target_tag is None) or (target_tag in fast_tags["tags"])
        fast_meets_diff = (not strict_difficulty) or (
            not f_trivial_honor
            and (f_sec_prob >= 10.0 or f_ev_gap <= 65.0 or target_tag in ("shape_10", "shape_7", "push_fold"))
        )
        if attempt < max_attempts - 3 and not (fast_meets_tag and fast_meets_diff):
            continue

        # 本命候補のみフルコンテキスト MIAI 推論（ローカル利用可能時）を実行
        miai_res = None
        if use_miai:
            try:
                from backend.miai_engine import (
                    MiaiTableManager,
                    is_miai_available,
                    rule_profile_to_miai_bot,
                )
                if is_miai_available():
                    round_paifu = {
                        "kyoku_index": kyoku_index,
                        "dealer_seat": dealer_seat,
                        "honba": honba,
                        "riichi_sticks": riichi_sticks,
                        "scores_start": scores_start,
                        "dora_indicators": [dora_ind136],
                        "initial_hands": initial_hands,
                        "events": paifu_events,
                    }
                    m_key, bot_id = rule_profile_to_miai_bot(rule_profile)
                    tbl = MiaiTableManager()
                    try:
                        miai_res = tbl.evaluate_seat(
                            round_paifu=round_paifu,
                            seat=0,
                            model_key=m_key,
                            bot_id=bot_id,
                            east_only=False,
                            with_outcome=True,
                        )
                    finally:
                        tbl.reset_round()
            except Exception:
                miai_res = None

        ai_eval = (
            evaluate_hand_with_ai(
                tiles136=hand_sorted,
                dora_indicators136=[dora_ind136],
                visible34=visible34,
                opponents=opponents,
                round_wind=round_wind,
                seat_wind=seat_wind,
                turn=self_turns_done,
                score_situation=score_sit,
                rule_profile=rule_profile,
                miai_result=miai_res,
                use_miai=use_miai,
                from_live_session=bool(miai_res is not None),
            )
            if use_miai
            else fast_eval
        )

        tag_info = detect_nanikiru_tags(
            tiles136=hand_sorted,
            ai_analysis=ai_eval,
            opponents=opponents,
            round_wind=round_wind,
            kyoku_index=kyoku_index,
            scores=scores,
        )

        # 問題の「面白さ・難易度」スコアを計算（簡単すぎる1択問題を除外）
        cands = ai_eval.get("candidates") or []
        best_c = cands[0] if cands else None
        second_c = cands[1] if len(cands) >= 2 else None
        if not best_c or not second_c:
            continue

        top_prob = float(best_c.get("ai_prob", 100.0))
        sec_prob = float(second_c.get("ai_prob", 0.0))
        ev_gap = float(best_c.get("ev_score", 0.0)) - float(second_c.get("ev_score", 0.0))
        # 孤立オタ風を切るだけの単純問題はスコアを下げる
        best_t34 = best_c["tile"]["tile34"]
        is_trivial_honor = best_t34 >= 27 and top_prob >= 88.0 and ev_gap >= 85.0

        interesting_score = 0.0
        if target_tag and target_tag in tag_info["tags"]:
            interesting_score += 120.0
        if not is_trivial_honor:
            interesting_score += 45.0
        if sec_prob >= 12.0 or ev_gap <= 55.0:
            interesting_score += 35.0
        if best_c.get("shanten_after", 9) <= 1:
            interesting_score += 20.0
        if any(o["is_riichi"] for o in opponents):
            interesting_score += 12.0

        ranks = _compute_rankings(scores)
        round_label = f"{'東' if round_wind == 0 else '南'}{kyoku_num}局"
        if kyoku_index == 7:
            round_label = "南4局（オーラス）"
        primary_meta = NANIKIRU_CATEGORIES.get(tag_info["primary_tag"], {})
        shape_note_str = f"（{' / '.join(tag_info['shape_notes'])}）" if tag_info["shape_notes"] else ""
        title = f"実戦何切る：{primary_meta.get('label', '総合判断')}{shape_note_str}"

        players_table = [
            {
                "seat": 0,
                "name": f"自家（{WIND_NAMES_JA[seat_wind]}家）",
                "short_name": "自家",
                "wind": seat_wind,
                "wind_name": WIND_NAMES_JA[seat_wind],
                "score": scores[0],
                "rank": ranks[0],
                "is_dealer": (seat_wind == 0),
                "is_riichi": False,
                "river": rivers[0],
                "melds": [],
            }
        ]
        for opp in opponents:
            s = opp["seat"]
            players_table.append({
                "seat": s,
                "name": opp["name"],
                "short_name": opp["short_name"],
                "wind": opp["wind"],
                "wind_name": opp["wind_name"],
                "score": opp["score"],
                "rank": ranks[s],
                "is_dealer": (opp["wind"] == 0),
                "is_riichi": opp["is_riichi"],
                "riichi_turn": opp["riichi_turn"],
                "river": opp["river"],
                "melds": opp["melds"],
            })

        payload: Dict[str, Any] = {
            "problem_id": f"nk_live_{uuid.uuid4().hex[:10]}",
            "source": "simulated",
            "title": title,
            "category": primary_meta.get("label", "実戦総合"),
            "primary_tag": tag_info["primary_tag"],
            "tags": tag_info["tags"],
            "shape_notes": tag_info["shape_notes"],
            "difficulty": tag_info["difficulty"],
            "round_label": round_label,
            "kyoku_index": kyoku_index,
            "round_wind": round_wind,
            "seat_wind": seat_wind,
            "dealer_seat": dealer_seat,
            "honba": honba,
            "riichi_sticks": riichi_sticks,
            "turn": self_turns_done,
            "scores": scores,
            "my_rank": ranks[0],
            "score_situation": score_sit,
            "hand_str": tiles136_to_hand_string(hand_sorted),
            "hand": [tile136_to_dict(t) for t in hand_sorted],
            "drawn_tile": tile136_to_dict(drawn_tile_self) if drawn_tile_self is not None else None,
            "dora_indicators": [tile136_to_dict(dora_ind136)],
            "dora_tiles": [tile34_to_dict(dora_t34)],
            "players": players_table,
            "opponents": opponents,
            "hint": "",
            "analysis": ai_eval,
            # バンク保存・再評価用の軽量生データ
            "_raw_sim": {
                "kyoku_index": kyoku_index,
                "dealer_seat": dealer_seat,
                "honba": honba,
                "riichi_sticks": riichi_sticks,
                "scores_start": scores_start,
                "dora_indicators": [dora_ind136],
                "initial_hands": initial_hands,
                "events": paifu_events,
            },
        }

        if interesting_score > best_fallback_score:
            best_fallback_score = interesting_score
            best_fallback = payload

        # 合格ラインに達したら即採用
        meets_tag = (target_tag is None) or (target_tag in tag_info["tags"])
        meets_diff = (not strict_difficulty) or (not is_trivial_honor and (sec_prob >= 10.0 or ev_gap <= 65.0 or target_tag in ("shape_10", "shape_7", "push_fold")))
        if meets_tag and meets_diff:
            return payload

    assert best_fallback is not None
    return best_fallback
