import math
from typing import Any, Dict, List, Optional, Tuple

from backend.tiles import tiles136_to_counts34

NANIKIRU_CATEGORIES: Dict[str, Dict[str, str]] = {
    "shape_4": {
        "id": "shape_4",
        "label": "4枚形（中膨れ・四連・亜両面）",
        "short": "4枚形",
        "icon": "4️⃣",
        "description": "3445（中膨れ）・3456（四連形）・3345（亜両面）など、4枚複合形の正しい捌き方",
    },
    "shape_7": {
        "id": "shape_7",
        "label": "7枚形（連続複合ブロック）",
        "short": "7枚形",
        "icon": "7️⃣",
        "description": "2344567・3345678 など、同色7枚の複合形から最広受け入れ・良形を見抜く力",
    },
    "shape_10": {
        "id": "shape_10",
        "label": "10枚形（多面張・一色複合）",
        "short": "10枚形",
        "icon": "🔟",
        "description": "同色9〜11枚の清一色・混一色寄り複合形での面子分解と多面張・待ち取り",
    },
    "taatsu_over": {
        "id": "taatsu_over",
        "label": "ターツオーバー（6ブロック選択）",
        "short": "6ブロック",
        "icon": "🧩",
        "description": "6ブロックある手牌でどのターツ・対子を払うべきかの優劣比較",
    },
    "speed_vs_value": {
        "id": "speed_vs_value",
        "label": "受け入れ枚数 vs 打点バランス",
        "short": "受け入れvs打点",
        "icon": "⚖️",
        "description": "最大受け入れとドラ・三色・タンヤオ・一盃口などの打点上昇の天秤判断",
    },
    "good_shape": {
        "id": "good_shape",
        "label": "良形変化・完全イーシャンテン",
        "short": "良形構想",
        "icon": "✨",
        "description": "愚形回避・ヘッドレス解消・好形率を高めるターツ構成と手組力",
    },
    "push_fold": {
        "id": "push_fold",
        "label": "他家リーチ・河の危険度＆押し引き",
        "short": "押し引き",
        "icon": "🛡️",
        "description": "他家の河・リーチ・副露を踏まえた押し引き・回し打ち・安全度比較",
    },
    "score_context": {
        "id": "score_context",
        "label": "点数状況・局・オーラス判断",
        "short": "点況判断",
        "icon": "🏆",
        "description": "南場・オーラス・トップ目／ラス目での点差とルールに応じた打牌選択",
    },
}

TENDENCY_META: Dict[str, Dict[str, str]] = {
    "over_speed_low_value": {
        "label": "受け入れ重視で打点・手役を落としやすい",
        "advice": "枚数差が2〜4枚程度なら、ドラ使い切り・タンヤオ・三色・一盃口など1翻以上の打点上昇を優先する比較を意識しましょう。",
    },
    "over_value_low_speed": {
        "label": "打点・手役を追いすぎて受け入れ枚数を損しやすい",
        "advice": "遠い手役や低確率の打点より、シャンテン維持・広い受け入れによる先制聴牌の価値を再確認しましょう。",
    },
    "shape_4_blindspot": {
        "label": "4枚形（中膨れ・四連形・亜両面）の捌きでロスが出やすい",
        "advice": "ヘッド有無に応じて「四連形は雀頭作り最強」「中膨れは両面固定に優秀」といった4枚形の基本定石を反復しましょう。",
    },
    "shape_7_blindspot": {
        "label": "7枚形（連続7枚複合ブロック）の分解を見落としやすい",
        "advice": "7枚形は「1面子＋4枚形」に分解して考えると、切るべき端牌や重なり有効牌が一気に見えやすくなります。",
    },
    "shape_10_blindspot": {
        "label": "10枚形（多面張・一色寄り）のブロック整理が課題",
        "advice": "一色に10枚前後集まった時は、暗刻・順子を1つ抜き出して残りの7枚形・4枚形に落とし込む習慣をつけましょう。",
    },
    "good_shape_miss": {
        "label": "良形率・完全イーシャンテンへの変化を見落としやすい",
        "advice": "単純な受け入れ枚数だけでなく「テンパイ時に両面以上になる割合（良形率）」も合わせて比較する癖をつけましょう。",
    },
    "push_too_hard": {
        "label": "他家リーチ・仕掛けに対して押しすぎる傾向",
        "advice": "愚形・安手の1シャンテンから無スジ中張牌を押すリスクと、現物・中スジで回る価値を比較しましょう。",
    },
    "fold_too_passive": {
        "label": "勝負手・好形手牌で引きすぎて期待値を逃す傾向",
        "advice": "ドラ持ち良形テンパイ級や親番勝負手では、見合うリスクなら真っ直ぐ押すバランスも大切です。",
    },
    "taatsu_over_miss": {
        "label": "6ブロック（ターツオーバー）時の払うターツ比較が課題",
        "advice": "ペンチャン・カンチャン・対子の優劣は「ドラ絡み」「良形変化の多さ」「河の枚数（枯れ具合）」の3点で比較しましょう。",
    },
}

