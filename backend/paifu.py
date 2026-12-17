import json
import os
import time
import uuid
from datetime import datetime
from typing import List, Dict, Any, Optional

from backend.tiles import is_aka, AKA_MAN_ID, AKA_PIN_ID, AKA_SOU_ID, tile136_to_dict
from backend.ai_brain import (
    RULE_PROFILES,
    normalize_rule_profile,
    evaluate_hand_with_ai,
    classify_decision_mistake,
)
from backend.miai_engine import (
    is_miai_available,
    review_round_with_miai,
)

DATA_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "data")
PAIFU_DIR = os.path.join(DATA_DIR, "paifu_history")

MJAI_HONORS = ["E", "S", "W", "N", "P", "F", "C"]
WIND_JA = ["東", "南", "西", "北"]


def tile136_to_tenhou(tid: int) -> int:
    """136牌IDを天鳳6形式(11-19, 21-29, 31-39, 41-47, 赤5=51/52/53)へ変換"""
    if tid == AKA_MAN_ID:
        return 51
    if tid == AKA_PIN_ID:
        return 52
    if tid == AKA_SOU_ID:
        return 53
    t34 = tid // 4
    if t34 < 9:
        return 11 + t34
    if t34 < 18:
        return 21 + (t34 - 9)
    if t34 < 27:
        return 31 + (t34 - 18)
    return 41 + (t34 - 27)


def tile136_to_mjai(tid: int) -> str:
    """136牌IDをMJAI形式(1m..9m, 5mr, 1p..9p, 5pr, 1s..9s, 5sr, E/S/W/N/P/F/C)へ変換"""
    if tid == AKA_MAN_ID:
        return "5mr"
    if tid == AKA_PIN_ID:
        return "5pr"
    if tid == AKA_SOU_ID:
        return "5sr"
    t34 = tid // 4
    if t34 < 9:
        return f"{t34 + 1}m"
    if t34 < 18:
        return f"{t34 - 9 + 1}p"
    if t34 < 27:
        return f"{t34 - 18 + 1}s"
    return MJAI_HONORS[t34 - 27]


def _map_seat(internal_seat: int, initial_dealer_seat: int) -> int:
    """内部座席(0=ユーザー)を東1局親=0基準の牌譜座席へ変換"""
    return (internal_seat - initial_dealer_seat) % 4


def _reorder_4(arr: List[Any], initial_dealer_seat: int) -> List[Any]:
    """内部座席配列[0,1,2,3]を東1局親=0基準の配列に並べ替える"""
    return [arr[(initial_dealer_seat + i) % 4] for i in range(4)]


