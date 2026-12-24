"""
100% MIAI (Mikiri v2612) 4人実戦対局シミュレーション（途中打牌・リーチ・最終評価すべて本物の MIAI）から
500問の高難度・実戦「何切る問題バンク」 (backend/nanikiru_bank.json.gz) を並列生成する高速スクリプト。

高速化のポイント:
- 4席すべてにステートフル MikiriMjaiSession を張り、毎巡の重い UI/2-step 計算を省いて
  増分 feed のみで100%本物の MIAI 4人対局を進行。
- 4席すべてのツモ番(4〜13巡目)から悩ましい局面を抽出し、自家視点(seat 0)へ座席回転して収録。
- 採用局面のみ詳細解析 (evaluate_hand_with_ai) + 対プロファイル (MIAI-C / MIAI-A) を算出。
- 超軽量コンパクト配列 + gzip 圧縮により 500問でも ~700KB〜1.1MB に収まる。
"""

import concurrent.futures
import gzip
import json
import os
import random
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend.engine import calculate_shanten
from backend.nanikiru.bank import BANK_GZ_PATH, BANK_PATH
from backend.nanikiru.shape_detector import NANIKIRU_CATEGORIES, detect_nanikiru_tags
from backend.nanikiru.simulator import (
    SEAT_NAMES_JA,
    WIND_NAMES_JA,
    _compute_rankings,
    _generate_realistic_scores,
    _score_situation_from_scores,
)
from backend.tiles import (
    get_dora_tile34,
    is_aka,
    tile136_to_dict,
    tiles136_to_counts34,
    tiles136_to_hand_string,
)


def _pack_analysis(ai_eval: Dict[str, Any]) -> Dict[str, Any]:
    cands_c = []
    for c in (ai_eval.get("candidates") or [])[:12]:
        t = c["tile"]
        saf = c.get("safety") or {}
        uk_list = [[int(u["tile"]["tile34"]), int(u.get("remaining", 0))] for u in (c.get("ukeire_tiles") or [])[:8]]
        cands_c.append([
            int(t["id"]),
            int(c.get("rank", 1)),
            round(float(c.get("ai_prob", 0.0)), 1),
            round(float(c.get("ev_score", 0.0)), 1),
            round(float(c["miai_pt"]), 3) if c.get("miai_pt") is not None else None,
            round(float(c["miai_pt_loss"]), 3) if c.get("miai_pt_loss") is not None else None,
            int(c.get("shanten_after", 1)),
            int(c.get("ukeire_types", 0)),
            int(c.get("ukeire_count", 0)),
            round(float(c.get("good_shape_rate", 0.0)), 1),
            int(c.get("est_points", 0)),
            round(float(saf.get("danger_pct", 0.0)), 1),
            str(saf.get("safety_tag", "普通")),
            list(c.get("tags") or [])[:4],
            uk_list,
        ])
    return {
        "e": ai_eval.get("engine", "MIAI (Mikiri v2612)"),
        "b": ai_eval.get("miai_bot"),
        "rp": ai_eval.get("rule_profile", "last_avoid"),
        "sh": int(ai_eval.get("current_shanten", 1)),
        "cands_c": cands_c,
        "cm": ai_eval.get("commentary", ""),
        "fa": (ai_eval.get("focus_advices") or [])[:3],
        "ra": ai_eval.get("riichi_advice"),
    }


