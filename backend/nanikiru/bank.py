import gzip
import json
import os
import random
import uuid
from collections import OrderedDict
from typing import Any, Dict, List, Optional

from backend.ai_brain import normalize_rule_profile
from backend.nanikiru.shape_detector import (
    NANIKIRU_CATEGORIES,
    build_nanikiru_weakness_report,
    score_nanikiru_choice,
)
from backend.nanikiru.simulator import simulate_real_game_nanikiru
from backend.tiles import tile136_to_dict, tile34_to_dict

BANK_GZ_PATH = os.path.join(os.path.dirname(os.path.dirname(__file__)), "nanikiru_bank.json.gz")
BANK_PATH = os.path.join(os.path.dirname(os.path.dirname(__file__)), "nanikiru_bank.json")

_BANK_CACHE: Optional[List[Dict[str, Any]]] = None
_SESSION_CACHE: "OrderedDict[str, Dict[str, Any]]" = OrderedDict()
_SESSION_CACHE_LIMIT = 40


def load_nanikiru_bank(force_reload: bool = False) -> List[Dict[str, Any]]:
    """事前生成済みの実戦何切る問題バンク（.json.gz 優先、.json フォールバック）を読み込む"""
    global _BANK_CACHE
    if _BANK_CACHE is not None and not force_reload:
        return _BANK_CACHE
    try:
        if os.path.exists(BANK_GZ_PATH):
            with gzip.open(BANK_GZ_PATH, "rt", encoding="utf-8") as f:
                raw = json.load(f)
        elif os.path.exists(BANK_PATH):
            with open(BANK_PATH, "r", encoding="utf-8") as f:
                raw = json.load(f)
        else:
            _BANK_CACHE = []
            return _BANK_CACHE
        items = raw.get("problems") if isinstance(raw, dict) else raw
        _BANK_CACHE = items if isinstance(items, list) else []
    except Exception:
        _BANK_CACHE = []
    return _BANK_CACHE


def _expand_analysis(raw_a: Dict[str, Any]) -> Dict[str, Any]:
    """コンパクト保存された MIAI 解析データを通常の完全辞書形式へ高速復元する"""
    if not raw_a:
        return {}
    if "cands_c" not in raw_a:
        return raw_a

    cands: List[Dict[str, Any]] = []
    for row in raw_a.get("cands_c") or []:
        tid = int(row[0])
        uk_tiles = [
            {"tile": tile34_to_dict(int(u[0])), "remaining": int(u[1])}
            for u in (row[14] or [])
        ]
        cands.append({
            "tile": tile136_to_dict(tid),
            "rank": int(row[1]),
            "ai_prob": float(row[2]),
            "ev_score": float(row[3]),
            "miai_pt": row[4],
            "miai_pt_loss": row[5],
            "shanten_after": int(row[6]),
            "ukeire_types": int(row[7]),
            "ukeire_count": int(row[8]),
            "good_shape_rate": float(row[9]),
            "est_points": int(row[10]),
            "safety": {
                "danger_pct": float(row[11]),
                "safety_tag": str(row[12]),
                "detail_reason": "",
            },
            "tags": list(row[13] or []),
            "ukeire_tiles": uk_tiles,
        })

    return {
        "engine": raw_a.get("e", "MIAI (Mikiri v2612)"),
        "miai_bot": raw_a.get("b"),
        "rule_profile": raw_a.get("rp", "last_avoid"),
        "current_shanten": int(raw_a.get("sh", 1)),
        "best_choice": cands[0] if cands else None,
        "candidates": cands,
        "commentary": raw_a.get("cm", ""),
        "focus_advices": raw_a.get("fa") or [],
        "riichi_advice": raw_a.get("ra"),
    }


