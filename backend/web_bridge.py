"""
ブラウザ内Python（Pyodide / Web Worker）用のAPIディスパッチャ。
FastAPI・Pydantic を使わずに app.py と同等の /api/* エンドポイントを処理し、
仮想ファイルシステム上の学習データ・牌譜データの差分をフロントエンドへ返す。
"""

import json
import os
from collections import OrderedDict
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import parse_qs, unquote, urlsplit

from backend.ai_brain import classify_decision_mistake, evaluate_hand_with_ai
from backend.miai_engine import (
    get_miai_status,
    is_webgpu_active,
    precompute_snapshot_webgpu,
    register_web_miai_bridge,
)
from backend.diagnostics import create_diagnostic_session, grade_diagnostic_session
from backend.drill_manager import (
    CURATED_NANIKIRU_PROBLEMS,
    build_problem_payload,
    generate_efficiency_hand,
    generate_nanikiru_problem,
)
from backend.game_manager import LocalMatchGame
from backend.paifu import (
    PAIFU_DIR,
    build_paifu_review_summary,
    export_paifu_to_mjai_jsonl,
    export_paifu_to_tenhou_json,
    list_saved_paifus,
    load_saved_paifu,
    save_paifu_record,
)
from backend.riichi_reading import (
    RiichiReadingProblem,
    evaluate_user_selection,
    generate_riichi_reading_problem,
)
from backend.opening_strategy import (
    OpeningStrategyProblem,
    evaluate_opening_strategy_answer,
    generate_opening_strategy_problem,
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
from backend.storage import (
    DATA_DIR,
    STORAGE_PATH,
    add_bookmark,
    export_user_progress,
    get_nanikiru_profile_summary,
    get_user_dashboard,
    import_user_progress,
    record_diagnostic_run,
    record_drill_result,
    record_nanikiru_session_result,
    record_nanikiru_single_choice,
    remove_mistake,
)
from backend.nanikiru import (
    NANIKIRU_CATEGORIES,
    create_nanikiru_session,
    grade_nanikiru_session,
    score_nanikiru_choice,
)
from backend.tiles import code_to_tile34, parse_hand_string_to_136


class BridgeHTTPError(Exception):
    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status = status
        self.detail = detail


# ブラウザセッション用シングルトン状態
game_session = LocalMatchGame()
RIICHI_READING_CACHE: "OrderedDict[str, RiichiReadingProblem]" = OrderedDict()
RIICHI_READING_CACHE_LIMIT = 100
OPENING_STRATEGY_CACHE: "OrderedDict[str, OpeningStrategyProblem]" = OrderedDict()
OPENING_STRATEGY_CACHE_LIMIT = 100

# ストレージ差分検知用スナップショット
_last_progress_raw: Optional[str] = None
_last_paifu_snapshot: Dict[str, Tuple[int, float]] = {}
_last_match_state_raw: Optional[str] = None


def _read_text_if_exists(path: str) -> Optional[str]:
    if not os.path.exists(path):
        return None
    with open(path, "r", encoding="utf-8") as f:
        return f.read()


def _snapshot_paifu_dir() -> Dict[str, Tuple[int, float]]:
    snap: Dict[str, Tuple[int, float]] = {}
    if not os.path.exists(PAIFU_DIR):
        return snap
    for fn in os.listdir(PAIFU_DIR):
        if fn.endswith(".json"):
            p = os.path.join(PAIFU_DIR, fn)
            try:
                st = os.stat(p)
                snap[fn] = (st.st_size, st.st_mtime)
            except OSError:
                pass
    return snap


def hydrate_storage(
    progress_json: Optional[str] = None,
    paifu_files_json: Optional[str] = None,
    match_state_json: Optional[str] = None,
) -> str:
    """
    ブラウザ側（localStorage / IndexedDB）に保存済みのデータを
    Pyodide 仮想ファイルシステムおよび対局セッションへ復元する。
    """
    global _last_progress_raw, _last_paifu_snapshot, _last_match_state_raw

    os.makedirs(DATA_DIR, exist_ok=True)
    if progress_json:
        try:
            # JSON 妥当性確認
            json.loads(progress_json)
            with open(STORAGE_PATH, "w", encoding="utf-8") as f:
                f.write(progress_json)
            _last_progress_raw = progress_json
        except Exception:
            pass
    else:
        _last_progress_raw = _read_text_if_exists(STORAGE_PATH)

    os.makedirs(PAIFU_DIR, exist_ok=True)
    if paifu_files_json:
        try:
            paifu_map = json.loads(paifu_files_json)
            if isinstance(paifu_map, dict):
                for fn, raw in paifu_map.items():
                    safe_name = os.path.basename(str(fn))
                    if not safe_name.endswith(".json") or not isinstance(raw, str):
                        continue
                    with open(os.path.join(PAIFU_DIR, safe_name), "w", encoding="utf-8") as f:
                        f.write(raw)
        except Exception:
            pass

    _last_paifu_snapshot = _snapshot_paifu_dir()

    if match_state_json:
        try:
            snap = json.loads(match_state_json)
            if game_session.import_snapshot(snap):
                _last_match_state_raw = match_state_json
        except Exception:
            pass

    return json.dumps({"status": "ok"}, ensure_ascii=False)


def _collect_storage_sync(include_match_state: bool = False) -> Optional[Dict[str, Any]]:
    """前回のリクエストから変更があった保存データのみを返す"""
    global _last_progress_raw, _last_paifu_snapshot, _last_match_state_raw

    sync: Dict[str, Any] = {}

    current_progress = _read_text_if_exists(STORAGE_PATH)
    if current_progress is not None and current_progress != _last_progress_raw:
        _last_progress_raw = current_progress
        sync["progress_json"] = current_progress

    current_paifu_snap = _snapshot_paifu_dir()
    upserts: Dict[str, str] = {}
    deletes: List[str] = []

    for fn, meta in current_paifu_snap.items():
        if _last_paifu_snapshot.get(fn) != meta:
            raw = _read_text_if_exists(os.path.join(PAIFU_DIR, fn))
            if raw is not None:
                upserts[fn] = raw

    for old_fn in list(_last_paifu_snapshot.keys()):
        if old_fn not in current_paifu_snap:
            deletes.append(old_fn)

    if upserts or deletes:
        _last_paifu_snapshot = current_paifu_snap
        if upserts:
            sync["paifu_upserts"] = upserts
        if deletes:
            sync["paifu_deletes"] = deletes

    if include_match_state:
        try:
            cur_match_raw = json.dumps(game_session.export_snapshot(), ensure_ascii=False)
            if cur_match_raw != _last_match_state_raw:
                _last_match_state_raw = cur_match_raw
                sync["match_state_json"] = cur_match_raw
        except Exception:
            pass

    return sync if sync else None


def _parse_bool(val: Optional[str], default: bool = False) -> bool:
    if val is None:
        return default
    return str(val).strip().lower() in ("1", "true", "yes", "on")


def _parse_int(val: Optional[str], default: Optional[int] = None) -> Optional[int]:
    if val is None or val == "":
        return default
    return int(val)


def _q_one(qs: Dict[str, List[str]], key: str, default: Optional[str] = None) -> Optional[str]:
    vals = qs.get(key)
    if not vals:
        return default
    return vals[0]


def _parse_json_body(body_text: Optional[str]) -> Any:
    if not body_text:
        return {}
    try:
        return json.loads(body_text)
    except Exception as e:
        raise BridgeHTTPError(400, f"JSONの解析に失敗しました: {e}")


def _resolve_paifu_record(match_id: Optional[str] = None) -> Dict[str, Any]:
    if not match_id or match_id == "current" or match_id == game_session.match_id:
        rec = game_session.get_current_paifu_record()
        if rec.get("rounds"):
            return rec
        if not match_id or match_id == "current":
            return rec
    loaded = load_saved_paifu(match_id)
    if loaded is None:
        raise BridgeHTTPError(404, "指定された牌譜データが見つかりません。")
    return loaded


def _dispatch(
    method: str,
    path: str,
    qs: Dict[str, List[str]],
    body_text: Optional[str],
) -> Tuple[int, str, str]:
    """戻り値: (status_code, content_type, body_str)"""
    m = method.upper()

    # ---------- AI エンジン状態 ----------
    if m == "GET" and path == "/api/ai/status":
        return 200, "application/json; charset=utf-8", json.dumps(get_miai_status(), ensure_ascii=False)

    # ---------- 牌効率 ----------
    if m == "GET" and path == "/api/efficiency/new":
        category = _q_one(qs, "category", "1shanten") or "1shanten"
        rule_profile = _q_one(qs, "rule_profile", "last_avoid") or "last_avoid"
        data = generate_efficiency_hand(category=category, rule_profile=rule_profile)
        return 200, "application/json; charset=utf-8", json.dumps(data, ensure_ascii=False)

    if m == "POST" and path == "/api/efficiency/analyze":
        req = _parse_json_body(body_text)
        hand_str = req.get("hand_str", "")
        tiles136 = parse_hand_string_to_136(hand_str)
        if len(tiles136) not in (13, 14):
            raise BridgeHTTPError(
                400,
                f"手牌は13枚または14枚で入力してください（現在の枚数: {len(tiles136)}枚）",
            )
        if len(tiles136) == 13:
            used = set(tiles136)
            extra = next(i for i in range(136) if i not in used)
            tiles136.append(extra)

        dora136 = parse_hand_string_to_136(req.get("dora_str") or "1m")[:1]
        if not dora136:
            dora136 = [0]

        data = build_problem_payload(
            tiles136=tiles136,
            dora_indicators136=dora136,
            title=req.get("title") or "カスタム手牌・牌効率＆AI解析",
            category=req.get("category") or "カスタム解析",
            round_wind=int(req.get("round_wind", 0)),
            seat_wind=int(req.get("seat_wind", 0)),
            turn=int(req.get("turn", 6)),
            opponents=req.get("opponents"),
            hint=req.get("hint") or "",
            rule_profile=req.get("rule_profile", "last_avoid"),
        )
        return 200, "application/json; charset=utf-8", json.dumps(data, ensure_ascii=False)

    # ---------- 何切る ----------
    if m == "GET" and path == "/api/nanikiru/new":
        source = _q_one(qs, "source", "mixed") or "mixed"
        index = _parse_int(_q_one(qs, "index"), None)
        topic = _q_one(qs, "topic", None)
        tag = _q_one(qs, "tag", None)
        difficulty = _q_one(qs, "difficulty", None)
        rule_profile = _q_one(qs, "rule_profile", "last_avoid") or "last_avoid"
        weak_tags = None
        if source == "weakness":
            prof = get_nanikiru_profile_summary()
            weak_tags = prof.get("recommended_training_tags")
        data = generate_nanikiru_problem(
            source=source,
            index=index,
            topic=topic,
            tag=tag,
            difficulty=difficulty,
            rule_profile=rule_profile,
            weak_tags=weak_tags,
        )
        return 200, "application/json; charset=utf-8", json.dumps(data, ensure_ascii=False)

    if m == "GET" and path == "/api/nanikiru/profile":
        out = {
            "categories_meta": NANIKIRU_CATEGORIES,
            "profile": get_nanikiru_profile_summary(),
        }
        return 200, "application/json; charset=utf-8", json.dumps(out, ensure_ascii=False)

    if m == "POST" and path == "/api/nanikiru/score_choice":
        req = _parse_json_body(body_text)
        scoring = score_nanikiru_choice(
            ai_analysis=req.get("analysis") or {},
            chosen_tile34=int(req.get("chosen_tile34", 0)),
            chosen_aka=bool(req.get("chosen_aka", False)),
            problem_tags=req.get("tags") or [],
            has_riichi_threat=bool(req.get("has_riichi_threat", False)),
        )
        profile = None
        if req.get("record_to_profile", True):
            profile = record_nanikiru_single_choice(tags=req.get("tags") or [], scoring=scoring)
        return 200, "application/json; charset=utf-8", json.dumps(
            {"status": "ok", "scoring": scoring, "profile": profile},
            ensure_ascii=False,
        )

    if m == "POST" and path == "/api/nanikiru/session/start":
        req = _parse_json_body(body_text)
        prof = get_nanikiru_profile_summary()
        out = create_nanikiru_session(
            count=int(req.get("count", 5)),
            mode=str(req.get("mode", "blind_eval")),
            target_tags=req.get("target_tags"),
            rule_profile=str(req.get("rule_profile", "last_avoid")),
            generate_fresh=bool(req.get("generate_fresh", False)),
            weak_tags_from_profile=prof.get("recommended_training_tags"),
        )
        return 200, "application/json; charset=utf-8", json.dumps(out, ensure_ascii=False)

    if m == "POST" and path == "/api/nanikiru/session/submit":
        req = _parse_json_body(body_text)
        graded = grade_nanikiru_session(
            session_id=str(req.get("session_id", "")),
            answers=req.get("answers") or [],
        )
        if graded is None:
            raise BridgeHTTPError(404, "演習セッションが見つかりません。新しくテストを開始してください。")
        overall_profile = record_nanikiru_session_result(graded)
        out = {
            "status": "ok",
            "session_id": graded["session_id"],
            "mode": graded["mode"],
            "rule_profile": graded["rule_profile"],
            "report": graded["report"],
            "overall_profile": overall_profile,
            "items": graded["items"],
        }
        return 200, "application/json; charset=utf-8", json.dumps(out, ensure_ascii=False)

    if m == "GET" and path == "/api/nanikiru/list":
        data = [
            {
                "index": idx,
                "title": p["title"],
                "category": p["category"],
                "hand_str": p.get("full_hand_str") or p["hand_str"],
            }
            for idx, p in enumerate(CURATED_NANIKIRU_PROBLEMS)
        ]
        return 200, "application/json; charset=utf-8", json.dumps(data, ensure_ascii=False)

    if m == "POST" and path == "/api/drill/record":
        req = _parse_json_body(body_text)
        mode = req.get("mode", "nanikiru")
        is_optimal = bool(req.get("is_optimal", False))
        problem_data = req.get("problem_data") or {}
        chosen_code = req.get("chosen_code", "")
        best_code = req.get("best_code", "")
        skill_axis = req.get("skill_axis")
        mistake_tag = req.get("mistake_tag")
        severity = req.get("severity")
        ev_loss = float(req.get("ev_loss", 0.0) or 0.0)
        score = req.get("score")
        rule_profile = req.get("rule_profile", "last_avoid")

        if (skill_axis is None or mistake_tag is None) and problem_data.get("hand_str") and chosen_code:
            try:
                tiles136 = parse_hand_string_to_136(problem_data["hand_str"])
                if len(tiles136) == 14:
                    dora136 = parse_hand_string_to_136(problem_data.get("dora_str", "1m"))[:1] or [0]
                    opponents = problem_data.get("opponents") or []
                    has_threat = any(
                        opp.get("is_riichi", False) or len(opp.get("melds", [])) >= 2
                        for opp in opponents
                    )
                    ai_eval = evaluate_hand_with_ai(
                        tiles136=tiles136,
                        dora_indicators136=dora136,
                        opponents=opponents,
                        turn=int(problem_data.get("turn", 6)),
                        rule_profile=rule_profile,
                    )
                    c_t34, c_aka = code_to_tile34(chosen_code)
                    diag = classify_decision_mistake(
                        ai_eval=ai_eval,
                        chosen_tile34=c_t34,
                        chosen_aka=c_aka,
                        has_threat=has_threat,
                        context_axis="efficiency" if mode == "efficiency" else None,
                    )
                    skill_axis = skill_axis or diag["skill_axis"]
                    mistake_tag = mistake_tag or diag["mistake_tag"]
                    severity = severity or diag["severity"]
                    ev_loss = ev_loss if ev_loss > 0 else diag["ev_loss"]
                    score = score if score is not None else diag["score"]
            except Exception:
                pass

        stats = record_drill_result(
            mode=mode,
            is_optimal=is_optimal,
            problem_data=problem_data,
            chosen_code=chosen_code,
            best_code=best_code,
            skill_axis=skill_axis,
            mistake_tag=mistake_tag,
            severity=severity,
            ev_loss=ev_loss,
            score=score,
        )
        return 200, "application/json; charset=utf-8", json.dumps({"status": "ok", "stats": stats}, ensure_ascii=False)

    # ---------- 弱点診断 ----------
    if m == "POST" and path == "/api/diagnostic/start":
        req = _parse_json_body(body_text)
        data = create_diagnostic_session(
            mode=req.get("mode", "quick"),
            focus_axis=req.get("focus_axis"),
            rule_profile=req.get("rule_profile", "last_avoid"),
        )
        return 200, "application/json; charset=utf-8", json.dumps(data, ensure_ascii=False)

    if m == "POST" and path == "/api/diagnostic/submit":
        req = _parse_json_body(body_text)
        report = grade_diagnostic_session(
            mode=req.get("mode", "quick"),
            answers=req.get("answers", []),
            elapsed_seconds=int(req.get("elapsed_seconds", 0)),
            rule_profile=req.get("rule_profile", "last_avoid"),
        )
        run_summary = record_diagnostic_run(report)
        dashboard = get_user_dashboard()
        out = {
            "status": "ok",
            "report": report,
            "run_summary": run_summary,
            "integrated_profile": dashboard.get("integrated_profile"),
        }
        return 200, "application/json; charset=utf-8", json.dumps(out, ensure_ascii=False)

    if m == "GET" and path == "/api/diagnostic/summary":
        dashboard = get_user_dashboard()
        return 200, "application/json; charset=utf-8", json.dumps(dashboard.get("integrated_profile", {}), ensure_ascii=False)

    # ---------- ダッシュボード・苦手・ブックマーク・データ引継 ----------
    if m == "GET" and path == "/api/dashboard":
        return 200, "application/json; charset=utf-8", json.dumps(get_user_dashboard(), ensure_ascii=False)

    if m == "DELETE" and path.startswith("/api/mistakes/"):
        mistake_id = unquote(path[len("/api/mistakes/"):])
        mistakes = remove_mistake(mistake_id)
        return 200, "application/json; charset=utf-8", json.dumps({"status": "ok", "mistakes": mistakes}, ensure_ascii=False)

    if m == "POST" and path == "/api/bookmarks":
        req = _parse_json_body(body_text)
        payload = {
            "title": req.get("title", ""),
            "hand_str": req.get("hand_str", ""),
            "dora_str": req.get("dora_str", "1m"),
            "turn": int(req.get("turn", 6)),
            "note": req.get("note", ""),
        }
        bookmarks = add_bookmark(payload)
        return 200, "application/json; charset=utf-8", json.dumps({"status": "ok", "bookmarks": bookmarks}, ensure_ascii=False)

    if m == "GET" and path == "/api/progress/export":
        data = export_user_progress()
        return 200, "application/json; charset=utf-8", json.dumps(data, ensure_ascii=False, indent=2)

    if m == "POST" and path == "/api/progress/import":
        req = _parse_json_body(body_text)
        try:
            dashboard = import_user_progress(req)
        except ValueError as e:
            raise BridgeHTTPError(400, str(e))
        return 200, "application/json; charset=utf-8", json.dumps({"status": "ok", "dashboard": dashboard}, ensure_ascii=False)

    # ---------- AI対局 ----------
    if m == "GET" and path == "/api/game/state":
        return 200, "application/json; charset=utf-8", json.dumps(game_session.get_public_state(), ensure_ascii=False)

    if m == "POST" and path == "/api/game/new_round":
        reset_match = _parse_bool(_q_one(qs, "reset_match"), False)
        match_mode = _q_one(qs, "match_mode", None)
        starting_wind = _q_one(qs, "starting_wind", None)
        rule_profile = _q_one(qs, "rule_profile", None)
        ym_raw = _q_one(qs, "yakuman_mode", None)
        yakuman_mode = _parse_bool(ym_raw, False) if ym_raw is not None else None
        data = game_session.start_new_round(
            reset_match=reset_match,
            match_mode=match_mode,
            starting_wind=starting_wind,
            rule_profile=rule_profile,
            yakuman_mode=yakuman_mode,
        )
        return 200, "application/json; charset=utf-8", json.dumps(data, ensure_ascii=False)

    if m == "POST" and path == "/api/game/rules":
        req = _parse_json_body(body_text)
        data = game_session.set_match_rules(
            yakuman_mode=req.get("yakuman_mode"),
            hakoshita=req.get("hakoshita"),
            double_yakuman_suuankou_daisuushii=req.get("double_yakuman_suuankou_daisuushii"),
            double_yakuman_furiten_13_chuuren=req.get("double_yakuman_furiten_13_chuuren"),
        )
        return 200, "application/json; charset=utf-8", json.dumps(data, ensure_ascii=False)

    if m == "POST" and path == "/api/game/rule_profile":
        req = _parse_json_body(body_text)
        data = game_session.set_rule_profile(rule_profile=req.get("rule_profile", "last_avoid"))
        return 200, "application/json; charset=utf-8", json.dumps(data, ensure_ascii=False)

    if m == "POST" and path == "/api/game/opponents":
        req = _parse_json_body(body_text)
        data = game_session.set_ai_opponents(mode=req.get("mode"), styles=req.get("styles"))
        return 200, "application/json; charset=utf-8", json.dumps(data, ensure_ascii=False)

    if m == "GET" and path == "/api/game/paifu/list":
        saved = list_saved_paifus()
        out = {
            "current_match_id": game_session.match_id,
            "current_recorded_rounds": len(game_session.match_rounds_paifu),
            "saved_paifus": saved,
        }
        return 200, "application/json; charset=utf-8", json.dumps(out, ensure_ascii=False)

    if m == "GET" and path == "/api/game/paifu/review":
        match_id = _q_one(qs, "match_id", None)
        rule_profile = _q_one(qs, "rule_profile", None)
        rec = _resolve_paifu_record(match_id)
        data = build_paifu_review_summary(
            rec,
            rule_profile=rule_profile,
            reanalyze=True,
            compare_other=True,
        )
        return 200, "application/json; charset=utf-8", json.dumps(data, ensure_ascii=False)

    if m == "GET" and path == "/api/game/paifu/export":
        fmt = _q_one(qs, "format", "tenhou") or "tenhou"
        match_id = _q_one(qs, "match_id", None)
        rec = _resolve_paifu_record(match_id)
        if not rec.get("rounds"):
            raise BridgeHTTPError(
                400,
                "出力可能な完了局がまだありません。1局以上終了してから出力してください。",
            )
        if fmt == "tenhou":
            payload = export_paifu_to_tenhou_json(rec)
            return 200, "application/json; charset=utf-8", json.dumps(payload, ensure_ascii=False, indent=2)
        if fmt == "mjai":
            content = export_paifu_to_mjai_jsonl(rec)
            return 200, "application/x-ndjson; charset=utf-8", content
        if fmt == "janshin":
            return 200, "application/json; charset=utf-8", json.dumps(rec, ensure_ascii=False, indent=2)
        raise BridgeHTTPError(400, "format は tenhou / mjai / janshin のいずれかを指定してください。")

    if m == "POST" and path == "/api/game/paifu/import":
        data = _parse_json_body(body_text)
        if not isinstance(data, dict) or "rounds" not in data:
            raise BridgeHTTPError(
                400,
                "雀神スタジオ検討用JSON（roundsフィールドを含む形式）を指定してください。",
            )
        mid = save_paifu_record(data)
        out = {
            "status": "ok",
            "match_id": mid,
            "review": build_paifu_review_summary(data),
        }
        return 200, "application/json; charset=utf-8", json.dumps(out, ensure_ascii=False)

    if m == "POST" and path == "/api/game/discard":
        req = _parse_json_body(body_text)
        data = game_session.user_discard(
            tile_id=int(req["tile_id"]),
            declare_riichi=bool(req.get("declare_riichi", False)),
        )
        return 200, "application/json; charset=utf-8", json.dumps(data, ensure_ascii=False)

    if m == "POST" and path == "/api/game/tsumo":
        return 200, "application/json; charset=utf-8", json.dumps(game_session.user_tsumo(), ensure_ascii=False)

    if m == "POST" and path == "/api/game/call":
        req = _parse_json_body(body_text)
        data = game_session.user_call_action(
            action=req.get("action", "skip"),
            meld_tile_ids=req.get("meld_tile_ids"),
        )
        return 200, "application/json; charset=utf-8", json.dumps(data, ensure_ascii=False)

    if m == "POST" and path == "/api/game/self_kan":
        req = _parse_json_body(body_text)
        data = game_session.user_self_kan(tile34=int(req["tile34"]))
        return 200, "application/json; charset=utf-8", json.dumps(data, ensure_ascii=False)

    if m == "POST" and path == "/api/game/blind_mode":
        req = _parse_json_body(body_text)
        data = game_session.set_blind_mode(enabled=bool(req.get("enabled", False)))
        return 200, "application/json; charset=utf-8", json.dumps(data, ensure_ascii=False)

    # ---------- リーチ待ち読み ----------
    if m == "GET" and path == "/api/riichi-reading/new":
        difficulty = _q_one(qs, "difficulty", "standard") or "standard"
        wait_type = _q_one(qs, "wait_type", "mixed") or "mixed"
        if difficulty not in ("standard", "advanced"):
            raise BridgeHTTPError(400, "difficulty は 'standard' または 'advanced' を指定してください")
        if wait_type not in ("mixed", "ryanmen", "gukei", "kanchan", "penchan", "shanpon"):
            raise BridgeHTTPError(400, "不正な wait_type です")

        problem = generate_riichi_reading_problem(difficulty=difficulty, wait_type=wait_type)
        RIICHI_READING_CACHE[problem.problem_id] = problem
        while len(RIICHI_READING_CACHE) > RIICHI_READING_CACHE_LIMIT:
            RIICHI_READING_CACHE.popitem(last=False)

        return 200, "application/json; charset=utf-8", json.dumps(problem.to_public_dict(), ensure_ascii=False)

    if m == "POST" and path == "/api/riichi-reading/submit":
        req = _parse_json_body(body_text)
        problem = RIICHI_READING_CACHE.get(req.get("problem_id", ""))
        if problem is None:
            raise BridgeHTTPError(
                404,
                "問題データが見つかりません。新しい問題を出題してください。",
            )
        evaluation = evaluate_user_selection(
            problem=problem,
            selected_tiles34=req.get("selected_tiles34", []),
            elapsed_seconds=float(req.get("elapsed_seconds", 0.0)),
        )
        out = {
            "status": "ok",
            "evaluation": evaluation.to_dict(),
            "solution": problem.to_solution_dict(),
        }
        return 200, "application/json; charset=utf-8", json.dumps(out, ensure_ascii=False)

    # ---------- 配牌・序盤の進行判断 ----------
    if m == "GET" and path == "/api/opening-strategy/new":
        archetype = _q_one(qs, "archetype", "mixed") or "mixed"
        if archetype.lower() != "mixed" and archetype.upper() not in ("A", "B", "C", "D"):
            raise BridgeHTTPError(
                400,
                "archetype は 'mixed', 'A', 'B', 'C', 'D' のいずれかを指定してください",
            )
        problem = generate_opening_strategy_problem(archetype=archetype)
        OPENING_STRATEGY_CACHE[problem.problem_id] = problem
        while len(OPENING_STRATEGY_CACHE) > OPENING_STRATEGY_CACHE_LIMIT:
            OPENING_STRATEGY_CACHE.popitem(last=False)
        return 200, "application/json; charset=utf-8", json.dumps(problem.to_public_dict(), ensure_ascii=False)

    if m == "POST" and path == "/api/opening-strategy/submit":
        req = _parse_json_body(body_text)
        problem = OPENING_STRATEGY_CACHE.get(req.get("problem_id", ""))
        if problem is None:
            raise BridgeHTTPError(
                404,
                "問題データが見つかりません。新しい問題を出題してください。",
            )
        evaluation = evaluate_opening_strategy_answer(
            problem=problem,
            selected_route=str(req.get("selected_route", "")),
            selected_tile_id=int(req.get("selected_tile_id", -1)),
            elapsed_seconds=float(req.get("elapsed_seconds", 0.0)),
        )
        out = {
            "status": "ok",
            "evaluation": evaluation.to_dict(),
            "solution": problem.to_solution_dict(),
        }
        return 200, "application/json; charset=utf-8", json.dumps(out, ensure_ascii=False)

    # ---------- 現代麻雀技術論 比較クイズ＆優先度早見表 ----------
    if m == "GET" and path == "/api/genma/tables":
        return 200, "application/json; charset=utf-8", json.dumps(get_all_reference_tables(), ensure_ascii=False)

    if m == "GET" and path == "/api/genma/quiz/new":
        category = (_q_one(qs, "category", "mixed") or "mixed").strip().lower()
        choices = _parse_int(_q_one(qs, "choices"), 2) or 2
        subgroup = (_q_one(qs, "subgroup", "all") or "all").strip().lower()
        difficulty = (_q_one(qs, "difficulty", "normal") or "normal").strip().lower()
        if category not in ("mixed", "isolated", "isolated_detailed", "betaori", "push_fold"):
            raise BridgeHTTPError(
                400,
                "category は 'mixed', 'isolated', 'isolated_detailed', 'betaori', 'push_fold' のいずれかを指定してください",
            )
        if subgroup not in ("all", "19", "28", "37", "cross"):
            raise BridgeHTTPError(
                400,
                "subgroup は 'all', '19', '28', '37', 'cross' のいずれかを指定してください",
            )
        if difficulty not in ("normal", "close", "adjacent"):
            raise BridgeHTTPError(
                400,
                "difficulty は 'normal', 'close', 'adjacent' のいずれかを指定してください",
            )
        out = generate_genma_quiz(
            category=category,
            choices=max(2, min(3, choices)),
            subgroup=subgroup,
            difficulty=difficulty,
        )
        return 200, "application/json; charset=utf-8", json.dumps(out, ensure_ascii=False)

    if m == "POST" and path == "/api/genma/quiz/submit":
        req = _parse_json_body(body_text)
        result = evaluate_genma_quiz_answer(
            quiz_id=str(req.get("quiz_id", "")),
            selected_choice_id=str(req.get("selected_choice_id", "")),
        )
        if result is None:
            raise BridgeHTTPError(404, "クイズデータが見つかりません。新しい問題を出題してください。")
        return 200, "application/json; charset=utf-8", json.dumps(result, ensure_ascii=False)

    # ---------- 複数枚複合形（4〜10枚形）分解・ツモ変化・相性ラボ ----------
    if m == "GET" and path == "/api/compound/catalog":
        category = _q_one(qs, "category", "all") or "all"
        out = {
            "categories": COMPOUND_SHAPE_CATEGORIES,
            "items": get_catalog_by_category(category),
        }
        return 200, "application/json; charset=utf-8", json.dumps(out, ensure_ascii=False)

    if m == "GET" and path == "/api/compound/analyze":
        shape = _q_one(qs, "shape", "344566m") or "344566m"
        try:
            out = analyze_compound_shape(shape)
        except ValueError as e:
            raise BridgeHTTPError(400, str(e))
        return 200, "application/json; charset=utf-8", json.dumps(out, ensure_ascii=False)

    if m == "GET" and path == "/api/compound/quiz/new":
        mode = (_q_one(qs, "mode", "draw_drill") or "draw_drill").strip().lower()
        quiz_type = (_q_one(qs, "quiz_type", "all") or "all").strip().lower()
        length = (_q_one(qs, "length", "all") or "all").strip().lower()
        if mode not in ("draw_drill", "compat_drill"):
            raise BridgeHTTPError(400, "mode は 'draw_drill' または 'compat_drill' を指定してください")
        out = generate_compound_quiz(mode=mode, quiz_type=quiz_type, length_filter=length)
        return 200, "application/json; charset=utf-8", json.dumps(out, ensure_ascii=False)

    if m == "POST" and path == "/api/compound/quiz/submit":
        req = _parse_json_body(body_text)
        result = evaluate_compound_quiz_answer(
            quiz_id=str(req.get("quiz_id", "")),
            selected_choice_id=req.get("selected_choice_id"),
            selected_nums=req.get("selected_nums"),
        )
        if result is None:
            raise BridgeHTTPError(404, "クイズデータが見つかりません。新しい問題を出題してください。")
        return 200, "application/json; charset=utf-8", json.dumps(result, ensure_ascii=False)

    raise BridgeHTTPError(404, f"未対応のAPIエンドポイントです: {m} {path}")


def register_miai_bridge(bridge: Any) -> str:
    """pyodide_worker.js で初期化した MiaiBrowserEngine を登録する"""
    register_web_miai_bridge(bridge)
    return json.dumps(get_miai_status(), ensure_ascii=False)


def handle_api_request(method: str, url: str, body_text: Optional[str] = None) -> str:
    """
    JS (Web Worker) から呼ばれる単一エントリポイント。
    常に JSON 文字列 {status, content_type, body, storage_sync?} を返す。
    """
    parsed = urlsplit(url)
    path = parsed.path
    qs = parse_qs(parsed.query)

    try:
        status, content_type, body = _dispatch(method, path, qs, body_text)
    except BridgeHTTPError as e:
        status = e.status
        content_type = "application/json; charset=utf-8"
        body = json.dumps({"detail": e.detail}, ensure_ascii=False)
    except Exception as e:
        status = 500
        content_type = "application/json; charset=utf-8"
        body = json.dumps({"detail": f"内部エラー: {type(e).__name__}: {e}"}, ensure_ascii=False)

    resp: Dict[str, Any] = {
        "status": status,
        "content_type": content_type,
        "body": body,
    }
    include_match = path.startswith("/api/match/") or path.startswith("/api/game/")
    sync = _collect_storage_sync(include_match_state=include_match)
    if sync:
        resp["storage_sync"] = sync

    return json.dumps(resp, ensure_ascii=False)


async def _dispatch_async(
    method: str,
    path: str,
    qs: Dict[str, List[str]],
    body_text: Optional[str],
) -> Optional[Tuple[int, str, str]]:
    """
    WebGPU (非同期推論) が有効なブラウザ環境（Galaxy S24 FE 等）向けの高速非同期ルート。
    未対象エンドポイントは None を返し、通常の同期 _dispatch（WASM SIMD128）へ委譲する。
    """
    if not is_webgpu_active():
        return None

    m = method.upper()
    if m == "GET" and path == "/api/game/state":
        data = await game_session.get_public_state_async()
        return 200, "application/json; charset=utf-8", json.dumps(data, ensure_ascii=False)

    if m == "POST" and path == "/api/game/new_round":
        data = await game_session.start_new_round_async(
            reset_match=_parse_bool(_q_one(qs, "reset_match"), False),
            match_mode=_q_one(qs, "match_mode"),
            starting_wind=_q_one(qs, "starting_wind"),
            rule_profile=_q_one(qs, "rule_profile"),
            yakuman_mode=(
                _parse_bool(_q_one(qs, "yakuman_mode"))
                if _q_one(qs, "yakuman_mode") is not None
                else None
            ),
        )
        return 200, "application/json; charset=utf-8", json.dumps(data, ensure_ascii=False)

    if m == "POST" and path == "/api/game/discard":
        req = _parse_json_body(body_text)
        data = await game_session.user_discard_async(
            tile_id=int(req["tile_id"]),
            declare_riichi=bool(req.get("declare_riichi", False)),
        )
        return 200, "application/json; charset=utf-8", json.dumps(data, ensure_ascii=False)

    if m == "POST" and path == "/api/game/call":
        req = _parse_json_body(body_text)
        data = await game_session.user_call_action_async(
            action=str(req.get("action", "skip")),
            meld_tile_ids=req.get("meld_tile_ids"),
        )
        return 200, "application/json; charset=utf-8", json.dumps(data, ensure_ascii=False)

    if m == "POST" and path == "/api/game/rule_profile":
        req = _parse_json_body(body_text)
        game_session.set_rule_profile(rule_profile=str(req.get("rule_profile", "last_avoid")))
        data = await game_session.get_public_state_async()
        return 200, "application/json; charset=utf-8", json.dumps(data, ensure_ascii=False)

    if m == "POST" and path == "/api/game/opponents":
        req = _parse_json_body(body_text)
        game_session.set_ai_opponents(mode=req.get("mode"), styles=req.get("styles"))
        data = await game_session.get_public_state_async()
        return 200, "application/json; charset=utf-8", json.dumps(data, ensure_ascii=False)

    if m == "POST" and path == "/api/efficiency/analyze":
        req = _parse_json_body(body_text)
        hand_str = req.get("hand_str", "")
        tiles136 = parse_hand_string_to_136(hand_str)
        if len(tiles136) == 13:
            used = set(tiles136)
            tiles136.append(next(i for i in range(136) if i not in used))
        if len(tiles136) == 14:
            dora136 = parse_hand_string_to_136(req.get("dora_str") or "1m")[:1] or [0]
            await precompute_snapshot_webgpu(
                tiles136=tiles136,
                dora_indicators136=dora136,
                opponents=req.get("opponents"),
                round_wind=int(req.get("round_wind", 0)),
                seat_wind=int(req.get("seat_wind", 0)),
                turn=int(req.get("turn", 6)),
                rule_profile=str(req.get("rule_profile", "last_avoid")),
            )
        return None

    return None


async def handle_api_request_async(method: str, url: str, body_text: Optional[str] = None) -> str:
    """
    Web Worker (pyodide_worker.js) から await で呼ばれる非同期エントリポイント。
    WebGPU 有効時は GPU 非同期推論を行い、それ以外は同期 WASM SIMD128 へ透過フォールバックする。
    """
    parsed = urlsplit(url)
    path = parsed.path
    qs = parse_qs(parsed.query)

    try:
        async_res = await _dispatch_async(method, path, qs, body_text)
        if async_res is None:
            status, content_type, body = _dispatch(method, path, qs, body_text)
        else:
            status, content_type, body = async_res
    except BridgeHTTPError as e:
        status = e.status
        content_type = "application/json; charset=utf-8"
        body = json.dumps({"detail": e.detail}, ensure_ascii=False)
    except Exception as e:
        status = 500
        content_type = "application/json; charset=utf-8"
        body = json.dumps({"detail": f"内部エラー: {type(e).__name__}: {e}"}, ensure_ascii=False)

    resp: Dict[str, Any] = {
        "status": status,
        "content_type": content_type,
        "body": body,
    }
    include_match = path.startswith("/api/match/") or path.startswith("/api/game/")
    sync = _collect_storage_sync(include_match_state=include_match)
    if sync:
        resp["storage_sync"] = sync

    return json.dumps(resp, ensure_ascii=False)
