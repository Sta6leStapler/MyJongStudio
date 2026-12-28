import os
from collections import OrderedDict
from typing import List, Optional, Dict, Any
from fastapi import FastAPI, HTTPException, Request
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel
import json

from backend.tiles import parse_hand_string_to_136, code_to_tile34
from backend.ai_brain import evaluate_hand_with_ai, classify_decision_mistake
from backend.miai_engine import get_miai_status
from backend.drill_manager import (
    generate_efficiency_hand,
    generate_nanikiru_problem,
    build_problem_payload,
    CURATED_NANIKIRU_PROBLEMS,
)
from backend.game_manager import LocalMatchGame
from backend.paifu import (
    export_paifu_to_tenhou_json,
    export_paifu_to_mjai_jsonl,
    build_paifu_review_summary,
    list_saved_paifus,
    load_saved_paifu,
    save_paifu_record,
)
from backend.diagnostics import (
    create_diagnostic_session,
    grade_diagnostic_session,
)
from backend.storage import (
    get_user_dashboard,
    record_drill_result,
    record_diagnostic_run,
    remove_mistake,
    add_bookmark,
    export_user_progress,
    import_user_progress,
    get_nanikiru_profile_summary,
    record_nanikiru_single_choice,
    record_nanikiru_session_result,
)
from backend.nanikiru import (
    NANIKIRU_CATEGORIES,
    create_nanikiru_session,
    grade_nanikiru_session,
    score_nanikiru_choice,
)
from backend.riichi_reading import (
    RiichiReadingProblem,
    generate_riichi_reading_problem,
    evaluate_user_selection,
)
from backend.opening_strategy import (
    OpeningStrategyProblem,
    generate_opening_strategy_problem,
    evaluate_opening_strategy_answer,
)
from backend.genma_theory import (
    evaluate_genma_quiz_answer,
    generate_genma_quiz,
    get_all_reference_tables,
)
from backend.compound_shapes import (
    COMPOUND_SHAPE_CATEGORIES,
    analyze_compound_shape,
    evaluate_compound_quiz_answer,
    generate_compound_quiz,
    get_catalog_by_category,
)

app = FastAPI(title="雀神スタジオ - Local Mahjong AI & Training Suite")


@app.middleware("http")
async def disable_static_cache(request: Request, call_next):
    response = await call_next(request)
    p = request.url.path
    if p == "/" or p.startswith("/static/") or p.endswith((".html", ".css", ".js", ".webmanifest")):
        response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
        response.headers["Pragma"] = "no-cache"
    return response

# シングルトン対局セッション
game_session = LocalMatchGame()

# リーチ待ち読みトレーニングの問題キャッシュ（直近100問）
RIICHI_READING_CACHE: "OrderedDict[str, RiichiReadingProblem]" = OrderedDict()
RIICHI_READING_CACHE_LIMIT = 100

# 配牌・序盤の進行判断トレーニングの問題キャッシュ（直近100問）
OPENING_STRATEGY_CACHE: "OrderedDict[str, OpeningStrategyProblem]" = OrderedDict()
OPENING_STRATEGY_CACHE_LIMIT = 100


class CustomHandRequest(BaseModel):
    hand_str: str
    dora_str: Optional[str] = "1m"
    round_wind: int = 0
    seat_wind: int = 0
    turn: int = 6
    rule_profile: str = "last_avoid"
    opponents: Optional[List[Dict[str, Any]]] = None
    title: Optional[str] = None
    category: Optional[str] = None
    hint: Optional[str] = None


class DrillRecordRequest(BaseModel):
    mode: str
    is_optimal: bool
    problem_data: Dict[str, Any]
    chosen_code: str
    best_code: str
    skill_axis: Optional[str] = None
    mistake_tag: Optional[str] = None
    severity: Optional[str] = None
    ev_loss: float = 0.0
    score: Optional[float] = None
    rule_profile: str = "last_avoid"