def _materialize_bank_problem(item: Dict[str, Any], rule_profile: str = "last_avoid") -> Dict[str, Any]:
    """バンク内の1問を指定ルールプロファイル（last_avoid / top_prize）の完全ペイロードへ展開"""
    rp = normalize_rule_profile(rule_profile)
    analyses = item.get("analyses") or {}
    raw_analysis = analyses.get(rp) or analyses.get("last_avoid") or item.get("analysis") or {}
    analysis = _expand_analysis(raw_analysis)

    out = {
        "problem_id": item["problem_id"],
        "source": item.get("source", "bank"),
        "title": item["title"],
        "category": item["category"],
        "primary_tag": item["primary_tag"],
        "tags": list(item.get("tags") or []),
        "shape_notes": list(item.get("shape_notes") or []),
        "difficulty": item.get("difficulty", "hard"),
        "round_label": item["round_label"],
        "kyoku_index": item.get("kyoku_index", 0),
        "round_wind": item.get("round_wind", 0),
        "seat_wind": item.get("seat_wind", 0),
        "dealer_seat": item.get("dealer_seat", 0),
        "honba": item.get("honba", 0),
        "riichi_sticks": item.get("riichi_sticks", 0),
        "turn": item.get("turn", 6),
        "scores": list(item.get("scores") or [25000, 25000, 25000, 25000]),
        "my_rank": item.get("my_rank", 1),
        "score_situation": item.get("score_situation", "flat"),
        "hand_str": item["hand_str"],
        "hand": [tile136_to_dict(t) for t in item["hand136"]],
        "drawn_tile": tile136_to_dict(item["drawn_tile136"]) if item.get("drawn_tile136") is not None else None,
        "dora_indicators": [tile136_to_dict(d) for d in item["dora_indicators136"]],
        "dora_tiles": [tile34_to_dict(t) for t in item["dora_tiles34"]],
        "players": _expand_players(item["players_compact"]),
        "opponents": _expand_opponents(item["players_compact"]),
        "hint": item.get("hint", ""),
        "analysis": analysis,
    }
    return out


