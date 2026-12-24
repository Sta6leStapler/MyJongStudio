import json
import os
import time
from typing import Dict, List, Any, Optional

from backend.ai_brain import MISTAKE_TAXONOMY, SKILL_AXIS_META
from backend.diagnostics import estimate_mahjong_rank

DATA_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "data")
STORAGE_PATH = os.path.join(DATA_DIR, "user_progress.json")

DEFAULT_STATS = {
    "efficiency_total": 0,
    "efficiency_optimal": 0,
    "nanikiru_total": 0,
    "nanikiru_ai_match": 0,
    "games_played": 0,
    "rounds_played": 0,
    "rounds_won": 0,
    "rounds_dealt_in": 0,
    "rounds_riichi": 0,
    "rounds_meld": 0,
    "total_win_points": 0,
    "total_turn_reviews": 0,
    "total_ai_matches": 0,
    "total_blunders": 0,
    "total_ev_loss": 0.0,
}

DEFAULT_DATA = {
    "stats": DEFAULT_STATS,
    "skill_profile": {
        ax: {"total": 0, "optimal": 0, "score_sum": 0.0, "ev_loss_sum": 0.0}
        for ax in SKILL_AXIS_META
    },
    "mistake_breakdown": {},  # tag -> {count, blunder_count, total_ev_loss}
    "diagnostic_runs": [],    # 過去の診断テスト結果（成長推移グラフ用）
    "match_history": [],      # 対局の局単位サマリー
    "mistakes": [],           # 間違えた何切る・牌効率・診断問題のリスト（復習用）
    "bookmarks": [],          # 対局中や検討中に保存した局面リスト
    "history": [],            # 直近の解答履歴
    "nanikiru_profile": {     # 実戦何切る 8カテゴリ別連続評価値プロファイル＆ミス傾向
        "category_stats": {},
        "tendency_counts": {},
        "recent_sessions": [],
    },
}