class DiagnosticStartRequest(BaseModel):
    mode: str = "quick"  # "quick" | "full" | "weakness" | "betaori"
    focus_axis: Optional[str] = None
    rule_profile: str = "last_avoid"


class DiagnosticSubmitRequest(BaseModel):
    mode: str = "quick"
    answers: List[Dict[str, Any]]
    elapsed_seconds: int = 0
    rule_profile: str = "last_avoid"


class BlindModeRequest(BaseModel):
    enabled: bool


class RuleProfileRequest(BaseModel):
    rule_profile: str  # "last_avoid" | "top_prize"


class GameOpponentsRequest(BaseModel):
    mode: Optional[str] = None  # "shuffle" | "random_all" | "custom"
    styles: Optional[List[str]] = None  # [seat1, seat2, seat3]


class GameRulesRequest(BaseModel):
    yakuman_mode: Optional[bool] = None
    hakoshita: Optional[bool] = None
    double_yakuman_suuankou_daisuushii: Optional[bool] = None
    double_yakuman_furiten_13_chuuren: Optional[bool] = None


class GameDiscardRequest(BaseModel):
    tile_id: int
    declare_riichi: bool = False


class GameCallRequest(BaseModel):
    action: str  # "ron", "pon", "chi", "kan", "skip"
    meld_tile_ids: Optional[List[int]] = None


class GameSelfKanRequest(BaseModel):
    tile34: int


class BookmarkRequest(BaseModel):
    title: str
    hand_str: str
    dora_str: str = "1m"
    turn: int = 6
    note: str = ""


class RiichiReadingSubmitRequest(BaseModel):
    problem_id: str
    selected_tiles34: List[int]
    elapsed_seconds: float = 0.0


class OpeningStrategySubmitRequest(BaseModel):
    problem_id: str
    selected_route: str
    selected_tile_id: int
    elapsed_seconds: float = 0.0


class NanikiruSessionStartRequest(BaseModel):
    count: int = 5
    mode: str = "blind_eval"  # "blind_eval" | "weakness_drill" | "category_drill"
    target_tags: Optional[List[str]] = None
    rule_profile: str = "last_avoid"
    generate_fresh: bool = False


class NanikiruSessionSubmitRequest(BaseModel):
    session_id: str
    answers: List[Dict[str, Any]]


class NanikiruScoreChoiceRequest(BaseModel):
    analysis: Dict[str, Any]
    chosen_tile34: int
    chosen_aka: bool = False
    tags: Optional[List[str]] = None
    has_riichi_threat: bool = False
    record_to_profile: bool = True


class GenmaQuizSubmitRequest(BaseModel):
    quiz_id: str
    selected_choice_id: str


class CompoundQuizSubmitRequest(BaseModel):
    quiz_id: str
    selected_choice_id: Optional[str] = None
    selected_nums: Optional[List[int]] = None



@app.get("/api/ai/status")
def api_ai_status():
    return get_miai_status()


@app.get("/api/efficiency/new")
def api_new_efficiency(category: str = "1shanten", rule_profile: str = "last_avoid"):
    return generate_efficiency_hand(category=category, rule_profile=rule_profile)


@app.post("/api/efficiency/analyze")
def api_analyze_custom_hand(req: CustomHandRequest):
    tiles136 = parse_hand_string_to_136(req.hand_str)
    if len(tiles136) not in (13, 14):
        raise HTTPException(
            status_code=400,
            detail=f"手牌は13枚または14枚で入力してください（現在の枚数: {len(tiles136)}枚）",
        )
    # 13枚の場合はランダムまたは仮ツモではなく14枚にするため案内、あるいはそのまま14枚解析
    if len(tiles136) == 13:
        used = set(tiles136)
        extra = next(i for i in range(136) if i not in used)
        tiles136.append(extra)

    dora136 = parse_hand_string_to_136(req.dora_str or "1m")[:1]
    if not dora136:
        dora136 = [0]

    return build_problem_payload(
        tiles136=tiles136,
        dora_indicators136=dora136,
        title=req.title or "カスタム手牌・牌効率＆AI解析",
        category=req.category or "カスタム解析",
        round_wind=req.round_wind,
        seat_wind=req.seat_wind,
        turn=req.turn,
        opponents=req.opponents,
        hint=req.hint or "",
        rule_profile=req.rule_profile,
    )