SUIT_CHARS = ("m", "p", "s")


def _format_cluster_str(suit: str, slice9: List[int], start: int, end: int) -> str:
    parts: List[str] = []
    for idx in range(start, end + 1):
        parts.append(str(idx + 1) * slice9[idx])
    return "".join(parts) + suit


def inspect_suit_clusters(counts34: List[int]) -> Dict[str, Any]:
    """
    手牌中の数牌スートから連結ブロック（4枚形・7枚形・10枚形）を厳密に検出する。
    """
    shape4_list: List[str] = []
    shape7_list: List[str] = []
    shape10_list: List[str] = []

    for s_idx, sc in enumerate(SUIT_CHARS):
        sl = counts34[s_idx * 9:(s_idx + 1) * 9]
        total_suit = sum(sl)
        if total_suit >= 9:
            # 同色9〜11枚（特に10枚形）
            first_i = next(i for i in range(9) if sl[i] > 0)
            last_i = max(i for i in range(9) if sl[i] > 0)
            shape10_list.append(_format_cluster_str(sc, sl, first_i, last_i))

        # 隣接(ギャップ0)またはカンチャン連結(ギャップ1)の塊を抽出
        i = 0
        while i < 9:
            if sl[i] == 0:
                i += 1
                continue
            start = i
            j = i
            while j + 1 < 9:
                if sl[j + 1] > 0:
                    j += 1
                elif j + 2 < 9 and sl[j + 2] > 0 and (j - start) <= 4:
                    j += 2
                else:
                    break
            cluster_tiles = sum(sl[start:j + 1])
            c_str = _format_cluster_str(sc, sl, start, j)
            if cluster_tiles == 4 and (j - start) <= 4:
                # 四連形・中膨れ・亜両面・ノベタン・飛び4枚など典型的な4枚形
                distinct = sum(1 for k in range(start, j + 1) if sl[k] > 0)
                if distinct >= 3:
                    shape4_list.append(c_str)
            elif 6 <= cluster_tiles <= 8 and total_suit < 9:
                # 7枚形（6〜8枚の連結複合形、特に7枚を最優先）
                if cluster_tiles == 7 or (cluster_tiles in (6, 8) and (j - start) >= 3):
                    shape7_list.append(c_str)
            i = j + 1

        # スート全体がちょうど7枚で連結性が高い場合も7枚形として検出
        if total_suit == 7 and not shape7_list:
            first_i = next(idx for idx in range(9) if sl[idx] > 0)
            last_i = max(idx for idx in range(9) if sl[idx] > 0)
            if last_i - first_i <= 7:
                shape7_list.append(_format_cluster_str(sc, sl, first_i, last_i))

    return {
        "shape_4_examples": shape4_list,
        "shape_7_examples": shape7_list,
        "shape_10_examples": shape10_list,
    }