def _find_matching_tile136(hand136: List[int], pai_mjai: str, mjai_to_t34_aka) -> int:
    t34, aka = mjai_to_t34_aka(pai_mjai)
    for tid in hand136:
        if (tid // 4) == t34 and is_aka(tid) == aka:
            return tid
    for tid in hand136:
        if (tid // 4) == t34:
            return tid
    return hand136[-1]


def _worker_run_fast_miai_4p(args: Tuple[int, int, int]) -> List[Dict[str, Any]]:
    """
    軽量ステートフル 4席 MIAI 実戦対局ループ:
    全4家の途中打牌・リーチを 100% 本物の MIAI で進め、4席すべての4〜13巡目から
    悩ましい実戦何切る局面を抽出する。
    """
    worker_id, base_seed, target_count = args
    os.environ["OMP_NUM_THREADS"] = "2"
    os.environ["MKL_NUM_THREADS"] = "2"

    from backend.ai_brain import evaluate_hand_with_ai
    from backend.miai_engine import (
        _RUNTIME,
        _run_tail_events,
        build_private_mjai_events_from_round,
        is_miai_available,
        mjai_to_tile34_aka,
        parse_miai_step_result,
        tile136_to_mjai,
    )

    assert is_miai_available(), "MIAI runtime must be available"
    actual_key, model_4p = _RUNTIME.get_model("4p")
    rng = random.Random(base_seed)

    collected: List[Dict[str, Any]] = []
    seen_hands = set()
    rounds_played = 0
    max_rounds = target_count * 2 + 60

    while len(collected) < target_count and rounds_played < max_rounds:
        rounds_played += 1

        kyoku_index = rng.randint(0, 7)
        round_wind = kyoku_index // 4
        kyoku_num = (kyoku_index % 4) + 1
        dealer_seat = rng.randint(0, 3)
        honba = rng.choices([0, 1, 2], weights=[62, 28, 10])[0]
        riichi_sticks = rng.choices([0, 1, 2], weights=[72, 22, 6])[0]
        scores, _ = _generate_realistic_scores(rng, kyoku_index)
        scores_start = list(scores)

        wall = list(range(136))
        rng.shuffle(wall)
        dead_wall = wall[:14]
        live_wall = wall[14:]
        dora_ind136 = dead_wall[4]

        hands: List[List[int]] = [sorted(live_wall[s * 13:(s + 1) * 13]) for s in range(4)]
        initial_hands = [list(h) for h in hands]
        wall_pos = 52

        rivers: List[List[Dict[str, Any]]] = [[], [], [], []]
        is_riichi = [False, False, False, False]
        riichi_turn: List[Optional[int]] = [None, None, None, None]
        visible34 = [0] * 34
        visible34[dora_ind136 // 4] += 1

        # 4席すべてを MIAI-C (ラス回避) / MIAI-A (トップ取り) にして全4席から抽出効率を最大化
        seat_bots = ["C", "A", "C", "A"]
        if rounds_played % 2 == 1:
            seat_bots = ["A", "C", "A", "C"]

        # 一部の局(約15%)は最多色5枚以上の席で染め進行を試みて10枚形も自然確保
        flush_seat: Optional[int] = None
        flush_suit: Optional[int] = None
        if rounds_played % 6 == 0:
            for s_chk in range(4):
                c_chk = tiles136_to_counts34(hands[s_chk])
                s_tots = [sum(c_chk[i * 9:(i + 1) * 9]) for i in range(3)]
                bs = max(range(3), key=lambda i: s_tots[i])
                if s_tots[bs] >= 5:
                    flush_seat = s_chk
                    flush_suit = bs
                    break

        # 4席分のステートフル MikiriMjaiSession を初期化
        sessions = [
            model_4p.new_mjai_session(seat=s, bot=seat_bots[s], east_only=False, top_k=128)
            for s in range(4)
        ]
        pending_events: List[List[Dict[str, Any]]] = [[] for _ in range(4)]
        paifu_events: List[Dict[str, Any]] = []

        bakaze = WIND_NAMES_JA[round_wind]
        bakaze_mjai = ["E", "S", "W", "N"][round_wind]
        dora_mjai = tile136_to_mjai(dora_ind136)

        for s in range(4):
            tehais = [
                [tile136_to_mjai(t) for t in hands[k]] if k == s else ["?"] * 13
                for k in range(4)
            ]
            pending_events[s].extend([
                {"type": "start_game"},
                {
                    "type": "start_kyoku",
                    "bakaze": bakaze_mjai,
                    "dora_marker": dora_mjai,
                    "kyoku": kyoku_num,
                    "honba": honba,
                    "kyotaku": riichi_sticks,
                    "oya": dealer_seat,
                    "scores": scores_start,
                    "tehais": tehais,
                },
            ])

        cur_seat = dealer_seat
        pending_reach_actor: Optional[int] = None
        picked_in_round = 0
        last_picked_turn_by_seat = [-99, -99, -99, -99]

        try:
            while wall_pos < len(live_wall) - 4 and len(collected) < target_count:
                # 直前リーチがロンされずに進んだので reach_accepted を全席へ積む
                if pending_reach_actor is not None:
                    ra_ev = {"type": "reach_accepted", "actor": pending_reach_actor}
                    for s in range(4):
                        pending_events[s].append(ra_ev)
                    pending_reach_actor = None

                drawn = live_wall[wall_pos]
                wall_pos += 1
                hands[cur_seat].append(drawn)
                paifu_events.append({"type": "tsumo", "seat": cur_seat, "tile136": drawn})

                for s in range(4):
                    pending_events[s].append({
                        "type": "tsumo",
                        "actor": cur_seat,
                        "pai": tile136_to_mjai(drawn) if s == cur_seat else "?",
                    })

                cur_turn = len(rivers[cur_seat]) + 1
                # リーチ済みなら即ツモ切り（推論不要で超高速！）
                if is_riichi[cur_seat]:
                    sh_now = calculate_shanten(tiles136_to_counts34(hands[cur_seat]))
                    if sh_now < 0:
                        break  # ツモ和了で局終了
                    disc_tid = drawn
                    is_tg = True
                    decl_riichi = False
                else:
                    sh_now = calculate_shanten(tiles136_to_counts34(hands[cur_seat]))
                    if sh_now < 0:
                        break  # ツモ和了で局終了

                    # 自席のステートフル MIAI セッションへ増分イベントを feed して打牌決定！
                    ev_buf = pending_events[cur_seat]
                    pending_events[cur_seat] = []

                    want_check = (
                        4 <= cur_turn <= 13
                        and picked_in_round < 6
                        and (cur_turn - last_picked_turn_by_seat[cur_seat]) >= 2
                        and sh_now in (0, 1, 2)
                    )

                    if want_check and len(ev_buf) > 1:
                        sessions[cur_seat].feed(ev_buf[:-1], with_outcome=False)
                        raw_step = sessions[cur_seat].feed(ev_buf[-1], with_outcome=True)
                    else:
                        raw_step = sessions[cur_seat].feed(ev_buf, with_outcome=want_check)

                    parsed_step = parse_miai_step_result(raw_step, actual_key, seat_bots[cur_seat])
                    d_map = parsed_step.get("discard_by_key") or {}

                    # MIAI の選択打牌を決定
                    reply = raw_step.get("reply") or {}
                    rtype = reply.get("type", "")
                    decl_riichi = False
                    if rtype == "hora":
                        break
                    elif rtype == "reach":
                        decl_riichi = True
                        r_sum = parsed_step.get("riichi_summary") or {}
                        best_pai = r_sum.get("best_reach_pai")
                        if best_pai:
                            disc_tid = _find_matching_tile136(hands[cur_seat], best_pai, mjai_to_tile34_aka)
                        elif d_map:
                            top_e = max(d_map.values(), key=lambda x: x["riichi_prob"])
                            disc_tid = next(
                                (t for t in hands[cur_seat] if (t // 4) == top_e["tile34"] and is_aka(t) == top_e["aka"]),
                                hands[cur_seat][-1],
                            )
                        else:
                            disc_tid = drawn
                    elif rtype == "dahai" and reply.get("pai"):
                        disc_tid = _find_matching_tile136(hands[cur_seat], reply["pai"], mjai_to_tile34_aka)
                    elif d_map:
                        top_e = max(d_map.values(), key=lambda x: x["total_prob"])
                        disc_tid = next(
                            (t for t in hands[cur_seat] if (t // 4) == top_e["tile34"] and is_aka(t) == top_e["aka"]),
                            hands[cur_seat][-1],
                        )
                    else:
                        disc_tid = drawn

                    # 悩ましい良問候補チェック（want_check 時のみ）
                    if want_check and len(d_map) >= 2:
                        sorted_d = sorted(d_map.values(), key=lambda x: -x["total_prob"])
                        top_p = sorted_d[0]["total_prob"] * 100.0
                        sec_p = sorted_d[1]["total_prob"] * 100.0
                        top_t34 = sorted_d[0]["tile34"]
                        is_trivial_honor = top_t34 >= 27 and top_p >= 83.0
                        has_opp_r = any(is_riichi[k] for k in range(4) if k != cur_seat)
                        hand_sorted = sorted(hands[cur_seat])
                        h_key = (tiles136_to_hand_string(hand_sorted), dora_ind136 // 4)

                        if not is_trivial_honor and h_key not in seen_hands and (sec_p >= 12.0 or has_opp_r):
                            # viewer=cur_seat を自家(seat 0)として座席回転し、フル実戦データを構築
                            rot_scores = [scores[(cur_seat + off) % 4] for off in range(4)]
                            rot_ranks = _compute_rankings(rot_scores)
                            my_wind = (cur_seat - dealer_seat) % 4
                            rot_dealer = (dealer_seat - cur_seat) % 4

                            players_compact: List[Dict[str, Any]] = []
                            opponents: List[Dict[str, Any]] = []
                            for off in range(4):
                                orig_s = (cur_seat + off) % 4
                                s_wind = (orig_s - dealer_seat) % 4
                                rv_c = [
                                    {"t": int(d["tile136"]), "tg": bool(d["is_tsumogiri"]), "r": bool(d["is_riichi"])}
                                    for d in rivers[orig_s]
                                ]
                                p_name = f"{SEAT_NAMES_JA[off]}（{WIND_NAMES_JA[s_wind]}家{'・リーチ' if is_riichi[orig_s] else ''}）"
                                players_compact.append({
                                    "seat": off,
                                    "name": p_name,
                                    "short_name": SEAT_NAMES_JA[off],
                                    "wind": s_wind,
                                    "wind_name": WIND_NAMES_JA[s_wind],
                                    "score": int(scores[orig_s]),
                                    "rank": rot_ranks[off],
                                    "is_dealer": (s_wind == 0),
                                    "is_riichi": bool(is_riichi[orig_s]),
                                    "riichi_turn": riichi_turn[orig_s],
                                    "river": rv_c,
                                    "melds": [],
                                })
                                if off > 0:
                                    d_ids = [int(d["tile136"]) for d in rivers[orig_s]]
                                    opponents.append({
                                        "seat": off,
                                        "name": p_name,
                                        "short_name": SEAT_NAMES_JA[off],
                                        "wind": s_wind,
                                        "wind_name": WIND_NAMES_JA[s_wind],
                                        "score": int(scores[orig_s]),
                                        "is_riichi": bool(is_riichi[orig_s]),
                                        "riichi_turn": riichi_turn[orig_s],
                                        "discards": d_ids,
                                        "river": rivers[orig_s],
                                        "safe_tiles34": [t // 4 for t in d_ids],
                                        "melds": [],
                                    })

                            cur_rp = "last_avoid" if seat_bots[cur_seat] == "C" else "top_prize"
                            other_rp = "top_prize" if cur_rp == "last_avoid" else "last_avoid"
                            other_bot = "A" if other_rp == "top_prize" else "C"
                            score_sit = _score_situation_from_scores(rot_scores, my_wind)

                            eval_cur = evaluate_hand_with_ai(
                                tiles136=hand_sorted,
                                dora_indicators136=[dora_ind136],
                                visible34=list(visible34),
                                opponents=opponents,
                                round_wind=round_wind,
                                seat_wind=my_wind,
                                turn=cur_turn,
                                score_situation=score_sit,
                                rule_profile=cur_rp,
                                miai_result=parsed_step,
                                use_miai=True,
                                from_live_session=True,
                            )

                            tag_info = detect_nanikiru_tags(
                                tiles136=hand_sorted,
                                ai_analysis=eval_cur,
                                opponents=opponents,
                                round_wind=round_wind,
                                kyoku_index=kyoku_index,
                                scores=rot_scores,
                            )

                            # もう一方のプロファイル (MIAI-A or MIAI-C) を tail_frames=4 で高速フルコンテキスト評価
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
                            other_events = build_private_mjai_events_from_round(round_paifu, viewer_seat=cur_seat)
                            miai_other = _run_tail_events(
                                model_4p,
                                actual_key=actual_key,
                                bot_id=other_bot,
                                viewer=cur_seat,
                                events=other_events,
                                tail_frames=3,
                            )
                            eval_other = evaluate_hand_with_ai(
                                tiles136=hand_sorted,
                                dora_indicators136=[dora_ind136],
                                visible34=list(visible34),
                                opponents=opponents,
                                round_wind=round_wind,
                                seat_wind=my_wind,
                                turn=cur_turn,
                                score_situation=score_sit,
                                rule_profile=other_rp,
                                miai_result=miai_other,
                                use_miai=True,
                                from_live_session=bool(miai_other is not None),
                            )

                            eval_last = eval_cur if cur_rp == "last_avoid" else eval_other
                            eval_top = eval_cur if cur_rp == "top_prize" else eval_other

                            round_label = f"{'東' if round_wind == 0 else '南'}{kyoku_num}局"
                            if kyoku_index == 7:
                                round_label = "南4局（オーラス）"
                            p_meta = NANIKIRU_CATEGORIES.get(tag_info["primary_tag"], {})
                            shape_note_str = f"（{' / '.join(tag_info['shape_notes'])}）" if tag_info["shape_notes"] else ""
                            title = f"MIAI実戦何切る：{p_meta.get('label', '総合判断')}{shape_note_str}"

                            seen_hands.add(h_key)
                            collected.append({
                                "source": "miai_4p_sim",
                                "title": title,
                                "category": p_meta.get("label", "実戦総合"),
                                "primary_tag": tag_info["primary_tag"],
                                "tags": tag_info["tags"],
                                "shape_notes": tag_info["shape_notes"],
                                "difficulty": tag_info["difficulty"],
                                "round_label": round_label,
                                "kyoku_index": kyoku_index,
                                "round_wind": round_wind,
                                "seat_wind": my_wind,
                                "dealer_seat": rot_dealer,
                                "honba": honba,
                                "riichi_sticks": riichi_sticks,
                                "turn": cur_turn,
                                "scores": rot_scores,
                                "my_rank": rot_ranks[0],
                                "score_situation": score_sit,
                                "hand_str": tiles136_to_hand_string(hand_sorted),
                                "hand136": hand_sorted,
                                "drawn_tile136": int(drawn),
                                "dora_indicators136": [int(dora_ind136)],
                                "dora_tiles34": [get_dora_tile34(int(dora_ind136) // 4)],
                                "players_compact": players_compact,
                                "analyses": {
                                    "last_avoid": _pack_analysis(eval_last),
                                    "top_prize": _pack_analysis(eval_top),
                                },
                            })
                            picked_in_round += 1
                            last_picked_turn_by_seat[cur_seat] = cur_turn
                            if len(collected) % 15 == 0:
                                print(f"    [W{worker_id}] {len(collected)}/{target_count} (rounds={rounds_played})", flush=True)

                    # 10枚形育成局の指定席のみ序盤(〜7巡)は他色候補を優先して自然な10枚形へ進行
                    if flush_seat == cur_seat and flush_suit is not None and cur_turn <= 7 and not decl_riichi and d_map:
                        off_entries = [
                            e for e in sorted(d_map.values(), key=lambda x: -x["total_prob"])
                            if e["tile34"] < 27 and (e["tile34"] // 9) != flush_suit
                        ]
                        if off_entries:
                            oe = off_entries[0]
                            disc_tid = next(
                                (t for t in hands[cur_seat] if (t // 4) == oe["tile34"] and is_aka(t) == oe["aka"]),
                                disc_tid,
                            )

                    is_tg = (disc_tid == drawn)
                    # リーチ合法チェック（点数1000以上・残り13枚でテンパイ）
                    if decl_riichi:
                        rem_c = tiles136_to_counts34([t for t in hands[cur_seat] if t != disc_tid])
                        if scores[cur_seat] < 1000 or calculate_shanten(rem_c) != 0:
                            decl_riichi = False

                # 打牌実行・河＆イベント更新
                hands[cur_seat].remove(disc_tid)
                hands[cur_seat].sort()
                visible34[disc_tid // 4] = min(4, visible34[disc_tid // 4] + 1)

                if decl_riichi:
                    is_riichi[cur_seat] = True
                    riichi_turn[cur_seat] = cur_turn
                    scores[cur_seat] -= 1000
                    riichi_sticks += 1
                    pending_reach_actor = cur_seat
                    r_ev = {"type": "reach", "actor": cur_seat}
                    for s in range(4):
                        pending_events[s].append(r_ev)

                d_ev = {
                    "type": "dahai",
                    "actor": cur_seat,
                    "pai": tile136_to_mjai(disc_tid),
                    "tsumogiri": is_tg,
                }
                for s in range(4):
                    pending_events[s].append(d_ev)

                rivers[cur_seat].append({
                    "tile136": disc_tid,
                    "tile": tile136_to_dict(disc_tid),
                    "turn": cur_turn,
                    "is_tsumogiri": is_tg,
                    "is_riichi": decl_riichi,
                })
                paifu_events.append({
                    "type": "dahai",
                    "seat": cur_seat,
                    "tile136": disc_tid,
                    "is_tsumogiri": is_tg,
                    "is_riichi": decl_riichi,
                })

                cur_seat = (cur_seat + 1) % 4
        finally:
            for sess in sessions:
                try:
                    sess.close()
                except Exception:
                    pass

    return collected


def build_bank_500(target_total: int = 500, workers: int = 6) -> None:
    t0 = time.perf_counter()
    print(f"[generate_nanikiru_bank] Starting fast 100% MIAI 4P real-game generation: target={target_total}, workers={workers}", flush=True)

    per_worker = (target_total + 40) // workers + 1
    tasks = [
        (w_idx, 20261224 + w_idx * 9973, per_worker)
        for w_idx in range(workers)
    ]

    all_raw: List[Dict[str, Any]] = []
    with concurrent.futures.ProcessPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(_worker_run_fast_miai_4p, t): t[0] for t in tasks}
        for fut in concurrent.futures.as_completed(futs):
            wid = futs[fut]
            res = fut.result()
            all_raw.extend(res)
            print(f"  - Worker #{wid} finished: +{len(res)} problems (collected={len(all_raw)}, elapsed={time.perf_counter()-t0:.1f}s)", flush=True)

    dedup: List[Dict[str, Any]] = []
    seen = set()
    for p in all_raw:
        k = (p["hand_str"], p["dora_indicators136"][0] // 4)
        if k in seen:
            continue
        seen.add(k)
        dedup.append(p)

    def priority_key(p: Dict[str, Any]) -> Tuple[int, int, str]:
        tags = set(p["tags"])
        rare = (
            (3 if "shape_10" in tags else 0)
            + (2 if "good_shape" in tags else 0)
            + (2 if "push_fold" in tags else 0)
            + (1 if "taatsu_over" in tags else 0)
            + (1 if "shape_7" in tags else 0)
        )
        diff_rank = 2 if p["difficulty"] == "expert" else (1 if p["difficulty"] == "hard" else 0)
        return (-rare, -diff_rank, p["hand_str"])

    dedup.sort(key=priority_key)
    final_problems = dedup[:target_total]
    random.Random(20261224).shuffle(final_problems)

    for idx, p in enumerate(final_problems, start=1):
        p["problem_id"] = f"nk_miai_{idx:03d}"

    tag_counts: Dict[str, int] = {k: 0 for k in NANIKIRU_CATEGORIES}
    diff_counts: Dict[str, int] = {"standard": 0, "hard": 0, "expert": 0}
    for p in final_problems:
        for tg in p["tags"]:
            if tg in tag_counts:
                tag_counts[tg] += 1
        diff_counts[p["difficulty"]] = diff_counts.get(p["difficulty"], 0) + 1

    payload = {
        "version": 3,
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "engine": "MIAI (Mikiri v2612) 4P Full-Context Real Games",
        "count": len(final_problems),
        "tag_counts": tag_counts,
        "difficulty_counts": diff_counts,
        "problems": final_problems,
    }

    with gzip.open(BANK_GZ_PATH, "wt", encoding="utf-8", compresslevel=9) as f:
        json.dump(payload, f, ensure_ascii=False, separators=(",", ":"))

    if os.path.exists(BANK_PATH):
        os.remove(BANK_PATH)

    kb = os.path.getsize(BANK_GZ_PATH) / 1024.0
    elapsed = time.perf_counter() - t0
    print(f"[generate_nanikiru_bank] Wrote {len(final_problems)} MIAI 4P problems to {BANK_GZ_PATH} ({kb:.1f} KB) in {elapsed:.1f}s", flush=True)
    print(f"  tag_counts: {tag_counts}", flush=True)
    print(f"  difficulty_counts: {diff_counts}", flush=True)


if __name__ == "__main__":
    if len(sys.argv) >= 3 and sys.argv[1] == "--bench":
        n = int(sys.argv[2])
        t0 = time.perf_counter()
        out = _worker_run_fast_miai_4p((0, 20261224, n))
        dt = time.perf_counter() - t0
        print(f"[BENCH] {len(out)} problems in {dt:.2f}s ({dt/max(1,len(out)):.2f}s/prob)", flush=True)
    else:
        build_bank_500(target_total=500, workers=8)