def _expand_players(players_compact: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    expanded: List[Dict[str, Any]] = []
    for p in players_compact:
        river = []
        for idx, rv in enumerate(p.get("river", [])):
            tid = int(rv["t"])
            river.append({
                "tile136": tid,
                "tile": tile136_to_dict(tid),
                "turn": idx + 1,
                "is_tsumogiri": bool(rv.get("tg", False)),
                "is_riichi": bool(rv.get("r", False)),
            })
        expanded.append({
            "seat": p["seat"],
            "name": p["name"],
            "short_name": p["short_name"],
            "wind": p["wind"],
            "wind_name": p["wind_name"],
            "score": p["score"],
            "rank": p["rank"],
            "is_dealer": bool(p.get("is_dealer", False)),
            "is_riichi": bool(p.get("is_riichi", False)),
            "riichi_turn": p.get("riichi_turn"),
            "river": river,
            "melds": p.get("melds") or [],
        })
    return expanded


def _expand_opponents(players_compact: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    opps: List[Dict[str, Any]] = []
    for p in _expand_players(players_compact):
        if p["seat"] == 0:
            continue
        disc_ids = [d["tile136"] for d in p["river"]]
        opps.append({
            "seat": p["seat"],
            "name": p["name"],
            "short_name": p["short_name"],
            "wind": p["wind"],
            "wind_name": p["wind_name"],
            "score": p["score"],
            "is_riichi": p["is_riichi"],
            "riichi_turn": p["riichi_turn"],
            "discards": disc_ids,
            "river": p["river"],
            "safe_tiles34": [t // 4 for t in disc_ids],
            "melds": p["melds"],
        })
    return opps


def strip_problem_for_blind(problem: Dict[str, Any]) -> Dict[str, Any]:
    """ブラインド連続演習用に解答・AI評価値（analysis）を完全に隠した公開オブジェクトを返す"""
    return {
        "problem_id": problem["problem_id"],
        "source": problem.get("source", "bank"),
        "title": problem.get("title", "実戦何切る"),
        "category": problem.get("category", "実戦総合"),
        "primary_tag": problem.get("primary_tag", "good_shape"),
        "tags": list(problem.get("tags") or []),
        "shape_notes": list(problem.get("shape_notes") or []),
        "difficulty": problem.get("difficulty", "hard"),
        "round_label": problem.get("round_label", "東1局"),
        "round_wind": problem.get("round_wind", 0),
        "seat_wind": problem.get("seat_wind", 0),
        "honba": problem.get("honba", 0),
        "riichi_sticks": problem.get("riichi_sticks", 0),
        "turn": problem.get("turn", 6),
        "scores": list(problem.get("scores") or [25000, 25000, 25000, 25000]),
        "my_rank": problem.get("my_rank", 1),
        "hand_str": problem["hand_str"],
        "hand": problem["hand"],
        "drawn_tile": problem.get("drawn_tile"),
        "dora_indicators": problem["dora_indicators"],
        "dora_tiles": problem["dora_tiles"],
        "players": problem.get("players") or [],
        "opponents": problem.get("opponents") or [],
        "current_shanten": (problem.get("analysis") or {}).get("current_shanten", 1),
    }


def pick_bank_or_simulated_problem(
    tag: Optional[str] = None,
    rule_profile: str = "last_avoid",
    prefer_live: bool = False,
    exclude_ids: Optional[List[str]] = None,
    difficulty: Optional[str] = None,
) -> Dict[str, Any]:
    """
    バンク（高速・MIAI事前計算済み）またはリアルタイム実戦シミュレーションから1問を取得する。
    """
    exclude = set(exclude_ids or [])
    if not prefer_live:
        bank = load_nanikiru_bank()
        cands = [p for p in bank if p["problem_id"] not in exclude]
        if tag and tag in NANIKIRU_CATEGORIES:
            tagged = [p for p in cands if tag in (p.get("tags") or [])]
            if tagged:
                cands = tagged
            else:
                # 既に全問解き切った場合は除外リストを外して再候補化
                tagged_all = [p for p in bank if tag in (p.get("tags") or [])]
                cands = tagged_all
        if difficulty and difficulty in ("standard", "hard", "expert"):
            diff_cands = [p for p in cands if p.get("difficulty") == difficulty]
            if diff_cands:
                cands = diff_cands
        if cands:
            chosen = random.choice(cands)
            return _materialize_bank_problem(chosen, rule_profile=rule_profile)

    # バンク未ヒットまたはリアルタイム生成指定時は牌山シミュレーションから新規生成
    prob = simulate_real_game_nanikiru(
        target_tag=tag if (tag in NANIKIRU_CATEGORIES) else None,
        rule_profile=rule_profile,
        use_miai=True,
        max_attempts=20,
        strict_difficulty=True,
    )
    prob.pop("_raw_sim", None)
    return prob


def create_nanikiru_session(
    count: int = 5,
    mode: str = "blind_eval",
    target_tags: Optional[List[str]] = None,
    rule_profile: str = "last_avoid",
    generate_fresh: bool = False,
    weak_tags_from_profile: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """
    ブラインド連続テスト / 苦手集中特訓 / カテゴリ集中特訓セッションを開始する。
    - mode == "blind_eval": 全8カテゴリをバランスよく出題（解答非表示）
    - mode == "weakness_drill": 苦手カテゴリに絞って連続出題（バンク＋必要に応じ新規生成）
    - mode == "category_drill": 指定カテゴリ（4枚形・7枚形・10枚形等）を集中出題
    """
    n = max(3, min(15, int(count)))
    rp = normalize_rule_profile(rule_profile)
    bank = load_nanikiru_bank()

    selected_problems: List[Dict[str, Any]] = []
    used_ids: List[str] = []

    if mode == "weakness_drill":
        focus = [t for t in (target_tags or weak_tags_from_profile or []) if t in NANIKIRU_CATEGORIES]
        if not focus:
            focus = ["shape_4", "shape_7", "speed_vs_value"]
        # 苦手カテゴリからローテーションで抽出（generate_fresh 時は一部をリアルタイム新規生成！）
        for idx in range(n):
            tg = focus[idx % len(focus)]
            use_live = generate_fresh and (idx >= n - min(2, n) or not bank)
            prob = pick_bank_or_simulated_problem(
                tag=tg,
                rule_profile=rp,
                prefer_live=use_live,
                exclude_ids=used_ids,
            )
            used_ids.append(prob["problem_id"])
            selected_problems.append(prob)
    elif mode == "category_drill" and target_tags:
        focus = [t for t in target_tags if t in NANIKIRU_CATEGORIES] or ["shape_4"]
        for idx in range(n):
            tg = focus[idx % len(focus)]
            use_live = generate_fresh and (idx >= n - min(2, n) or not bank)
            prob = pick_bank_or_simulated_problem(
                tag=tg,
                rule_profile=rp,
                prefer_live=use_live,
                exclude_ids=used_ids,
            )
            used_ids.append(prob["problem_id"])
            selected_problems.append(prob)
    else:
        # blind_eval: 8カテゴリを偏りなくカバーするよう優先選択
        all_tags = list(NANIKIRU_CATEGORIES.keys())
        random.shuffle(all_tags)
        for idx in range(n):
            tg = all_tags[idx % len(all_tags)]
            prob = pick_bank_or_simulated_problem(
                tag=tg,
                rule_profile=rp,
                prefer_live=generate_fresh and not bank,
                exclude_ids=used_ids,
            )
            used_ids.append(prob["problem_id"])
            selected_problems.append(prob)

    session_id = f"nks_{uuid.uuid4().hex[:12]}"
    session_data = {
        "session_id": session_id,
        "mode": mode,
        "rule_profile": rp,
        "target_tags": list(target_tags or []),
        "problems": selected_problems,
    }
    _SESSION_CACHE[session_id] = session_data
    while len(_SESSION_CACHE) > _SESSION_CACHE_LIMIT:
        _SESSION_CACHE.popitem(last=False)

    return {
        "session_id": session_id,
        "mode": mode,
        "rule_profile": rp,
        "count": len(selected_problems),
        "target_tags": list(target_tags or []),
        "problems": [strip_problem_for_blind(p) for p in selected_problems],
    }


def grade_nanikiru_session(
    session_id: str,
    answers: List[Dict[str, Any]],
) -> Optional[Dict[str, Any]]:
    """
    ブラインド連続演習の全解答を一括で連続評価値採点し、
    長所・弱点・ミス傾向レポートと全問振り返りデータを返す。
    """
    sess = _SESSION_CACHE.get(session_id)
    if sess is None:
        return None

    ans_by_pid = {str(a.get("problem_id", "")): a for a in (answers or [])}
    category_stats: Dict[str, Dict[str, Any]] = {}
    tendency_counts: Dict[str, int] = {}
    items_out: List[Dict[str, Any]] = []

    for idx, prob in enumerate(sess["problems"]):
        pid = prob["problem_id"]
        ans = ans_by_pid.get(pid)
        if not ans and idx < len(answers):
            ans = answers[idx]
        ans = ans or {}

        chosen_tile_id = int(ans.get("tile_id", prob["hand"][0]["id"]))
        chosen_t34 = chosen_tile_id // 4
        chosen_aka = any(t["id"] == chosen_tile_id and t.get("aka", False) for t in prob["hand"])
        has_riichi = any(o.get("is_riichi", False) for o in (prob.get("opponents") or []))

        scoring = score_nanikiru_choice(
            ai_analysis=prob["analysis"],
            chosen_tile34=chosen_t34,
            chosen_aka=chosen_aka,
            problem_tags=prob.get("tags") or [],
            has_riichi_threat=has_riichi,
        )

        # カテゴリ別連続スコア集計（1問が持つ全タグへ寄与）
        for tg in (prob.get("tags") or [prob.get("primary_tag", "good_shape")]):
            if tg not in NANIKIRU_CATEGORIES:
                continue
            st = category_stats.setdefault(
                tg,
                {"count": 0, "score_sum": 0.0, "ev_loss_sum": 0.0, "optimal_count": 0, "good_count": 0},
            )
            st["count"] += 1
            st["score_sum"] = round(st["score_sum"] + scoring["continuous_score"], 1)
            st["ev_loss_sum"] = round(st["ev_loss_sum"] + scoring["ev_loss"], 1)
            if scoring["is_optimal"]:
                st["optimal_count"] += 1
            if scoring["is_good"]:
                st["good_count"] += 1

        for tt in scoring["tendency_tags"]:
            tendency_counts[tt] = tendency_counts.get(tt, 0) + 1

        items_out.append({
            "index": idx + 1,
            "problem": prob,
            "chosen_tile_id": chosen_tile_id,
            "scoring": scoring,
        })

    report = build_nanikiru_weakness_report(
        category_stats=category_stats,
        tendency_counts=tendency_counts,
        session_items=items_out,
    )

    return {
        "session_id": session_id,
        "mode": sess["mode"],
        "rule_profile": sess["rule_profile"],
        "report": report,
        "category_stats_delta": category_stats,
        "tendency_counts_delta": tendency_counts,
        "items": items_out,
    }