@app.get("/api/nanikiru/new")
def api_new_nanikiru(
    source: str = "mixed",
    index: Optional[int] = None,
    topic: Optional[str] = None,
    tag: Optional[str] = None,
    difficulty: Optional[str] = None,
    rule_profile: str = "last_avoid",
):
    weak_tags = None
    if source == "weakness":
        prof = get_nanikiru_profile_summary()
        weak_tags = prof.get("recommended_training_tags")
    return generate_nanikiru_problem(
        source=source,
        index=index,
        topic=topic,
        tag=tag,
        difficulty=difficulty,
        rule_profile=rule_profile,
        weak_tags=weak_tags,
    )


@app.get("/api/nanikiru/profile")
def api_nanikiru_profile():
    return {
        "categories_meta": NANIKIRU_CATEGORIES,
        "profile": get_nanikiru_profile_summary(),
    }


@app.post("/api/nanikiru/score_choice")
def api_nanikiru_score_choice(req: NanikiruScoreChoiceRequest):
    scoring = score_nanikiru_choice(
        ai_analysis=req.analysis,
        chosen_tile34=req.chosen_tile34,
        chosen_aka=req.chosen_aka,
        problem_tags=req.tags or [],
        has_riichi_threat=req.has_riichi_threat,
    )
    profile = None
    if req.record_to_profile:
        profile = record_nanikiru_single_choice(tags=req.tags or [], scoring=scoring)
    return {"status": "ok", "scoring": scoring, "profile": profile}


@app.post("/api/nanikiru/session/start")
def api_nanikiru_session_start(req: NanikiruSessionStartRequest):
    prof = get_nanikiru_profile_summary()
    return create_nanikiru_session(
        count=req.count,
        mode=req.mode,
        target_tags=req.target_tags,
        rule_profile=req.rule_profile,
        generate_fresh=req.generate_fresh,
        weak_tags_from_profile=prof.get("recommended_training_tags"),
    )


@app.post("/api/nanikiru/session/submit")
def api_nanikiru_session_submit(req: NanikiruSessionSubmitRequest):
    graded = grade_nanikiru_session(session_id=req.session_id, answers=req.answers)
    if graded is None:
        raise HTTPException(
            status_code=404,
            detail="演習セッションが見つかりません。新しくテストを開始してください。",
        )
    overall_profile = record_nanikiru_session_result(graded)
    return {
        "status": "ok",
        "session_id": graded["session_id"],
        "mode": graded["mode"],
        "rule_profile": graded["rule_profile"],
        "report": graded["report"],
        "overall_profile": overall_profile,
        "items": graded["items"],
    }



@app.get("/api/nanikiru/list")
def api_list_curated_nanikiru():
    return [
        {
            "index": idx,
            "title": p["title"],
            "category": p["category"],
            "hand_str": p.get("full_hand_str") or p["hand_str"],
        }
        for idx, p in enumerate(CURATED_NANIKIRU_PROBLEMS)
    ]