def export_paifu_to_tenhou_json(match_record: Dict[str, Any]) -> Dict[str, Any]:
    """
    対局記録を天鳳6形式 JSON（NAGA・Mortal・天鳳牌譜ビューア対応）へ変換する
    """
    init_dealer = int(match_record.get("initial_dealer_seat", 0))
    names = _reorder_4(match_record.get("player_names", ["Player0", "Player1", "Player2", "Player3"]), init_dealer)
    mode_label = "東風戦" if match_record.get("match_mode") == "tonpu" else "半荘戦"
    created_at = match_record.get("created_at", datetime.now().strftime("%Y-%m-%d %H:%M"))

    logs = []
    for rnd in match_record.get("rounds", []):
        kyoku_idx = int(rnd.get("kyoku_index", 0))
        honba = int(rnd.get("honba", 0))
        riichi_sticks = int(rnd.get("riichi_sticks", 0))
        scores_start = _reorder_4(rnd.get("scores_start", [25000, 25000, 25000, 25000]), init_dealer)
        dora_inds = [tile136_to_tenhou(t) for t in rnd.get("dora_indicators", [])]
        ura_inds = [tile136_to_tenhou(t) for t in rnd.get("ura_indicators", [])]

        init_hands_reordered = _reorder_4(rnd.get("initial_hands", [[], [], [], []]), init_dealer)
        hands_tenhou = [sorted(tile136_to_tenhou(t) for t in h) for h in init_hands_reordered]

        draws: List[List[Any]] = [[], [], [], []]
        discards: List[List[Any]] = [[], [], [], []]

        for ev in rnd.get("events", []):
            ev_type = ev.get("type")
            if ev_type == "tsumo":
                actor = _map_seat(ev["seat"], init_dealer)
                draws[actor].append(tile136_to_tenhou(ev["tile136"]))
            elif ev_type == "dahai":
                actor = _map_seat(ev["seat"], init_dealer)
                val: Any = 60 if ev.get("is_tsumogiri") else tile136_to_tenhou(ev["tile136"])
                if ev.get("is_riichi"):
                    discards[actor].append(f"r{val}")
                else:
                    discards[actor].append(val)
            elif ev_type == "chi":
                actor = _map_seat(ev["seat"], init_dealer)
                called = tile136_to_tenhou(ev["called_tile136"])
                cons = sorted(tile136_to_tenhou(t) for t in ev.get("consumed_tiles136", []))
                if len(cons) == 2:
                    draws[actor].append(f"c{called}{cons[0]}{cons[1]}")
            elif ev_type == "pon":
                actor = _map_seat(ev["seat"], init_dealer)
                from_s = _map_seat(ev["from_seat"], init_dealer)
                rel = (from_s - actor) % 4  # 3=上家, 2=対面, 1=下家
                called = tile136_to_tenhou(ev["called_tile136"])
                cons = sorted(tile136_to_tenhou(t) for t in ev.get("consumed_tiles136", []))
                if len(cons) == 2:
                    if rel == 3:
                        s = f"p{called}{cons[0]}{cons[1]}"
                    elif rel == 2:
                        s = f"{cons[0]}p{called}{cons[1]}"
                    else:
                        s = f"{cons[0]}{cons[1]}p{called}"
                    draws[actor].append(s)
            elif ev_type == "daiminkan":
                actor = _map_seat(ev["seat"], init_dealer)
                from_s = _map_seat(ev["from_seat"], init_dealer)
                rel = (from_s - actor) % 4
                called = tile136_to_tenhou(ev["called_tile136"])
                cons = sorted(tile136_to_tenhou(t) for t in ev.get("consumed_tiles136", []))
                if len(cons) == 3:
                    if rel == 3:
                        s = f"m{called}{cons[0]}{cons[1]}{cons[2]}"
                    elif rel == 2:
                        s = f"{cons[0]}m{called}{cons[1]}{cons[2]}"
                    else:
                        s = f"{cons[0]}{cons[1]}{cons[2]}m{called}"
                    draws[actor].append(s)
                    discards[actor].append(0)
            elif ev_type == "ankan":
                actor = _map_seat(ev["seat"], init_dealer)
                cons = sorted(tile136_to_tenhou(t) for t in ev.get("consumed_tiles136", []))
                if len(cons) == 4:
                    discards[actor].append(f"{cons[0]}{cons[1]}{cons[2]}a{cons[3]}")
            elif ev_type == "kakan":
                actor = _map_seat(ev["seat"], init_dealer)
                added = tile136_to_tenhou(ev["tile136"])
                cons = sorted(tile136_to_tenhou(t) for t in ev.get("consumed_tiles136", []))
                if len(cons) >= 3:
                    discards[actor].append(f"{cons[0]}{cons[1]}k{added}{cons[2]}")

        res = rnd.get("result") or {}
        deltas_raw = res.get("score_deltas", [0, 0, 0, 0])
        deltas = _reorder_4(deltas_raw, init_dealer)
        res_type = res.get("type", "draw")
        if res_type in ("tsumo", "ron"):
            winner_t = _map_seat(res["winner_seat"], init_dealer)
            loser_t = winner_t if res_type == "tsumo" else _map_seat(res["loser_seat"], init_dealer)
            han = res.get("han", 1)
            fu = res.get("fu", 30)
            pts = res.get("total_points", 1000)
            yaku_entries = [f"{y['name']}({y['han']}飜)" for y in res.get("yaku", [])]
            result_arr = [
                "和了",
                deltas,
                [winner_t, loser_t, winner_t, f"{fu}符{han}飜{pts}点"] + yaku_entries,
            ]
        else:
            tenpai_cnt = len(res.get("tenpai_seats", []))
            if tenpai_cnt == 0:
                draw_label = "全員不聴"
            elif tenpai_cnt == 4:
                draw_label = "全員聴牌"
            else:
                draw_label = "流局"
            result_arr = [draw_label, deltas]

        round_log = [
            [kyoku_idx, honba, riichi_sticks],
            scores_start,
            dora_inds,
            ura_inds if res.get("winner_is_riichi") else [],
            hands_tenhou[0], draws[0], discards[0],
            hands_tenhou[1], draws[1], discards[1],
            hands_tenhou[2], draws[2], discards[2],
            hands_tenhou[3], draws[3], discards[3],
            result_arr,
        ]
        logs.append(round_log)

    return {
        "title": [f"雀神スタジオ AI対局 ({mode_label})", created_at],
        "name": names,
        "rule": {
            "disp": f"雀魂ルール({mode_label}・喰いタン赤あり)",
            "aka": 1,
            "aka51": 1,
            "aka52": 1,
            "aka53": 1,
        },
        "log": logs,
    }