def _count_rough_blocks(counts34: List[int]) -> int:
    """手牌の概算ブロック数（完成面子＋ターツ＋対子）を数え、6ブロック(ターツオーバー)を判定"""
    blocks = 0
    for s_idx in range(3):
        sl = list(counts34[s_idx * 9:(s_idx + 1) * 9])
        # 刻子・順子を貪欲抽出してからターツ・対子をカウント
        for i in range(9):
            while sl[i] >= 3:
                sl[i] -= 3
                blocks += 1
        for i in range(7):
            while sl[i] >= 1 and sl[i + 1] >= 1 and sl[i + 2] >= 1:
                sl[i] -= 1
                sl[i + 1] -= 1
                sl[i + 2] -= 1
                blocks += 1
        for i in range(9):
            if sl[i] >= 2:
                sl[i] -= 2
                blocks += 1
        for i in range(8):
            if sl[i] >= 1 and sl[i + 1] >= 1:
                sl[i] -= 1
                sl[i + 1] -= 1
                blocks += 1
        for i in range(7):
            if sl[i] >= 1 and sl[i + 2] >= 1:
                sl[i] -= 1
                sl[i + 2] -= 1
                blocks += 1
    for z in range(27, 34):
        if counts34[z] >= 2:
            blocks += 1
    return blocks


def detect_nanikiru_tags(
    tiles136: List[int],
    ai_analysis: Dict[str, Any],
    opponents: Optional[List[Dict[str, Any]]] = None,
    round_wind: int = 0,
    kyoku_index: int = 0,
    scores: Optional[List[int]] = None,
) -> Dict[str, Any]:
    """
    手牌形状・AI候補分布・場況から、問題に該当するカテゴリタグ一覧と難易度・具体形メモを算出する。
    """
    counts34 = tiles136_to_counts34(tiles136)
    clusters = inspect_suit_clusters(counts34)
    tags: List[str] = []
    notes: List[str] = []

    if clusters["shape_10_examples"]:
        tags.append("shape_10")
        notes.append(f"10枚形: {', '.join(clusters['shape_10_examples'])}")
    if clusters["shape_7_examples"]:
        tags.append("shape_7")
        notes.append(f"7枚形: {', '.join(clusters['shape_7_examples'])}")
    if clusters["shape_4_examples"]:
        tags.append("shape_4")
        notes.append(f"4枚形: {', '.join(clusters['shape_4_examples'][:2])}")

    if _count_rough_blocks(counts34) >= 6:
        tags.append("taatsu_over")

    cands = ai_analysis.get("candidates") or []
    best = cands[0] if cands else None
    top_cands = cands[:5]

    if best and len(top_cands) >= 2:
        max_uk_cand = max(top_cands, key=lambda c: c.get("ukeire_count", 0))
        max_pt_cand = max(top_cands, key=lambda c: c.get("est_points", 0))
        # 最大受け入れと最善が異なる、または上位候補間で打点差1000点以上＆受け入れ差2枚以上
        uk_diff = abs(max_uk_cand.get("ukeire_count", 0) - best.get("ukeire_count", 0))
        pt_spread = max_pt_cand.get("est_points", 0) - min(c.get("est_points", 0) for c in top_cands[:3])
        if (max_uk_cand["tile"]["tile34"] != best["tile"]["tile34"] and uk_diff >= 2) or (pt_spread >= 1200 and uk_diff >= 1):
            tags.append("speed_vs_value")

        # 良形率の差が大きい場合
        gs_vals = [c.get("good_shape_rate", 0.0) for c in top_cands[:4] if c.get("shanten_after", 9) <= 1]
        if len(gs_vals) >= 2 and (max(gs_vals) - min(gs_vals)) >= 14.0:
            tags.append("good_shape")

    opponents = opponents or []
    has_riichi = any(o.get("is_riichi", False) for o in opponents)
    has_heavy_meld = any(len(o.get("melds") or []) >= 2 for o in opponents)
    if has_riichi or has_heavy_meld:
        tags.append("push_fold")

    if scores and len(scores) == 4:
        my_score = int(scores[0])
        spread = max(scores) - min(scores)
        if round_wind >= 1 or kyoku_index >= 4 or spread >= 14000 or my_score <= 18000 or my_score >= 34000:
            tags.append("score_context")

    if not tags:
        tags.append("good_shape")

    # 難易度判定: 上位候補の競り具合と複雑さから standard / hard / expert を分類
    second = cands[1] if len(cands) >= 2 else None
    prob_gap = (best.get("ai_prob", 100.0) - second.get("ai_prob", 0.0)) if (best and second) else 100.0
    ev_gap = (best.get("ev_score", 0.0) - second.get("ev_score", 0.0)) if (best and second) else 200.0

    if prob_gap <= 22.0 or ev_gap <= 28.0 or "shape_10" in tags or "shape_7" in tags:
        difficulty = "expert" if (prob_gap <= 15.0 or "shape_10" in tags) else "hard"
    elif prob_gap <= 45.0 or has_riichi or "speed_vs_value" in tags:
        difficulty = "hard"
    else:
        difficulty = "standard"

    primary_tag = tags[0]
    return {
        "tags": tags,
        "primary_tag": primary_tag,
        "shape_notes": notes,
        "difficulty": difficulty,
        "clusters": clusters,
    }