@app.post("/api/drill/record")
def api_record_drill(req: DrillRecordRequest):
    skill_axis = req.skill_axis
    mistake_tag = req.mistake_tag
    severity = req.severity
    ev_loss = req.ev_loss
    score = req.score

    # 原因タグ・EVロスが未指定でも手牌コードから自動高精度分類
    if (skill_axis is None or mistake_tag is None) and req.problem_data.get("hand_str") and req.chosen_code:
        try:
            tiles136 = parse_hand_string_to_136(req.problem_data["hand_str"])
            if len(tiles136) == 14:
                dora136 = parse_hand_string_to_136(req.problem_data.get("dora_str", "1m"))[:1] or [0]
                opponents = req.problem_data.get("opponents") or []
                has_threat = any(opp.get("is_riichi", False) or len(opp.get("melds", [])) >= 2 for opp in opponents)
                ai_eval = evaluate_hand_with_ai(
                    tiles136=tiles136,
                    dora_indicators136=dora136,
                    opponents=opponents,
                    turn=int(req.problem_data.get("turn", 6)),
                    rule_profile=req.rule_profile,
                )
                c_t34, c_aka = code_to_tile34(req.chosen_code)
                diag = classify_decision_mistake(
                    ai_eval=ai_eval,
                    chosen_tile34=c_t34,
                    chosen_aka=c_aka,
                    has_threat=has_threat,
                    context_axis="efficiency" if req.mode == "efficiency" else None,
                )
                skill_axis = skill_axis or diag["skill_axis"]
                mistake_tag = mistake_tag or diag["mistake_tag"]
                severity = severity or diag["severity"]
                ev_loss = ev_loss if ev_loss > 0 else diag["ev_loss"]
                score = score if score is not None else diag["score"]
        except Exception:
            pass

    stats = record_drill_result(
        mode=req.mode,
        is_optimal=req.is_optimal,
        problem_data=req.problem_data,
        chosen_code=req.chosen_code,
        best_code=req.best_code,
        skill_axis=skill_axis,
        mistake_tag=mistake_tag,
        severity=severity,
        ev_loss=ev_loss,
        score=score,
    )
    return {"status": "ok", "stats": stats}


# --- 統合・弱点診断＆実力テストAPI ---

@app.post("/api/diagnostic/start")
def api_diagnostic_start(req: DiagnosticStartRequest):
    return create_diagnostic_session(
        mode=req.mode,
        focus_axis=req.focus_axis,
        rule_profile=req.rule_profile,
    )


@app.post("/api/diagnostic/submit")
def api_diagnostic_submit(req: DiagnosticSubmitRequest):
    report = grade_diagnostic_session(
        mode=req.mode,
        answers=req.answers,
        elapsed_seconds=req.elapsed_seconds,
        rule_profile=req.rule_profile,
    )
    run_summary = record_diagnostic_run(report)
    dashboard = get_user_dashboard()
    return {
        "status": "ok",
        "report": report,
        "run_summary": run_summary,
        "integrated_profile": dashboard.get("integrated_profile"),
    }


@app.get("/api/diagnostic/summary")
def api_diagnostic_summary():
    dashboard = get_user_dashboard()
    return dashboard.get("integrated_profile", {})


@app.get("/api/dashboard")
def api_get_dashboard():
    return get_user_dashboard()


@app.delete("/api/mistakes/{mistake_id}")
def api_delete_mistake(mistake_id: str):
    mistakes = remove_mistake(mistake_id)
    return {"status": "ok", "mistakes": mistakes}


@app.post("/api/bookmarks")
def api_add_bookmark(req: BookmarkRequest):
    bookmarks = add_bookmark(req.model_dump())
    return {"status": "ok", "bookmarks": bookmarks}


@app.get("/api/progress/export")
def api_export_progress():
    data = export_user_progress()
    content = json.dumps(data, ensure_ascii=False, indent=2)
    return Response(
        content=content,
        media_type="application/json; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="janshin_user_progress.json"'},
    )


@app.post("/api/progress/import")
async def api_import_progress(request: Request):
    try:
        payload = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="JSONファイルの読み込みに失敗しました。")
    try:
        dashboard = import_user_progress(payload)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"status": "ok", "dashboard": dashboard}


# --- ローカルAI対局API ---

@app.get("/api/game/state")
def api_game_state():
    return game_session.get_public_state()