def export_paifu_to_mjai_jsonl(match_record: Dict[str, Any]) -> str:
    """
    対局記録をMJAI形式 JSONL（Mortal・Akochan・mjai-reviewer対応）へ変換する
    """
    init_dealer = int(match_record.get("initial_dealer_seat", 0))
    names = _reorder_4(match_record.get("player_names", ["Player0", "Player1", "Player2", "Player3"]), init_dealer)
    lines: List[Dict[str, Any]] = []

    lines.append({
        "type": "start_game",
        "names": names,
        "kyoku_first": 0,
        "aka_flag": True,
    })

    final_scores = _reorder_4(match_record.get("final_scores", [25000, 25000, 25000, 25000]), init_dealer)

    for rnd in match_record.get("rounds", []):
        kyoku_idx = int(rnd.get("kyoku_index", 0))
        bakaze = "E" if kyoku_idx < 4 else ("S" if kyoku_idx < 8 else "W")
        kyoku_num = (kyoku_idx % 4) + 1
        oya = _map_seat(rnd.get("dealer_seat", init_dealer), init_dealer)
        scores_start = _reorder_4(rnd.get("scores_start", [25000, 25000, 25000, 25000]), init_dealer)
        dora_inds = rnd.get("dora_indicators", [])
        init_dora = tile136_to_mjai(dora_inds[0]) if dora_inds else "1m"
        init_hands_reordered = _reorder_4(rnd.get("initial_hands", [[], [], [], []]), init_dealer)
        tehais = [[tile136_to_mjai(t) for t in sorted(h)] for h in init_hands_reordered]

        lines.append({
            "type": "start_kyoku",
            "bakaze": bakaze,
            "dora_marker": init_dora,
            "kyoku": kyoku_num,
            "honba": int(rnd.get("honba", 0)),
            "kyotaku": int(rnd.get("riichi_sticks", 0)),
            "oya": oya,
            "scores": list(scores_start),
            "tehais": tehais,
        })

        current_scores = list(scores_start)
        pending_reach_actor: Optional[int] = None

        for ev in rnd.get("events", []):
            ev_type = ev.get("type")

            # 直前打牌のリーチ宣言がロンされずに成立したタイミング
            if pending_reach_actor is not None and ev_type not in ("hora",):
                current_scores[pending_reach_actor] -= 1000
                deltas_r = [0, 0, 0, 0]
                deltas_r[pending_reach_actor] = -1000
                lines.append({
                    "type": "reach_accepted",
                    "actor": pending_reach_actor,
                    "deltas": deltas_r,
                    "scores": list(current_scores),
                })
                pending_reach_actor = None

            if ev_type == "tsumo":
                lines.append({
                    "type": "tsumo",
                    "actor": _map_seat(ev["seat"], init_dealer),
                    "pai": tile136_to_mjai(ev["tile136"]),
                })
            elif ev_type == "dahai":
                actor = _map_seat(ev["seat"], init_dealer)
                if ev.get("is_riichi"):
                    lines.append({"type": "reach", "actor": actor})
                    pending_reach_actor = actor
                lines.append({
                    "type": "dahai",
                    "actor": actor,
                    "pai": tile136_to_mjai(ev["tile136"]),
                    "tsumogiri": bool(ev.get("is_tsumogiri", False)),
                })
            elif ev_type in ("pon", "chi", "daiminkan"):
                lines.append({
                    "type": ev_type,
                    "actor": _map_seat(ev["seat"], init_dealer),
                    "target": _map_seat(ev["from_seat"], init_dealer),
                    "pai": tile136_to_mjai(ev["called_tile136"]),
                    "consumed": [tile136_to_mjai(t) for t in ev.get("consumed_tiles136", [])],
                })
            elif ev_type == "ankan":
                lines.append({
                    "type": "ankan",
                    "actor": _map_seat(ev["seat"], init_dealer),
                    "consumed": [tile136_to_mjai(t) for t in ev.get("consumed_tiles136", [])],
                })
            elif ev_type == "kakan":
                lines.append({
                    "type": "kakan",
                    "actor": _map_seat(ev["seat"], init_dealer),
                    "pai": tile136_to_mjai(ev["tile136"]),
                    "consumed": [tile136_to_mjai(t) for t in ev.get("consumed_tiles136", [])],
                })
            elif ev_type == "dora":
                lines.append({
                    "type": "dora",
                    "dora_marker": tile136_to_mjai(ev["indicator136"]),
                })

        res = rnd.get("result") or {}
        deltas = _reorder_4(res.get("score_deltas", [0, 0, 0, 0]), init_dealer)
        scores_end = _reorder_4(res.get("scores_end", rnd.get("scores_start", [25000] * 4)), init_dealer)
        res_type = res.get("type", "draw")

        if res_type in ("tsumo", "ron"):
            winner_t = _map_seat(res["winner_seat"], init_dealer)
            target_t = winner_t if res_type == "tsumo" else _map_seat(res["loser_seat"], init_dealer)
            win_tid = res.get("win_tile136", 0)
            uradora_markers = [tile136_to_mjai(t) for t in rnd.get("ura_indicators", [])] if res.get("winner_is_riichi") else []
            lines.append({
                "type": "hora",
                "actor": winner_t,
                "target": target_t,
                "pai": tile136_to_mjai(win_tid),
                "uradora_markers": uradora_markers,
                "hora_tehais": [tile136_to_mjai(t) for t in res.get("winner_hand136", [])],
                "yakus": [[y["name"], y["han"]] for y in res.get("yaku", [])],
                "fu": res.get("fu", 30),
                "fan": res.get("han", 1),
                "hora_points": res.get("total_points", 1000),
                "deltas": deltas,
                "scores": scores_end,
            })
        else:
            if pending_reach_actor is not None:
                current_scores[pending_reach_actor] -= 1000
                deltas_r = [0, 0, 0, 0]
                deltas_r[pending_reach_actor] = -1000
                lines.append({
                    "type": "reach_accepted",
                    "actor": pending_reach_actor,
                    "deltas": deltas_r,
                    "scores": list(current_scores),
                })
            tenpai_set = {_map_seat(s, init_dealer) for s in res.get("tenpai_seats", [])}
            end_hands = _reorder_4(res.get("end_hands136", [[], [], [], []]), init_dealer)
            lines.append({
                "type": "ryukyoku",
                "reason": "fanpai",
                "tehais": [
                    [tile136_to_mjai(t) for t in sorted(end_hands[i])] if i in tenpai_set else ["?"] * len(end_hands[i])
                    for i in range(4)
                ],
                "tenpais": [i in tenpai_set for i in range(4)],
                "deltas": deltas,
                "scores": scores_end,
            })

        lines.append({"type": "end_kyoku"})

    lines.append({
        "type": "end_game",
        "scores": final_scores,
    })

    return "\n".join(json.dumps(obj, ensure_ascii=False) for obj in lines)