def score_nanikiru_choice(
    ai_analysis: Dict[str, Any],
    chosen_tile34: int,
    chosen_aka: bool = False,
    problem_tags: Optional[List[str]] = None,
    has_riichi_threat: bool = False,
) -> Dict[str, Any]:
    """
    0/100の二値判定ではなく、最善手との評価値差(ev_loss / miai_pt_loss)と
    AI支持確率比から、0〜100点の連続評価スコア・グレード(S/A/B/C/D)・
    具体的なミス傾向タグを算出する。
    """
    cands = ai_analysis.get("candidates") or []
    best = ai_analysis.get("best_choice") or (cands[0] if cands else None)
    if not best:
        return {
            "continuous_score": 100.0,
            "grade": "S",
            "grade_label": "最善一致",
            "is_optimal": True,
            "is_good": True,
            "ev_loss": 0.0,
            "miai_pt_loss": 0.0,
            "chosen_rank": 1,
            "chosen_prob": 100.0,
            "best_prob": 100.0,
            "tendency_tags": [],
            "feedback_short": "評価完了",
        }

    chosen = None
    for c in cands:
        if c["tile"]["tile34"] == chosen_tile34 and bool(c["tile"].get("aka", False)) == bool(chosen_aka):
            chosen = c
            break
    if chosen is None:
        for c in cands:
            if c["tile"]["tile34"] == chosen_tile34:
                chosen = c
                break
    if chosen is None:
        chosen = cands[-1]

    best_ev = float(best.get("ev_score", 0.0))
    chosen_ev = float(chosen.get("ev_score", best_ev - 200.0))
    ev_loss = round(max(0.0, best_ev - chosen_ev), 1)

    best_pt = best.get("miai_pt")
    chosen_pt = chosen.get("miai_pt")
    miai_pt_loss = (
        round(max(0.0, float(best_pt) - float(chosen_pt)), 3)
        if (best_pt is not None and chosen_pt is not None)
        else round(ev_loss / 350.0, 3)
    )

    best_prob = float(best.get("ai_prob", 50.0))
    chosen_prob = float(chosen.get("ai_prob", 0.0))
    chosen_rank = int(chosen.get("rank", len(cands)))

    is_optimal = (
        chosen["tile"]["tile34"] == best["tile"]["tile34"]
        and bool(chosen["tile"].get("aka", False)) == bool(best["tile"].get("aka", False))
    )

    if is_optimal or (ev_loss <= 1.0 and chosen_rank == 1):
        cont_score = 100.0
    else:
        # 滑らかな連続減衰: 評価値が僅差なら85〜96点と高く評価する
        # ev_loss=10 -> 90.0, ev_loss=25 -> 76.9, ev_loss=50 -> 59.1, ev_loss=100 -> 34.9
        base_score = 100.0 * math.exp(-ev_loss / 95.0)
        # 接戦でAI支持率が近い有力次善手には最大+12点ボーナス（上限97点）
        prob_ratio = min(1.0, chosen_prob / max(best_prob, 1.0))
        prob_bonus = 12.0 * (prob_ratio ** 0.75) if chosen_prob >= 5.0 else 0.0
        # 絶対確率ボーナス（例: 推奨度30%超なら十分有力な選択肢）
        abs_bonus = 5.0 if chosen_prob >= 28.0 else (2.5 if chosen_prob >= 15.0 else 0.0)
        cont_score = min(97.0, max(5.0, base_score + prob_bonus + abs_bonus))
        # シャンテン戻し（押し引き局面以外）は過大評価しないよう抑制
        if (
            not has_riichi_threat
            and chosen.get("shanten_after", 0) > best.get("shanten_after", 0)
            and ev_loss > 45.0
        ):
            cont_score = min(cont_score, 58.0)

    cont_score = round(cont_score, 1)

    if cont_score >= 95.0:
        grade, grade_label = "S", "最善一致"
    elif cont_score >= 82.0:
        grade, grade_label = "A", "有力な次善（高評価）"
    elif cont_score >= 65.0:
        grade, grade_label = "B", "許容範囲（小ロス）"
    elif cont_score >= 42.0:
        grade, grade_label = "C", "疑問手（改善余地あり）"
    else:
        grade, grade_label = "D", "大きな見落とし"

    # 82点未満（明確な改善余地がある選択）からミス傾向タグを抽出
    tendency_tags: List[str] = []
    tags_set = set(problem_tags or [])
    if cont_score < 82.0:
        c_uk = int(chosen.get("ukeire_count", 0))
        b_uk = int(best.get("ukeire_count", 0))
        c_pts = int(chosen.get("est_points", 0))
        b_pts = int(best.get("est_points", 0))
        c_gs = float(chosen.get("good_shape_rate", 0.0))
        b_gs = float(best.get("good_shape_rate", 0.0))
        c_danger = float((chosen.get("safety") or {}).get("danger_pct", 0.0))
        b_danger = float((best.get("safety") or {}).get("danger_pct", 0.0))

        if has_riichi_threat and (c_danger - b_danger) >= 8.0:
            tendency_tags.append("push_too_hard")
        elif has_riichi_threat and (b_danger - c_danger) >= 6.0 and chosen.get("shanten_after", 0) > best.get("shanten_after", 0):
            tendency_tags.append("fold_too_passive")
        elif c_uk >= b_uk - 1 and (b_pts - c_pts) >= 900:
            tendency_tags.append("over_speed_low_value")
        elif c_pts >= b_pts + 600 and (b_uk - c_uk) >= 3:
            tendency_tags.append("over_value_low_speed")
        elif (b_gs - c_gs) >= 12.0:
            tendency_tags.append("good_shape_miss")

        if "shape_10" in tags_set:
            tendency_tags.append("shape_10_blindspot")
        elif "shape_7" in tags_set:
            tendency_tags.append("shape_7_blindspot")
        elif "shape_4" in tags_set:
            tendency_tags.append("shape_4_blindspot")
        elif "taatsu_over" in tags_set and not tendency_tags:
            tendency_tags.append("taatsu_over_miss")

    if is_optimal:
        fb = f"最善手【打 {chosen['tile']['name']}】に完全一致（評価スコア 100点）"
    elif cont_score >= 82.0:
        fb = (
            f"最善【打 {best['tile']['name']}】と僅差の有力選択！"
            f"【打 {chosen['tile']['name']}】でも高評価（{cont_score}点 / EVロス -{ev_loss}）"
        )
    elif cont_score >= 65.0:
        fb = (
            f"まずまずの選択（{cont_score}点）。最善【打 {best['tile']['name']}】の方が"
            f"EV +{ev_loss} ほど有利です"
        )
    else:
        fb = (
            f"改善ポイント（{cont_score}点 / EVロス -{ev_loss}）。"
            f"最善は【打 {best['tile']['name']}】（推奨度 {best_prob}%）です"
        )

    return {
        "continuous_score": cont_score,
        "grade": grade,
        "grade_label": grade_label,
        "is_optimal": is_optimal,
        "is_good": cont_score >= 82.0,
        "ev_loss": ev_loss,
        "miai_pt_loss": miai_pt_loss,
        "chosen_rank": chosen_rank,
        "chosen_prob": round(chosen_prob, 1),
        "best_prob": round(best_prob, 1),
        "chosen_code": chosen["tile"]["code"],
        "chosen_name": chosen["tile"]["name"],
        "best_code": best["tile"]["code"],
        "best_name": best["tile"]["name"],
        "tendency_tags": tendency_tags,
        "feedback_short": fb,
    }


