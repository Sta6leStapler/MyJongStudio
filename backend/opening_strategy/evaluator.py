from backend.opening_strategy.models import (
    OpeningStrategyEvaluation,
    OpeningStrategyProblem,
    ROUTE_LABEL_MAP,
)
from backend.tiles import tile34_to_ja


def evaluate_opening_strategy_answer(
    problem: OpeningStrategyProblem,
    selected_route: str,
    selected_tile_id: int,
    elapsed_seconds: float = 0.0,
) -> OpeningStrategyEvaluation:
    """
    ユーザーの「進行ルート選択」と「第一打選択」を採点し、0〜100点スコアと
    ランク(S/A/B/C)・フィードバック見出しを返す。
    """
    route_clean = (selected_route or "").strip()
    tile_id = int(selected_tile_id)
    tile34 = tile_id // 4 if tile_id >= 0 else -1

    route_correct = route_clean == problem.correct_route
    route_acceptable = route_clean in problem.acceptable_routes

    discard_correct = tile34 in problem.correct_discards34
    discard_acceptable = discard_correct or (tile34 in problem.acceptable_discards34)

    # 配点: 進行ルート 60点 / 第一打 40点
    route_pts = 60 if route_correct else (45 if route_acceptable else 0)
    discard_pts = 40 if discard_correct else (25 if discard_acceptable else 0)
    score = route_pts + discard_pts

    if score >= 95:
        rank = "S"
    elif score >= 75:
        rank = "A"
    elif score >= 50:
        rank = "B"
    else:
        rank = "C"

    correct_route_ja = ROUTE_LABEL_MAP.get(problem.correct_route, problem.correct_route)
    correct_disc_ja = "・".join(tile34_to_ja(t) for t in problem.correct_discards34[:2])

    if route_correct and discard_correct:
        headline = f"🎯 完全正解！進行ルート「{correct_route_ja}」と第一打の意図を完璧に捉えています！"
    elif route_correct and discard_acceptable:
        headline = f"👍 進行ルート正解！第一打も有力ですが、より精度の高い「{correct_disc_ja}」を確認しましょう。"
    elif route_correct and not discard_acceptable:
        headline = f"🧭 進行ルートは正解！ただし第一打は「{correct_disc_ja}」を選ぶと構想と手順が一致します。"
    elif not route_acceptable and discard_correct:
        headline = f"🀄 第一打の感覚は鋭い！狙うべき進行ルートは「{correct_route_ja}」です。"
    else:
        headline = f"💡 正解は「{correct_route_ja}」＋第一打「{correct_disc_ja}」。ターツ構成と想定打点を確認しましょう。"

    return OpeningStrategyEvaluation(
        score=score,
        rank=rank,
        route_correct=route_correct,
        route_acceptable=route_acceptable,
        discard_correct=discard_correct,
        discard_acceptable=discard_acceptable,
        selected_route=route_clean,
        selected_route_label=ROUTE_LABEL_MAP.get(route_clean, route_clean),
        selected_tile_id=tile_id,
        selected_tile34=tile34,
        elapsed_seconds=max(0.0, float(elapsed_seconds)),
        feedback_headline=headline,
    )