def compute_rule_rankings(
    scores: List[int],
    player_names: List[str],
    initial_dealer_seat: int = 0,
    rule_profile: str = "last_avoid",
) -> List[Dict[str, Any]]:
    """
    指定ルール（トップ取りMリーグ / ラス回避）に応じた順位・ウマ・オカ込みポイントを算出する
    """
    rp = normalize_rule_profile(rule_profile)
    meta = RULE_PROFILES[rp]
    uma_table = meta["uma"]
    ret_pts = meta["return_points"]
    oka_top = meta["oka_top_bonus"]

    order = sorted(
        range(4),
        key=lambda s: (-scores[s], (s - initial_dealer_seat) % 4),
    )
    rankings = []
    for rank_idx, seat in enumerate(order):
        bonus = uma_table[rank_idx] + (oka_top if rank_idx == 0 else 0)
        raw_pt = round((scores[seat] - ret_pts) / 1000.0 + bonus, 1)
        rankings.append({
            "rank": rank_idx + 1,
            "seat": seat,
            "name": player_names[seat] if seat < len(player_names) else f"Player{seat}",
            "score": scores[seat],
            "uma": bonus,
            "pt": raw_pt,
            "is_user": seat == 0,
        })
    return rankings


def _reanalyze_turn_snapshot(
    rv: Dict[str, Any],
    rnd: Dict[str, Any],
    rule_profile: str,
    compare_other: bool = True,
    miai_result: Optional[Dict[str, Any]] = None,
    other_miai_result: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    牌譜に保存された各巡スナップショットを指定ルール（トップ取り / ラス回避）で再評価し、
    必要に応じて逆ルールとの評価差分も付与する
    """
    hand_dicts = rv.get("hand") or []
    if not hand_dicts:
        return rv

    tiles136 = [int(t["id"]) for t in hand_dicts]
    dora_inds = [int(d["id"]) for d in (rv.get("dora_indicators") or [])] or [0]
    user_melds = rv.get("user_melds") or []
    opps_snap = rv.get("opponents_snapshot") or []

    # 場の見え枚数34を再構築
    vis34 = [0] * 34
    for d_id in dora_inds:
        vis34[d_id // 4] = min(4, vis34[d_id // 4] + 1)

    opps_eval = []
    for op in opps_snap:
        for dt in op.get("discards", []):
            t34 = int(dt["tile34"])
            vis34[t34] = min(4, vis34[t34] + 1)
        for m in op.get("melds", []):
            for mt in m.get("tiles", []):
                t34 = int(mt["tile34"])
                vis34[t34] = min(4, vis34[t34] + 1)
        if op.get("seat", 0) != 0:
            opps_eval.append({
                "seat": op.get("seat"),
                "name": op.get("name", "他家"),
                "is_riichi": bool(op.get("is_riichi", False)),
                "discards": [int(dt["id"]) for dt in op.get("discards", [])],
                "safe_tiles34": [int(dt["tile34"]) for dt in op.get("discards", [])],
                "melds": op.get("melds", []),
            })

    round_wind = int(rv.get("round_wind", rnd.get("round_wind", 0)))
    wind_map = {"東": 0, "南": 1, "西": 2, "北": 3}
    seat_wind = int(rv.get("seat_wind", wind_map.get(rv.get("seat_wind_name", "東"), 0)))
    score_sit = rv.get("score_situation", "flat")
    turn_num = int(rv.get("turn", 6))

    has_threat = any(op.get("is_riichi", False) or len(op.get("melds", [])) >= 2 for op in opps_eval)

    ai_eval = evaluate_hand_with_ai(
        tiles136=tiles136,
        dora_indicators136=dora_inds,
        visible34=vis34,
        opponents=opps_eval,
        round_wind=round_wind,
        seat_wind=seat_wind,
        turn=turn_num,
        melds_count=len(user_melds),
        open_melds=user_melds,
        score_situation=score_sit,
        rule_profile=rule_profile,
        miai_result=miai_result,
        from_live_session=(miai_result is not None),
    )

    best_c = ai_eval.get("best_choice")
    chosen_tile = rv.get("chosen_tile") or {}
    chosen_t34 = int(chosen_tile.get("tile34", tiles136[0] // 4))
    chosen_aka = bool(chosen_tile.get("aka", False))
    chosen_cand = next(
        (c for c in ai_eval.get("candidates", []) if c["tile"]["tile34"] == chosen_t34 and c["tile"]["aka"] == chosen_aka),
        None,
    ) or next(
        (c for c in ai_eval.get("candidates", []) if c["tile"]["tile34"] == chosen_t34),
        None,
    )

    if not best_c or not chosen_cand:
        return rv

    user_riichi_arg = bool(rv.get("chosen_riichi", False)) if (ai_eval.get("current_shanten") == 0 and len(user_melds) == 0) else None
    diag = classify_decision_mistake(
        ai_eval=ai_eval,
        chosen_tile34=chosen_t34,
        chosen_aka=chosen_aka,
        has_threat=has_threat,
        user_declared_riichi=user_riichi_arg,
    )

    top_cands_compact = [
        {
            "rank": c["rank"],
            "tile": c["tile"],
            "ai_prob": c["ai_prob"],
            "shanten_after": c["shanten_after"],
            "ukeire_types": c["ukeire_types"],
            "ukeire_count": c["ukeire_count"],
            "good_shape_rate": c["good_shape_rate"],
            "est_points": c["est_points"],
            "safety": {
                "danger_pct": c["safety"]["danger_pct"],
                "safety_tag": c["safety"]["safety_tag"],
                "detail_reason": c["safety"].get("detail_reason", ""),
            },
            "tags": c.get("tags", []),
        }
        for c in ai_eval.get("candidates", [])[:6]
    ]

    other_rule_comparison = None
    if compare_other:
        other_rp = "last_avoid" if rule_profile == "top_prize" else "top_prize"
        other_eval = evaluate_hand_with_ai(
            tiles136=tiles136,
            dora_indicators136=dora_inds,
            visible34=vis34,
            opponents=opps_eval,
            round_wind=round_wind,
            seat_wind=seat_wind,
            turn=turn_num,
            melds_count=len(user_melds),
            open_melds=user_melds,
            score_situation=score_sit,
            rule_profile=other_rp,
            miai_result=other_miai_result,
            from_live_session=(other_miai_result is not None),
        )
        o_best = other_eval.get("best_choice")
        if o_best:
            o_riichi = other_eval.get("riichi_advice")
            c_riichi = ai_eval.get("riichi_advice")
            tile_differs = (o_best["tile"]["tile34"] != best_c["tile"]["tile34"]) or (o_best["tile"]["aka"] != best_c["tile"]["aka"])
            riichi_differs = bool(
                o_riichi and c_riichi and (o_riichi.get("recommend_riichi") != c_riichi.get("recommend_riichi"))
            )
            other_rule_comparison = {
                "other_rule_profile": other_rp,
                "other_rule_label": RULE_PROFILES[other_rp]["short_label"],
                "other_best_tile": o_best["tile"],
                "other_best_prob": o_best["ai_prob"],
                "other_riichi_advice": o_riichi,
                "differs": tile_differs or riichi_differs,
                "tile_differs": tile_differs,
                "riichi_differs": riichi_differs,
            }

    return {
        **rv,
        "rule_profile": rule_profile,
        "chosen_prob": chosen_cand["ai_prob"],
        "chosen_ukeire": chosen_cand["ukeire_count"],
        "best_tile": best_c["tile"],
        "best_prob": best_c["ai_prob"],
        "best_ukeire": best_c["ukeire_count"],
        "is_match": diag["is_optimal"],
        "ev_loss": diag["ev_loss"],
        "severity": diag["severity"],
        "score": diag["score"],
        "mistake_tag": diag["mistake_tag"],
        "mistake_label": diag["mistake_label"],
        "skill_axis": diag["skill_axis"],
        "diagnosis_reason": diag["diagnosis_reason"],
        "commentary": ai_eval.get("commentary", ""),
        "riichi_advice": ai_eval.get("riichi_advice"),
        "focus_advices": ai_eval.get("focus_advices", []),
        "top_candidates": top_cands_compact,
        "other_rule_comparison": other_rule_comparison,
    }


def build_paifu_review_summary(
    match_record: Dict[str, Any],
    rule_profile: Optional[str] = None,
    reanalyze: bool = False,
    compare_other: bool = False,
) -> Dict[str, Any]:
    """
    フロントエンドの「牌譜検討ビューア」向けに全巡の検討データと統計サマリーを構築する
    rule_profile を指定して reanalyze=True にすると、トップ取り(Mリーグ) / ラス回避 で全巡をリアルタイム再評価する
    """
    effective_rp = normalize_rule_profile(rule_profile or match_record.get("rule_profile", "last_avoid"))
    rounds_out = []
    all_user_turns = []
    rule_diff_turns = []
    total_ev_loss = 0.0
    total_turns = 0
    optimal_turns = 0
    blunders = 0
    mistakes = 0

    east_only = (match_record.get("match_mode") == "tonpu")
    other_rp = "last_avoid" if effective_rp == "top_prize" else "top_prize"
    use_miai_full = reanalyze and is_miai_available()

    for r_idx, rnd in enumerate(match_record.get("rounds", [])):
        raw_reviews = rnd.get("user_reviews", [])
        if reanalyze:
            miai_turns = (
                review_round_with_miai(rnd, viewer_seat=0, rule_profile=effective_rp, east_only=east_only)
                if (use_miai_full and rnd.get("events"))
                else {}
            )
            other_miai_turns = (
                review_round_with_miai(rnd, viewer_seat=0, rule_profile=other_rp, east_only=east_only)
                if (use_miai_full and compare_other and rnd.get("events"))
                else {}
            )
            reviews = [
                _reanalyze_turn_snapshot(
                    rv,
                    rnd,
                    effective_rp,
                    compare_other=compare_other,
                    miai_result=miai_turns.get(int(rv.get("turn", 0))),
                    other_miai_result=other_miai_turns.get(int(rv.get("turn", 0))),
                )
                for rv in raw_reviews
            ]
        else:
            reviews = raw_reviews

        meld_reviews = rnd.get("user_meld_reviews", [])
        r_turns = len(reviews)
        r_opt = sum(1 for rv in reviews if rv.get("is_match"))
        r_loss = round(sum(float(rv.get("ev_loss", 0.0)) for rv in reviews), 1)
        r_blunders = sum(1 for rv in reviews if rv.get("severity") == "blunder")
        r_mistakes = sum(1 for rv in reviews if rv.get("severity") == "mistake")

        total_turns += r_turns
        optimal_turns += r_opt
        total_ev_loss += r_loss
        blunders += r_blunders
        mistakes += r_mistakes

        for t_i, rv in enumerate(reviews):
            turn_with_ctx = {
                **rv,
                "round_index": r_idx,
                "turn_index": t_i,
                "round_label": rnd.get("round_label", f"局{r_idx + 1}"),
            }
            all_user_turns.append(turn_with_ctx)
            orc = rv.get("other_rule_comparison")
            if orc and orc.get("differs"):
                rule_diff_turns.append({
                    "round_index": r_idx,
                    "turn_index": t_i,
                    "round_label": rnd.get("round_label", f"局{r_idx + 1}"),
                    "turn": rv.get("turn"),
                    "best_tile_name": rv["best_tile"]["name"],
                    "other_best_tile_name": orc["other_best_tile"]["name"],
                    "other_rule_label": orc["other_rule_label"],
                    "tile_differs": orc["tile_differs"],
                    "riichi_differs": orc["riichi_differs"],
                })

        rounds_out.append({
            "round_index": r_idx,
            "round_label": rnd.get("round_label", f"局{r_idx + 1}"),
            "honba": rnd.get("honba", 0),
            "scores_start": rnd.get("scores_start", [25000] * 4),
            "result": rnd.get("result_public") or rnd.get("result"),
            "ai_match_rate": round((r_opt / r_turns) * 100.0, 1) if r_turns > 0 else 100.0,
            "total_ev_loss": r_loss,
            "blunders": r_blunders,
            "mistakes": r_mistakes,
            "turn_count": r_turns,
            "user_reviews": reviews,
            "user_meld_reviews": meld_reviews,
        })

    worst_all = sorted(
        [t for t in all_user_turns if not t.get("is_match")],
        key=lambda x: -float(x.get("ev_loss", 0.0)),
    )[:8]

    rankings = compute_rule_rankings(
        scores=match_record.get("final_scores", [25000] * 4),
        player_names=match_record.get("player_names", ["あなた", "AI1", "AI2", "AI3"]),
        initial_dealer_seat=int(match_record.get("initial_dealer_seat", 0)),
        rule_profile=effective_rp,
    )

    return {
        "match_id": match_record.get("match_id"),
        "created_at": match_record.get("created_at"),
        "match_mode": match_record.get("match_mode", "tonpu"),
        "match_mode_label": "東風戦" if match_record.get("match_mode") == "tonpu" else "半荘戦",
        "rule_profile": effective_rp,
        "rule_meta": RULE_PROFILES[effective_rp],
        "starting_wind": match_record.get("starting_wind", "east"),
        "starting_wind_label": WIND_JA[match_record.get("user_starting_wind_idx", 0)] + "家スタート",
        "player_names": match_record.get("player_names", []),
        "final_scores": match_record.get("final_scores", [25000] * 4),
        "rankings": rankings,
        "total_rounds": len(rounds_out),
        "total_turns": total_turns,
        "ai_match_rate": round((optimal_turns / total_turns) * 100.0, 1) if total_turns > 0 else 100.0,
        "total_ev_loss": round(total_ev_loss, 1),
        "avg_ev_loss": round(total_ev_loss / total_turns, 1) if total_turns > 0 else 0.0,
        "blunders": blunders,
        "mistakes": mistakes,
        "worst_plays": worst_all,
        "rule_diff_turns": rule_diff_turns,
        "rounds": rounds_out,
    }


def save_paifu_record(match_record: Dict[str, Any]) -> str:
    """対局記録を data/paifu_history/ に保存する"""
    os.makedirs(PAIFU_DIR, exist_ok=True)
    match_id = match_record.get("match_id") or f"match_{int(time.time())}_{uuid.uuid4().hex[:6]}"
    match_record["match_id"] = match_id
    path = os.path.join(PAIFU_DIR, f"{match_id}.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(match_record, f, ensure_ascii=False, indent=2)

    # 古い牌譜を最大30件までに整理
    try:
        files = sorted(
            [fn for fn in os.listdir(PAIFU_DIR) if fn.endswith(".json")],
            key=lambda fn: os.path.getmtime(os.path.join(PAIFU_DIR, fn)),
            reverse=True,
        )
        for old_fn in files[30:]:
            os.remove(os.path.join(PAIFU_DIR, old_fn))
    except Exception:
        pass
    return match_id


def list_saved_paifus() -> List[Dict[str, Any]]:
    """保存済み牌譜のサマリー一覧を新しい順で返す"""
    if not os.path.exists(PAIFU_DIR):
        return []
    entries = []
    files = sorted(
        [fn for fn in os.listdir(PAIFU_DIR) if fn.endswith(".json")],
        key=lambda fn: os.path.getmtime(os.path.join(PAIFU_DIR, fn)),
        reverse=True,
    )
    for fn in files[:25]:
        path = os.path.join(PAIFU_DIR, fn)
        try:
            with open(path, "r", encoding="utf-8") as f:
                rec = json.load(f)
            summary = build_paifu_review_summary(rec)
            user_rank_obj = next((r for r in summary.get("rankings", []) if r.get("seat") == 0), None)
            entries.append({
                "match_id": summary["match_id"],
                "created_at": summary["created_at"],
                "match_mode": summary["match_mode"],
                "match_mode_label": summary["match_mode_label"],
                "starting_wind_label": summary["starting_wind_label"],
                "total_rounds": summary["total_rounds"],
                "ai_match_rate": summary["ai_match_rate"],
                "avg_ev_loss": summary["avg_ev_loss"],
                "blunders": summary["blunders"],
                "user_rank": user_rank_obj["rank"] if user_rank_obj else None,
                "user_score": summary["final_scores"][0] if summary["final_scores"] else 25000,
                "finished": bool(rec.get("finished", False)),
            })
        except Exception:
            continue
    return entries


def load_saved_paifu(match_id: str) -> Optional[Dict[str, Any]]:
    """指定された match_id の牌譜レコードを読み込む"""
    safe_id = os.path.basename(match_id).replace(".json", "")
    path = os.path.join(PAIFU_DIR, f"{safe_id}.json")
    if not os.path.exists(path):
        return None
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)