def build_nanikiru_weakness_report(
    category_stats: Dict[str, Dict[str, Any]],
    tendency_counts: Dict[str, int],
    session_items: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """
    カテゴリ別連続スコアとミス傾向から、長所・弱点・優先特訓テーマを構造化レポート化する。
    """
    cat_rows: List[Dict[str, Any]] = []
    for cid, meta in NANIKIRU_CATEGORIES.items():
        st = category_stats.get(cid) or {}
        cnt = int(st.get("count", 0))
        score_sum = float(st.get("score_sum", 0.0))
        ev_loss_sum = float(st.get("ev_loss_sum", 0.0))
        opt_cnt = int(st.get("optimal_count", 0))
        good_cnt = int(st.get("good_count", 0))
        avg_score = round(score_sum / cnt, 1) if cnt > 0 else None
        avg_ev_loss = round(ev_loss_sum / cnt, 1) if cnt > 0 else None
        good_rate = round((good_cnt / cnt) * 100.0, 1) if cnt > 0 else None
        opt_rate = round((opt_cnt / cnt) * 100.0, 1) if cnt > 0 else None

        status = "untested"
        if avg_score is not None:
            if avg_score >= 84.0:
                status = "strength"
            elif avg_score >= 70.0:
                status = "average"
            else:
                status = "weakness"

        cat_rows.append({
            "id": cid,
            "label": meta["label"],
            "short": meta["short"],
            "icon": meta["icon"],
            "description": meta["description"],
            "count": cnt,
            "avg_score": avg_score,
            "avg_ev_loss": avg_ev_loss,
            "good_rate": good_rate,
            "optimal_rate": opt_rate,
            "status": status,
        })

    tested = [r for r in cat_rows if r["count"] > 0 and r["avg_score"] is not None]
    strengths = sorted(
        [r for r in tested if r["avg_score"] >= 80.0],
        key=lambda r: (-r["avg_score"], -r["count"]),
    )[:3]
    weaknesses = sorted(
        tested,
        key=lambda r: (r["avg_score"], -r["avg_ev_loss"]),
    )
    weak_focus = [r for r in weaknesses if r["avg_score"] < 82.0][:3]
    if not weak_focus and weaknesses:
        weak_focus = weaknesses[:2]

    # ミス傾向トップ3
    tendency_insights: List[Dict[str, Any]] = []
    for tid, cnt in sorted(tendency_counts.items(), key=lambda kv: -kv[1])[:4]:
        if cnt <= 0:
            continue
        tmeta = TENDENCY_META.get(tid)
        if not tmeta:
            continue
        tendency_insights.append({
            "id": tid,
            "count": cnt,
            "label": tmeta["label"],
            "advice": tmeta["advice"],
        })

    # セッション全体の連続スコアサマリー
    session_summary = None
    if session_items:
        n = len(session_items)
        avg_s = round(sum(it["scoring"]["continuous_score"] for it in session_items) / n, 1)
        avg_loss = round(sum(it["scoring"]["ev_loss"] for it in session_items) / n, 1)
        good_n = sum(1 for it in session_items if it["scoring"]["is_good"])
        opt_n = sum(1 for it in session_items if it["scoring"]["is_optimal"])
        if avg_s >= 90.0:
            rank = "S"
        elif avg_s >= 80.0:
            rank = "A"
        elif avg_s >= 68.0:
            rank = "B"
        elif avg_s >= 55.0:
            rank = "C"
        else:
            rank = "D"
        session_summary = {
            "total": n,
            "avg_score": avg_s,
            "avg_ev_loss": avg_loss,
            "good_count": good_n,
            "good_rate": round((good_n / n) * 100.0, 1),
            "optimal_count": opt_n,
            "optimal_rate": round((opt_n / n) * 100.0, 1),
            "rank": rank,
        }

    recommended_tags = [w["id"] for w in weak_focus] if weak_focus else ["shape_4", "shape_7", "speed_vs_value"]

    return {
        "categories": cat_rows,
        "strengths": strengths,
        "weaknesses": weak_focus,
        "tendency_insights": tendency_insights,
        "recommended_training_tags": recommended_tags,
        "session_summary": session_summary,
    }