def _ensure_storage() -> Dict[str, Any]:
    os.makedirs(DATA_DIR, exist_ok=True)
    if not os.path.exists(STORAGE_PATH):
        fresh = json.loads(json.dumps(DEFAULT_DATA))
        with open(STORAGE_PATH, "w", encoding="utf-8") as f:
            json.dump(fresh, f, ensure_ascii=False, indent=2)
        return fresh
    try:
        with open(STORAGE_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        for k, v in DEFAULT_DATA.items():
            if k not in data:
                data[k] = json.loads(json.dumps(v))
        for sk, sv in DEFAULT_STATS.items():
            if sk not in data["stats"]:
                data["stats"][sk] = sv
        for ax in SKILL_AXIS_META:
            if ax not in data["skill_profile"]:
                data["skill_profile"][ax] = {"total": 0, "optimal": 0, "score_sum": 0.0, "ev_loss_sum": 0.0}
        return data
    except Exception:
        return json.loads(json.dumps(DEFAULT_DATA))


def save_storage(data: Dict[str, Any]) -> None:
    os.makedirs(DATA_DIR, exist_ok=True)
    with open(STORAGE_PATH, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def _accumulate_decision(
    data: Dict[str, Any],
    skill_axis: str,
    is_optimal: bool,
    score: float,
    ev_loss: float,
    mistake_tag: Optional[str],
    severity: str,
) -> None:
    axis = skill_axis if skill_axis in SKILL_AXIS_META else "efficiency"
    sp = data["skill_profile"][axis]
    sp["total"] += 1
    if is_optimal:
        sp["optimal"] += 1
    sp["score_sum"] = round(sp["score_sum"] + float(score), 1)
    sp["ev_loss_sum"] = round(sp["ev_loss_sum"] + float(ev_loss), 1)

    if mistake_tag and not is_optimal:
        mb = data["mistake_breakdown"]
        if mistake_tag not in mb:
            mb[mistake_tag] = {"count": 0, "blunder_count": 0, "total_ev_loss": 0.0}
        mb[mistake_tag]["count"] += 1
        if severity == "blunder":
            mb[mistake_tag]["blunder_count"] += 1
        mb[mistake_tag]["total_ev_loss"] = round(mb[mistake_tag]["total_ev_loss"] + float(ev_loss), 1)


def get_user_dashboard() -> Dict[str, Any]:
    data = _ensure_storage()
    data["integrated_profile"] = build_integrated_weakness_profile(data)
    return data


def record_drill_result(
    mode: str,
    is_optimal: bool,
    problem_data: Dict[str, Any],
    chosen_code: str,
    best_code: str,
    skill_axis: Optional[str] = None,
    mistake_tag: Optional[str] = None,
    severity: Optional[str] = None,
    ev_loss: float = 0.0,
    score: Optional[float] = None,
) -> Dict[str, Any]:
    data = _ensure_storage()
    stats = data["stats"]

    if mode == "efficiency":
        stats["efficiency_total"] = stats.get("efficiency_total", 0) + 1
        if is_optimal:
            stats["efficiency_optimal"] = stats.get("efficiency_optimal", 0) + 1
    else:
        stats["nanikiru_total"] = stats.get("nanikiru_total", 0) + 1
        if is_optimal:
            stats["nanikiru_ai_match"] = stats.get("nanikiru_ai_match", 0) + 1

    eff_axis = skill_axis or ("efficiency" if mode == "efficiency" else "efficiency")
    eff_sev = severity or ("optimal" if is_optimal else "mistake")
    eff_score = float(score) if score is not None else (100.0 if is_optimal else max(25.0, 100.0 - ev_loss * 0.42))
    eff_tag = None if is_optimal else (mistake_tag or "efficiency_loss")

    _accumulate_decision(
        data=data,
        skill_axis=eff_axis,
        is_optimal=is_optimal,
        score=eff_score,
        ev_loss=ev_loss,
        mistake_tag=eff_tag,
        severity=eff_sev,
    )

    entry = {
        "id": f"rec_{int(time.time() * 1000)}",
        "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
        "mode": mode,
        "is_optimal": is_optimal,
        "chosen_code": chosen_code,
        "best_code": best_code,
        "skill_axis": eff_axis,
        "mistake_tag": eff_tag,
        "mistake_label": MISTAKE_TAXONOMY[eff_tag]["label"] if eff_tag in MISTAKE_TAXONOMY else "最善一致",
        "severity": eff_sev,
        "ev_loss": round(ev_loss, 1),
        "problem": problem_data,
    }

    data["history"].insert(0, entry)
    data["history"] = data["history"][:150]

    # ミスした場合は苦手リストに登録（同じ手牌文字列の重複を防ぐ）
    hand_str = problem_data.get("hand_str", "")
    if not is_optimal and hand_str:
        existing = [m for m in data["mistakes"] if m.get("problem", {}).get("hand_str") == hand_str]
        if not existing:
            data["mistakes"].insert(0, entry)
            data["mistakes"] = data["mistakes"][:60]
    elif is_optimal and hand_str:
        for m in data["mistakes"]:
            if m.get("problem", {}).get("hand_str") == hand_str:
                m["resolved"] = True

    save_storage(data)
    return data["stats"]


def record_diagnostic_run(report: Dict[str, Any]) -> Dict[str, Any]:
    """
    弱点診断テストの完了結果を永続化し、5軸プロファイル・ミス原因・苦手リストへ統合反映する
    """
    data = _ensure_storage()

    # 各設問を5軸プロファイル＆原因別ミスへ反映
    for rev in report.get("reviews", []):
        _accumulate_decision(
            data=data,
            skill_axis=rev.get("axis", "efficiency"),
            is_optimal=bool(rev.get("is_optimal", False)),
            score=float(rev.get("score", 0.0)),
            ev_loss=float(rev.get("ev_loss", 0.0)),
            mistake_tag=rev.get("mistake_tag"),
            severity=rev.get("severity", "mistake"),
        )
        # 疑問手・悪手は苦手復習リストにも自動ストック
        if not rev.get("is_optimal") and rev.get("severity") in ("mistake", "blunder"):
            hand_str = rev.get("hand_str", "")
            existing = [m for m in data["mistakes"] if m.get("problem", {}).get("hand_str") == hand_str]
            if hand_str and not existing:
                data["mistakes"].insert(0, {
                    "id": f"diag_{int(time.time() * 1000)}_{rev.get('q_number', 0)}",
                    "timestamp": report.get("timestamp", time.strftime("%Y-%m-%d %H:%M:%S")),
                    "mode": "diagnostic",
                    "is_optimal": False,
                    "chosen_code": (rev.get("chosen_tile") or {}).get("code", ""),
                    "best_code": (rev.get("best_tile") or {}).get("code", ""),
                    "skill_axis": rev.get("axis"),
                    "mistake_tag": rev.get("mistake_tag"),
                    "mistake_label": rev.get("mistake_label"),
                    "severity": rev.get("severity"),
                    "ev_loss": rev.get("ev_loss", 0.0),
                    "problem": {
                        "title": rev.get("title", "診断問題"),
                        "category": rev.get("axis_name", "弱点診断"),
                        "hand_str": hand_str,
                        "dora_str": rev.get("dora_str", "1m"),
                        "turn": rev.get("turn", 6),
                    },
                })
                data["mistakes"] = data["mistakes"][:60]

    # 成長グラフ用に軽量なサマリーレコードを保存
    axis_scores = {
        ax: info.get("score")
        for ax, info in (report.get("axis_summary") or {}).items()
    }
    run_summary = {
        "id": f"run_{int(time.time() * 1000)}",
        "timestamp": report.get("timestamp", time.strftime("%Y-%m-%d %H:%M:%S")),
        "mode": report.get("mode", "quick"),
        "total_questions": report.get("total_questions", 0),
        "elapsed_seconds": report.get("elapsed_seconds", 0),
        "overall_score": report.get("overall_score", 0.0),
        "match_rate": report.get("match_rate", 0.0),
        "blunder_rate": report.get("blunder_rate", 0.0),
        "avg_ev_loss": report.get("avg_ev_loss", 0.0),
        "rank_name": (report.get("rank_info") or {}).get("rank_name", ""),
        "tier": (report.get("rank_info") or {}).get("tier", ""),
        "axis_scores": axis_scores,
        "top_issue": (report.get("priority_issues") or [{}])[0].get("label", "なし"),
    }
    data["diagnostic_runs"].insert(0, run_summary)
    data["diagnostic_runs"] = data["diagnostic_runs"][:40]

    save_storage(data)
    return run_summary


def record_match_round(
    round_label: str,
    result_type: str,  # 'tsumo', 'ron', 'draw'
    user_won: bool,
    user_dealt_in: bool,
    user_riichi: bool,
    user_melded: bool,
    win_points: int,
    reviews: List[Dict[str, Any]],
    meld_reviews: Optional[List[Dict[str, Any]]] = None,
    blind_mode: bool = False,
) -> Dict[str, Any]:
    """
    AI対局1局終了時のスタッツ・毎巡の悪手分類を永続化する
    """
    data = _ensure_storage()
    stats = data["stats"]

    stats["rounds_played"] = stats.get("rounds_played", 0) + 1
    stats["games_played"] = stats.get("games_played", 0) + 1
    if user_won:
        stats["rounds_won"] = stats.get("rounds_won", 0) + 1
        stats["total_win_points"] = stats.get("total_win_points", 0) + int(win_points)
    if user_dealt_in:
        stats["rounds_dealt_in"] = stats.get("rounds_dealt_in", 0) + 1
    if user_riichi:
        stats["rounds_riichi"] = stats.get("rounds_riichi", 0) + 1
    if user_melded:
        stats["rounds_meld"] = stats.get("rounds_meld", 0) + 1

    round_turns = len(reviews)
    round_matches = 0
    round_blunders = 0
    round_ev_loss = 0.0

    for rev in reviews:
        is_opt = bool(rev.get("is_match", False))
        ev_loss = float(rev.get("ev_loss", 0.0))
        sev = rev.get("severity", "optimal" if is_opt else ("blunder" if ev_loss >= 150 else "mistake"))
        score = float(rev.get("score", 100.0 if is_opt else max(0.0, 100.0 - ev_loss * 0.42)))
        axis = rev.get("skill_axis", "efficiency")
        m_tag = rev.get("mistake_tag")

        if is_opt:
            round_matches += 1
        if sev == "blunder":
            round_blunders += 1
        round_ev_loss += ev_loss

        _accumulate_decision(
            data=data,
            skill_axis=axis,
            is_optimal=is_opt,
            score=score,
            ev_loss=ev_loss,
            mistake_tag=m_tag,
            severity=sev,
        )

    for mrev in (meld_reviews or []):
        if not mrev.get("is_match", True):
            _accumulate_decision(
                data=data,
                skill_axis="decision",
                is_optimal=False,
                score=62.0,
                ev_loss=float(mrev.get("ev_loss", 70.0)),
                mistake_tag="meld_judge",
                severity="mistake",
            )

    stats["total_turn_reviews"] = stats.get("total_turn_reviews", 0) + round_turns
    stats["total_ai_matches"] = stats.get("total_ai_matches", 0) + round_matches
    stats["total_blunders"] = stats.get("total_blunders", 0) + round_blunders
    stats["total_ev_loss"] = round(stats.get("total_ev_loss", 0.0) + round_ev_loss, 1)

    match_entry = {
        "id": f"match_{int(time.time() * 1000)}",
        "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
        "round_label": round_label,
        "result_type": result_type,
        "user_won": user_won,
        "user_dealt_in": user_dealt_in,
        "user_riichi": user_riichi,
        "user_melded": user_melded,
        "win_points": win_points,
        "blind_mode": blind_mode,
        "turns": round_turns,
        "ai_match_rate": round((round_matches / round_turns) * 100.0, 1) if round_turns > 0 else 100.0,
        "blunders": round_blunders,
        "avg_ev_loss": round(round_ev_loss / round_turns, 1) if round_turns > 0 else 0.0,
    }
    data["match_history"].insert(0, match_entry)
    data["match_history"] = data["match_history"][:50]

    save_storage(data)
    return match_entry


def build_integrated_weakness_profile(data: Dict[str, Any]) -> Dict[str, Any]:
    """
    診断テスト・ドリル・AI対局のすべてを統合した5軸プロファイル・改善優先度Top3・対局スタッツを生成する
    """
    sp = data.get("skill_profile", {})
    mb = data.get("mistake_breakdown", {})
    stats = data.get("stats", {})
    runs = data.get("diagnostic_runs", [])

    axes_out = {}
    total_samples = 0
    weighted_score_sum = 0.0
    total_blunders_mb = 0

    for ax, meta in SKILL_AXIS_META.items():
        rec = sp.get(ax, {"total": 0, "optimal": 0, "score_sum": 0.0, "ev_loss_sum": 0.0})
        cnt = rec.get("total", 0)
        avg_score = round(rec["score_sum"] / cnt, 1) if cnt > 0 else None
        match_rate = round((rec["optimal"] / cnt) * 100.0, 1) if cnt > 0 else None
        avg_loss = round(rec["ev_loss_sum"] / cnt, 1) if cnt > 0 else 0.0

        axes_out[ax] = {
            "axis": ax,
            "name": meta["name"],
            "short": meta["short"],
            "icon": meta["icon"],
            "desc": meta["desc"],
            "score": avg_score,
            "match_rate": match_rate,
            "avg_ev_loss": avg_loss,
            "samples": cnt,
        }
        if cnt > 0 and avg_score is not None:
            total_samples += cnt
            weighted_score_sum += rec["score_sum"]

    overall_score = round(weighted_score_sum / total_samples, 1) if total_samples > 0 else None

    # 原因別ミスを損失インパクト順にランキング
    priority_issues = []
    for tag, mrec in mb.items():
        if mrec.get("count", 0) <= 0:
            continue
        meta = MISTAKE_TAXONOMY.get(tag, MISTAKE_TAXONOMY["efficiency_loss"])
        total_blunders_mb += mrec.get("blunder_count", 0)
        priority_issues.append({
            "tag": tag,
            "label": meta["label"],
            "axis": meta["axis"],
            "short_tip": meta["short_tip"],
            "drill_topic": meta["drill_topic"],
            "count": mrec.get("count", 0),
            "blunder_count": mrec.get("blunder_count", 0),
            "total_ev_loss": round(mrec.get("total_ev_loss", 0.0), 1),
        })

    priority_issues.sort(key=lambda x: (-x["total_ev_loss"], -x["blunder_count"], -x["count"]))
    loss_sum_all = sum(x["total_ev_loss"] for x in priority_issues) or 1.0
    for idx, issue in enumerate(priority_issues):
        issue["priority_rank"] = idx + 1
        issue["loss_share_pct"] = round((issue["total_ev_loss"] / loss_sum_all) * 100.0, 1)

    blunder_rate = round((total_blunders_mb / total_samples) * 100.0, 1) if total_samples > 0 else 0.0
    rank_info = estimate_mahjong_rank(overall_score, blunder_rate) if overall_score is not None else {
        "rank_name": "未計測（弱点診断テストを実行してください）",
        "tier": "-",
        "color": "#94a3b8",
        "summary": "まずは約3分の「クイック弱点診断（15問）」を受けると、5軸レーダーと改善優先度が瞬時に算出されます。",
    }

    # 対局スタッツ
    rp = stats.get("rounds_played", 0)
    tr = stats.get("total_turn_reviews", 0)
    match_stats = {
        "rounds_played": rp,
        "win_rate": round((stats.get("rounds_won", 0) / rp) * 100.0, 1) if rp > 0 else 0.0,
        "deal_in_rate": round((stats.get("rounds_dealt_in", 0) / rp) * 100.0, 1) if rp > 0 else 0.0,
        "riichi_rate": round((stats.get("rounds_riichi", 0) / rp) * 100.0, 1) if rp > 0 else 0.0,
        "meld_rate": round((stats.get("rounds_meld", 0) / rp) * 100.0, 1) if rp > 0 else 0.0,
        "avg_win_points": round(stats.get("total_win_points", 0) / stats["rounds_won"]) if stats.get("rounds_won", 0) > 0 else 0,
        "ai_match_rate": round((stats.get("total_ai_matches", 0) / tr) * 100.0, 1) if tr > 0 else 0.0,
        "blunder_rate": round((stats.get("total_blunders", 0) / tr) * 100.0, 1) if tr > 0 else 0.0,
        "avg_ev_loss": round(stats.get("total_ev_loss", 0.0) / tr, 1) if tr > 0 else 0.0,
    }

    # 実戦スタッツ連動の追加処方箋コメント
    match_insight = ""
    if rp >= 3:
        if match_stats["deal_in_rate"] >= 16.0:
            match_insight = f"実戦対局の放銃率が {match_stats['deal_in_rate']}% と高めです。押し引きとベタオリ手順の改善が最優先で効きます。"
        elif match_stats["win_rate"] <= 18.0:
            match_insight = f"実戦対局の和了率が {match_stats['win_rate']}% と低めです。牌効率と先制リーチ判断を磨くと安定して勝てるようになります。"
        else:
            match_insight = f"実戦対局は和了率 {match_stats['win_rate']}%・放銃率 {match_stats['deal_in_rate']}% と良好なバランスです。"

    # 今日の特訓処方箋
    prescriptions = []
    for issue in priority_issues[:3]:
        ax_meta = SKILL_AXIS_META.get(issue["axis"], SKILL_AXIS_META["efficiency"])
        prescriptions.append({
            "priority": issue["priority_rank"],
            "title": f"優先改善 #{issue['priority_rank']}：{issue['label']}（累積損失シェア {issue['loss_share_pct']}%）",
            "detail": f"これまでの累計で {issue['count']}回発生（うち大悪手 {issue['blunder_count']}回・累積EVロス {issue['total_ev_loss']}）。{issue['short_tip']}",
            "action_axis": issue["axis"],
            "action_label": f"{ax_meta['icon']} {ax_meta['name']} 集中特訓(5問)",
            "drill_topic": issue["drill_topic"],
        })

    return {
        "total_samples": total_samples,
        "overall_score": overall_score,
        "blunder_rate": blunder_rate,
        "rank_info": rank_info,
        "axes": axes_out,
        "priority_issues": priority_issues[:6],
        "prescriptions": prescriptions,
        "match_stats": match_stats,
        "match_insight": match_insight,
        "recent_runs": list(reversed(runs[:12])),  # 古い順にして折れ線グラフへそのまま渡せる
        "latest_run": runs[0] if runs else None,
    }


def remove_mistake(mistake_id: str) -> List[Dict]:
    data = _ensure_storage()
    data["mistakes"] = [m for m in data["mistakes"] if m.get("id") != mistake_id]
    save_storage(data)
    return data["mistakes"]


def add_bookmark(bookmark_payload: Dict[str, Any]) -> List[Dict]:
    data = _ensure_storage()
    item = {
        "id": f"bm_{int(time.time() * 1000)}",
        "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
        **bookmark_payload,
    }
    data["bookmarks"].insert(0, item)
    data["bookmarks"] = data["bookmarks"][:50]
    save_storage(data)
    return data["bookmarks"]


def export_user_progress() -> Dict[str, Any]:
    """学習履歴・統計・苦手リスト・ブックマーク一式をエクスポート用に取得する"""
    return _ensure_storage()


def import_user_progress(payload: Dict[str, Any]) -> Dict[str, Any]:
    """外部からインポートされた学習履歴JSONを検証・補完して保存する"""
    if not isinstance(payload, dict):
        raise ValueError("学習データの形式が不正です（JSONオブジェクトを指定してください）。")
    expected_keys = {"stats", "skill_profile", "mistakes", "bookmarks", "diagnostic_runs"}
    if not any(k in payload for k in expected_keys):
        raise ValueError("雀神スタジオの学習データJSONではありません。")

    merged = json.loads(json.dumps(DEFAULT_DATA))
    for k in DEFAULT_DATA:
        if k in payload and isinstance(payload[k], type(DEFAULT_DATA[k])):
            merged[k] = payload[k]

    for sk, sv in DEFAULT_STATS.items():
        if sk not in merged["stats"]:
            merged["stats"][sk] = sv
    for ax in SKILL_AXIS_META:
        if ax not in merged["skill_profile"]:
            merged["skill_profile"][ax] = {"total": 0, "optimal": 0, "score_sum": 0.0, "ev_loss_sum": 0.0}

    save_storage(merged)
    return get_user_dashboard()


def _ensure_nanikiru_profile(data: Dict[str, Any]) -> Dict[str, Any]:
    prof = data.get("nanikiru_profile")
    if not isinstance(prof, dict):
        prof = {"category_stats": {}, "tendency_counts": {}, "recent_sessions": []}
        data["nanikiru_profile"] = prof
    prof.setdefault("category_stats", {})
    prof.setdefault("tendency_counts", {})
    prof.setdefault("recent_sessions", [])
    return prof


def record_nanikiru_single_choice(
    tags: List[str],
    scoring: Dict[str, Any],
) -> Dict[str, Any]:
    """通常1問演習の連続評価スコアを nanikiru_profile へ蓄積する"""
    from backend.nanikiru.shape_detector import NANIKIRU_CATEGORIES, build_nanikiru_weakness_report

    data = _ensure_storage()
    prof = _ensure_nanikiru_profile(data)
    cat_stats = prof["category_stats"]
    t_counts = prof["tendency_counts"]

    valid_tags = [t for t in (tags or []) if t in NANIKIRU_CATEGORIES] or ["good_shape"]
    for tg in valid_tags:
        st = cat_stats.setdefault(
            tg,
            {"count": 0, "score_sum": 0.0, "ev_loss_sum": 0.0, "optimal_count": 0, "good_count": 0},
        )
        st["count"] += 1
        st["score_sum"] = round(float(st["score_sum"]) + float(scoring.get("continuous_score", 0.0)), 1)
        st["ev_loss_sum"] = round(float(st["ev_loss_sum"]) + float(scoring.get("ev_loss", 0.0)), 1)
        if scoring.get("is_optimal"):
            st["optimal_count"] += 1
        if scoring.get("is_good"):
            st["good_count"] += 1

    for tt in scoring.get("tendency_tags") or []:
        t_counts[tt] = int(t_counts.get(tt, 0)) + 1

    save_storage(data)
    return build_nanikiru_weakness_report(cat_stats, t_counts)


def record_nanikiru_session_result(graded: Dict[str, Any]) -> Dict[str, Any]:
    """ブラインド連続演習／苦手特訓セッションの連続評価結果を永続化する"""
    from backend.nanikiru.shape_detector import build_nanikiru_weakness_report

    data = _ensure_storage()
    prof = _ensure_nanikiru_profile(data)
    cat_stats = prof["category_stats"]
    t_counts = prof["tendency_counts"]

    for tg, delta in (graded.get("category_stats_delta") or {}).items():
        st = cat_stats.setdefault(
            tg,
            {"count": 0, "score_sum": 0.0, "ev_loss_sum": 0.0, "optimal_count": 0, "good_count": 0},
        )
        st["count"] += int(delta.get("count", 0))
        st["score_sum"] = round(float(st["score_sum"]) + float(delta.get("score_sum", 0.0)), 1)
        st["ev_loss_sum"] = round(float(st["ev_loss_sum"]) + float(delta.get("ev_loss_sum", 0.0)), 1)
        st["optimal_count"] += int(delta.get("optimal_count", 0))
        st["good_count"] += int(delta.get("good_count", 0))

    for tt, inc in (graded.get("tendency_counts_delta") or {}).items():
        t_counts[tt] = int(t_counts.get(tt, 0)) + int(inc)

    # 全体スタッツ・苦手リストにも反映（82点未満の明らかな改善余地ありのみ苦手ストック）
    stats = data["stats"]
    for item in graded.get("items") or []:
        sc = item["scoring"]
        prob = item["problem"]
        stats["nanikiru_total"] = stats.get("nanikiru_total", 0) + 1
        if sc.get("is_optimal"):
            stats["nanikiru_ai_match"] = stats.get("nanikiru_ai_match", 0) + 1
        if float(sc.get("continuous_score", 100.0)) < 70.0 and prob.get("hand_str"):
            existing = [m for m in data["mistakes"] if m.get("problem", {}).get("hand_str") == prob["hand_str"]]
            if not existing:
                data["mistakes"].insert(0, {
                    "id": f"nk_{int(time.time() * 1000)}_{item.get('index', 0)}",
                    "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
                    "mode": "nanikiru",
                    "is_optimal": False,
                    "chosen_code": sc.get("chosen_code", ""),
                    "best_code": sc.get("best_code", ""),
                    "skill_axis": "efficiency",
                    "mistake_tag": (sc.get("tendency_tags") or ["efficiency_loss"])[0],
                    "mistake_label": sc.get("grade_label", "改善余地あり"),
                    "severity": "blunder" if sc.get("continuous_score", 0) < 42 else "mistake",
                    "ev_loss": sc.get("ev_loss", 0.0),
                    "problem": {
                        "title": prob.get("title", "実戦何切る"),
                        "category": prob.get("category", "実戦何切る"),
                        "hand_str": prob.get("hand_str", ""),
                        "dora_str": (prob.get("dora_indicators") or [{}])[0].get("code", "1m"),
                        "turn": prob.get("turn", 6),
                        "opponents": prob.get("opponents") or [],
                    },
                })
                data["mistakes"] = data["mistakes"][:60]

    sess_sum = (graded.get("report") or {}).get("session_summary")
    if sess_sum:
        prof["recent_sessions"].insert(0, {
            "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
            "mode": graded.get("mode", "blind_eval"),
            **sess_sum,
        })
        prof["recent_sessions"] = prof["recent_sessions"][:30]

    save_storage(data)
    return build_nanikiru_weakness_report(cat_stats, t_counts)


def get_nanikiru_profile_summary() -> Dict[str, Any]:
    """永続化された実戦何切るの8カテゴリ連続評価プロファイル＆長所・弱点レポートを返す"""
    from backend.nanikiru.bank import load_nanikiru_bank
    from backend.nanikiru.shape_detector import NANIKIRU_CATEGORIES, build_nanikiru_weakness_report

    data = _ensure_storage()
    prof = _ensure_nanikiru_profile(data)
    report = build_nanikiru_weakness_report(prof["category_stats"], prof["tendency_counts"])
    bank = load_nanikiru_bank()
    bank_tag_counts = {k: 0 for k in NANIKIRU_CATEGORIES}
    for p in bank:
        for tg in p.get("tags") or []:
            if tg in bank_tag_counts:
                bank_tag_counts[tg] += 1
    report["recent_sessions"] = list(prof.get("recent_sessions") or [])[:10]
    report["bank_info"] = {
        "total_problems": len(bank),
        "tag_counts": bank_tag_counts,
    }
    return report
