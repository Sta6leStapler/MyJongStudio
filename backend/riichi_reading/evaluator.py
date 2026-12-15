from typing import List, Set

from backend.riichi_reading.models import EvaluationResult, RiichiReadingProblem


def evaluate_user_selection(
    problem: RiichiReadingProblem,
    selected_tiles34: List[int],
    elapsed_seconds: float = 0.0,
) -> EvaluationResult:
    """
    ユーザーが選択した危険牌（本命筋＋愚形候補）を、論理的に絞り込まれた模範解答集合および
    リーチ者の実際の待ち牌と照合して採点する。
    """
    selected_clean: List[int] = sorted({int(t) for t in selected_tiles34 if 0 <= int(t) < 34})
    selected_set: Set[int] = set(selected_clean)

    expected_clean: List[int] = sorted(problem.analysis.expected_target_tiles34)
    expected_set: Set[int] = set(expected_clean)
    actual_wait_set: Set[int] = set(problem.actual_waits34)

    hits = sorted(selected_set & expected_set)
    missed = sorted(expected_set - selected_set)
    false_positives = sorted(selected_set - expected_set)

    precision = (len(hits) / len(selected_set)) if selected_set else 0.0
    recall = (len(hits) / len(expected_set)) if expected_set else 1.0
    f1 = (2.0 * precision * recall / (precision + recall)) if (precision + recall) > 0 else 0.0

    exact_match = (selected_set == expected_set)
    hit_actual_wait = actual_wait_set.issubset(selected_set)

    # スコア算出 (0〜100点):
    # - 模範解答とのF1スコアをベースに85点配点
    # - 実際の当たり牌をすべて警戒できたボーナス15点
    # - 完全一致は100点
    if exact_match:
        score = 100
    else:
        raw_score = f1 * 85.0 + (15.0 if hit_actual_wait else 0.0)
        # 何も選ばなかった場合は0点
        score = 0 if not selected_set else max(0, min(99, int(round(raw_score))))

    if score >= 90:
        rank = "S"
    elif score >= 75:
        rank = "A"
    elif score >= 55:
        rank = "B"
    else:
        rank = "C"

    if exact_match:
        headline = "🎯 パーフェクト！現物・壁・早切り・愚形フィルタを完全に読み切りました！"
    elif hit_actual_wait and not missed:
        headline = "✅ 本命と当たり牌を完全カバー！あとは不要な筋・消せる牌をもう一段絞り込めます。"
    elif hit_actual_wait and len(missed) <= 2:
        headline = "👍 正解の待ち牌をしっかり警戒できています！見落とした本命候補を確認しましょう。"
    elif hit_actual_wait:
        headline = "🔍 当たり牌は捉えていますが、他の本命筋や危険牌の見落としがあります。"
    else:
        headline = "⚠️ 実際の当たり牌を見落としています。ステップごとの消去法を確認しましょう。"

    return EvaluationResult(
        score=score,
        rank=rank,
        exact_match=exact_match,
        hit_actual_wait=hit_actual_wait,
        precision=precision,
        recall=recall,
        selected_tiles34=selected_clean,
        expected_tiles34=expected_clean,
        correct_hits34=hits,
        missed_tiles34=missed,
        false_positives34=false_positives,
        elapsed_seconds=max(0.0, float(elapsed_seconds)),
        feedback_headline=headline,
    )