@app.post("/api/game/new_round")
def api_game_new_round(
    reset_match: bool = False,
    match_mode: Optional[str] = None,
    starting_wind: Optional[str] = None,
    rule_profile: Optional[str] = None,
    yakuman_mode: Optional[bool] = None,
):
    return game_session.start_new_round(
        reset_match=reset_match,
        match_mode=match_mode,
        starting_wind=starting_wind,
        rule_profile=rule_profile,
        yakuman_mode=yakuman_mode,
    )


@app.post("/api/game/rules")
def api_game_rules(req: GameRulesRequest):
    return game_session.set_match_rules(
        yakuman_mode=req.yakuman_mode,
        hakoshita=req.hakoshita,
        double_yakuman_suuankou_daisuushii=req.double_yakuman_suuankou_daisuushii,
        double_yakuman_furiten_13_chuuren=req.double_yakuman_furiten_13_chuuren,
    )


@app.post("/api/game/rule_profile")
def api_game_rule_profile(req: RuleProfileRequest):
    return game_session.set_rule_profile(rule_profile=req.rule_profile)


@app.post("/api/game/opponents")
def api_game_opponents(req: GameOpponentsRequest):
    return game_session.set_ai_opponents(mode=req.mode, styles=req.styles)


def _resolve_paifu_record(match_id: Optional[str] = None) -> Dict[str, Any]:
    if not match_id or match_id == "current" or match_id == game_session.match_id:
        rec = game_session.get_current_paifu_record()
        if rec.get("rounds"):
            return rec
        if not match_id or match_id == "current":
            # 現在の対局に完了局がない場合は最新保存済みがあれば返す、なければ空レコード
            return rec
    loaded = load_saved_paifu(match_id)
    if loaded is None:
        raise HTTPException(status_code=404, detail="指定された牌譜データが見つかりません。")
    return loaded


@app.get("/api/game/paifu/list")
def api_game_paifu_list():
    saved = list_saved_paifus()
    return {
        "current_match_id": game_session.match_id,
        "current_recorded_rounds": len(game_session.match_rounds_paifu),
        "saved_paifus": saved,
    }


@app.get("/api/game/paifu/review")
def api_game_paifu_review(
    match_id: Optional[str] = None,
    rule_profile: Optional[str] = None,
):
    rec = _resolve_paifu_record(match_id)
    return build_paifu_review_summary(
        rec,
        rule_profile=rule_profile,
        reanalyze=True,
        compare_other=True,
    )


@app.get("/api/game/paifu/export")
def api_game_paifu_export(
    format: str = "tenhou",
    match_id: Optional[str] = None,
    download: bool = True,
):
    rec = _resolve_paifu_record(match_id)
    if not rec.get("rounds"):
        raise HTTPException(status_code=400, detail="出力可能な完了局がまだありません。1局以上終了してから出力してください。")

    mid = rec.get("match_id", "janshin_match")
    if format == "tenhou":
        payload = export_paifu_to_tenhou_json(rec)
        content = json.dumps(payload, ensure_ascii=False, indent=2)
        filename = f"{mid}_tenhou6.json"
        media_type = "application/json; charset=utf-8"
    elif format == "mjai":
        content = export_paifu_to_mjai_jsonl(rec)
        filename = f"{mid}.mjai.json"
        media_type = "application/x-ndjson; charset=utf-8"
    elif format == "janshin":
        content = json.dumps(rec, ensure_ascii=False, indent=2)
        filename = f"{mid}_janshin_review.json"
        media_type = "application/json; charset=utf-8"
    else:
        raise HTTPException(status_code=400, detail="format は tenhou / mjai / janshin のいずれかを指定してください。")

    headers = {}
    if download:
        headers["Content-Disposition"] = f'attachment; filename="{filename}"'
    return Response(content=content, media_type=media_type, headers=headers)


@app.post("/api/game/paifu/import")
async def api_game_paifu_import(request: Request):
    try:
        data = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="JSONファイルの読み込みに失敗しました。")
    if not isinstance(data, dict) or "rounds" not in data:
        raise HTTPException(status_code=400, detail="雀神スタジオ検討用JSON（roundsフィールドを含む形式）を指定してください。")
    mid = save_paifu_record(data)
    return {
        "status": "ok",
        "match_id": mid,
        "review": build_paifu_review_summary(data),
    }


@app.post("/api/game/discard")
def api_game_discard(req: GameDiscardRequest):
    return game_session.user_discard(tile_id=req.tile_id, declare_riichi=req.declare_riichi)


@app.post("/api/game/tsumo")
def api_game_tsumo():
    return game_session.user_tsumo()


@app.post("/api/game/call")
def api_game_call(req: GameCallRequest):
    return game_session.user_call_action(action=req.action, meld_tile_ids=req.meld_tile_ids)


@app.post("/api/game/self_kan")
def api_game_self_kan(req: GameSelfKanRequest):
    return game_session.user_self_kan(tile34=req.tile34)


@app.post("/api/game/blind_mode")
def api_game_blind_mode(req: BlindModeRequest):
    return game_session.set_blind_mode(enabled=req.enabled)


# --- リーチ待ち読み・当たり牌絞り込みトレーニングAPI ---

@app.get("/api/riichi-reading/new")
def api_riichi_reading_new(
    difficulty: str = "standard",
    wait_type: str = "mixed",
):
    if difficulty not in ("standard", "advanced"):
        raise HTTPException(status_code=400, detail="difficulty は 'standard' または 'advanced' を指定してください")
    if wait_type not in ("mixed", "ryanmen", "gukei", "kanchan", "penchan", "shanpon"):
        raise HTTPException(status_code=400, detail="不正な wait_type です")

    problem = generate_riichi_reading_problem(difficulty=difficulty, wait_type=wait_type)
    RIICHI_READING_CACHE[problem.problem_id] = problem
    while len(RIICHI_READING_CACHE) > RIICHI_READING_CACHE_LIMIT:
        RIICHI_READING_CACHE.popitem(last=False)

    return problem.to_public_dict()


@app.post("/api/riichi-reading/submit")
def api_riichi_reading_submit(req: RiichiReadingSubmitRequest):
    problem = RIICHI_READING_CACHE.get(req.problem_id)
    if problem is None:
        raise HTTPException(
            status_code=404,
            detail="問題データが見つかりません。新しい問題を出題してください。",
        )

    evaluation = evaluate_user_selection(
        problem=problem,
        selected_tiles34=req.selected_tiles34,
        elapsed_seconds=req.elapsed_seconds,
    )
    return {
        "status": "ok",
        "evaluation": evaluation.to_dict(),
        "solution": problem.to_solution_dict(),
    }


# --- 配牌・序盤の進行判断トレーニングAPI ---

@app.get("/api/opening-strategy/new")
def api_opening_strategy_new(archetype: str = "mixed"):
    key = (archetype or "mixed").strip()
    if key.lower() != "mixed" and key.upper() not in ("A", "B", "C", "D"):
        raise HTTPException(
            status_code=400,
            detail="archetype は 'mixed', 'A', 'B', 'C', 'D' のいずれかを指定してください",
        )
    problem = generate_opening_strategy_problem(archetype=key)
    OPENING_STRATEGY_CACHE[problem.problem_id] = problem
    while len(OPENING_STRATEGY_CACHE) > OPENING_STRATEGY_CACHE_LIMIT:
        OPENING_STRATEGY_CACHE.popitem(last=False)
    return problem.to_public_dict()


@app.post("/api/opening-strategy/submit")
def api_opening_strategy_submit(req: OpeningStrategySubmitRequest):
    problem = OPENING_STRATEGY_CACHE.get(req.problem_id)
    if problem is None:
        raise HTTPException(
            status_code=404,
            detail="問題データが見つかりません。新しい問題を出題してください。",
        )
    evaluation = evaluate_opening_strategy_answer(
        problem=problem,
        selected_route=req.selected_route,
        selected_tile_id=req.selected_tile_id,
        elapsed_seconds=req.elapsed_seconds,
    )
    return {
        "status": "ok",
        "evaluation": evaluation.to_dict(),
        "solution": problem.to_solution_dict(),
    }


# --- 現代麻雀技術論 比較クイズ＆優先度早見表API ---

@app.get("/api/genma/tables")
def api_genma_tables():
    return get_all_reference_tables()


@app.get("/api/genma/quiz/new")
def api_genma_quiz_new(
    category: str = "mixed",
    choices: int = 2,
    subgroup: str = "all",
    difficulty: str = "normal",
):
    cat = (category or "mixed").strip().lower()
    if cat not in ("mixed", "isolated", "isolated_detailed", "betaori", "push_fold"):
        raise HTTPException(
            status_code=400,
            detail="category は 'mixed', 'isolated', 'isolated_detailed', 'betaori', 'push_fold' のいずれかを指定してください",
        )
    sg = (subgroup or "all").strip().lower()
    if sg not in ("all", "19", "28", "37", "cross"):
        raise HTTPException(
            status_code=400,
            detail="subgroup は 'all', '19', '28', '37', 'cross' のいずれかを指定してください",
        )
    diff = (difficulty or "normal").strip().lower()
    if diff not in ("normal", "close", "adjacent"):
        raise HTTPException(
            status_code=400,
            detail="difficulty は 'normal', 'close', 'adjacent' のいずれかを指定してください",
        )
    return generate_genma_quiz(
        category=cat,
        choices=max(2, min(3, int(choices))),
        subgroup=sg,
        difficulty=diff,
    )


@app.post("/api/genma/quiz/submit")
def api_genma_quiz_submit(req: GenmaQuizSubmitRequest):
    result = evaluate_genma_quiz_answer(
        quiz_id=req.quiz_id,
        selected_choice_id=req.selected_choice_id,
    )
    if result is None:
        raise HTTPException(
            status_code=404,
            detail="クイズデータが見つかりません。新しい問題を出題してください。",
        )
    return result


# --- 複数枚複合形（4〜10枚形）分解・ツモ変化・相性ラボ API ---

@app.get("/api/compound/catalog")
def api_compound_catalog(category: str = "all"):
    return {
        "categories": COMPOUND_SHAPE_CATEGORIES,
        "items": get_catalog_by_category(category),
    }


@app.get("/api/compound/analyze")
def api_compound_analyze(shape: str = "344566m"):
    try:
        return analyze_compound_shape(shape)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/api/compound/quiz/new")
def api_compound_quiz_new(
    mode: str = "draw_drill",
    quiz_type: str = "all",
    length: str = "all",
):
    m = (mode or "draw_drill").strip().lower()
    if m not in ("draw_drill", "compat_drill"):
        raise HTTPException(status_code=400, detail="mode は 'draw_drill' または 'compat_drill' を指定してください")
    return generate_compound_quiz(mode=m, quiz_type=quiz_type, length_filter=length)


@app.post("/api/compound/quiz/submit")
def api_compound_quiz_submit(req: CompoundQuizSubmitRequest):
    result = evaluate_compound_quiz_answer(
        quiz_id=req.quiz_id,
        selected_choice_id=req.selected_choice_id,
        selected_nums=req.selected_nums,
    )
    if result is None:
        raise HTTPException(status_code=404, detail="クイズデータが見つかりません。新しい問題を出題してください。")
    return result



FRONTEND_DIR = os.path.join(os.path.dirname(__file__), "frontend")
if os.path.exists(FRONTEND_DIR):
    app.mount("/static", StaticFiles(directory=FRONTEND_DIR), name="static")
    app.mount("/", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")

