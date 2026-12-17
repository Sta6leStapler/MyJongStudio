"""MIAI (Mikiri v2612) 換装のエンドツーエンド統合テスト"""

import time
import unittest

from fastapi.testclient import TestClient

from app import app
from backend.ai_brain import evaluate_hand_with_ai
from backend.drill_manager import CURATED_NANIKIRU_PROBLEMS
from backend.game_manager import LocalMatchGame
from backend.miai_engine import get_miai_status, is_miai_available
from backend.paifu import build_paifu_review_summary
from backend.tiles import parse_hand_string_to_136


class TestMiaiIntegration(unittest.TestCase):
    def test_miai_runtime_loaded(self) -> None:
        self.assertTrue(is_miai_available(), "MIAI runtime should be available locally")
        st = get_miai_status()
        self.assertTrue(st["available"])
        self.assertIn("4p", st["models_loaded"])
        self.assertIn("4p_h", st["models_loaded"])
        for b in ("A", "B", "C", "H"):
            self.assertIn(b, st["bots"])

    def test_evaluate_hand_uses_miai_for_both_rule_profiles(self) -> None:
        # 1シャンテン問題
        p = CURATED_NANIKIRU_PROBLEMS[0]
        tiles = parse_hand_string_to_136(p["full_hand_str"])
        dora = parse_hand_string_to_136(p["dora_indicator_str"])[:1]

        ev_c = evaluate_hand_with_ai(
            tiles136=tiles,
            dora_indicators136=dora,
            round_wind=p["round_wind"],
            seat_wind=p["seat_wind"],
            turn=p["turn"],
            rule_profile="last_avoid",
        )
        self.assertEqual(ev_c["miai_bot"], "C")
        self.assertIn("MIAI", ev_c["engine"])
        self.assertIsNotNone(ev_c["best_choice"])
        self.assertIsNotNone(ev_c["best_choice"].get("miai_pt"))
        prob_sum = sum(c["ai_prob"] for c in ev_c["candidates"])
        self.assertGreater(prob_sum, 98.0)

        ev_a = evaluate_hand_with_ai(
            tiles136=tiles,
            dora_indicators136=dora,
            round_wind=p["round_wind"],
            seat_wind=p["seat_wind"],
            turn=p["turn"],
            rule_profile="top_prize",
        )
        self.assertEqual(ev_a["miai_bot"], "A")
        self.assertIn("MIAI-A", ev_a["engine"])

    def test_tenpai_riichi_advice_uses_miai(self) -> None:
        # 良形テンパイ手 (123m 456p 789p 23s 55s + 9s -> 打9sリーチ)
        tiles = parse_hand_string_to_136("123m456789p23559s")
        dora = parse_hand_string_to_136("1p")[:1]
        ev = evaluate_hand_with_ai(
            tiles136=tiles,
            dora_indicators136=dora,
            round_wind=0,
            seat_wind=0,
            turn=6,
            rule_profile="last_avoid",
        )
        self.assertEqual(ev["miai_bot"], "C")
        self.assertIsNotNone(ev["riichi_advice"])
        self.assertIn("MIAI", ev["riichi_advice"]["reason"])
        self.assertEqual(ev["best_choice"]["tile"]["code"], "9s")

    def test_live_match_full_round_and_paifu_review(self) -> None:
        game = LocalMatchGame()
        game.set_ai_opponents(mode="custom", styles=["miai_a", "miai_b", "miai_h"])
        state = game.start_new_round(reset_match=True, match_mode="tonpu", starting_wind="east")
        self.assertTrue(state["ai_engine"]["available"])
        self.assertEqual(state["seat_ai_styles"], {"1": "miai_a", "2": "miai_b", "3": "miai_h"})

        t0 = time.perf_counter()
        steps = 0
        saw_coach_miai = False
        while state["phase"] != "round_end" and steps < 60:
            steps += 1
            if state["phase"] == "wait_user_discard":
                coach = state.get("coach_analysis") or {}
                if coach.get("miai_bot") in ("A", "C"):
                    saw_coach_miai = True
                if state.get("can_tsumo"):
                    state = game.user_tsumo()
                else:
                    best = coach.get("best_choice")
                    tid = best["tile"]["id"] if best else state["players"][0]["hand"][-1]["id"]
                    can_r = state.get("can_riichi") and tid in (state.get("riichi_discard_ids") or [])
                    rec_r = bool((coach.get("riichi_advice") or {}).get("recommend_riichi", False))
                    state = game.user_discard(tid, declare_riichi=(can_r and rec_r))
            elif state["phase"] == "wait_user_call":
                pcall = state.get("pending_call") or {}
                if pcall.get("can_ron"):
                    state = game.user_call_action("ron")
                else:
                    state = game.user_call_action("skip")
            else:
                break
        elapsed = time.perf_counter() - t0
        self.assertEqual(state["phase"], "round_end", f"Round did not finish within {steps} steps")
        self.assertTrue(saw_coach_miai, "Coach should have evaluated at least one turn with MIAI")
        self.assertLess(elapsed, 30.0, f"Full round took too long: {elapsed:.2f}s")

        # フルコンテキスト MIAI 牌譜再検討（ラス回避 vs トップ取り比較）
        rec = game.get_current_paifu_record()
        self.assertGreaterEqual(len(rec["rounds"]), 1)
        summary = build_paifu_review_summary(rec, rule_profile="last_avoid", reanalyze=True, compare_other=True)
        self.assertEqual(summary["rule_profile"], "last_avoid")
        self.assertGreaterEqual(len(summary["rounds"]), 1)

        # スナップショット保存・復元後もMIAI対局が続行できることを確認
        snap = game.export_snapshot()
        game2 = LocalMatchGame()
        self.assertTrue(game2.import_snapshot(snap))
        st2 = game2.start_new_round(reset_match=False)
        self.assertIn(st2["phase"], ("wait_user_discard", "wait_user_call", "round_end"))

    def test_fastapi_endpoints(self) -> None:
        client = TestClient(app)
        r = client.get("/api/ai/status")
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()["available"])

        r_n = client.get("/api/nanikiru/new?source=curated&index=0&rule_profile=last_avoid")
        self.assertEqual(r_n.status_code, 200)
        data_n = r_n.json()
        self.assertEqual(data_n["analysis"]["miai_bot"], "C")

        r_e = client.post(
            "/api/efficiency/analyze",
            json={"hand_str": "3445m3456p234678s", "dora_str": "2p", "rule_profile": "top_prize"},
        )
        self.assertEqual(r_e.status_code, 200)
        data_e = r_e.json()
        self.assertEqual(data_e["analysis"]["miai_bot"], "A")
        self.assertEqual(data_e["analysis"]["best_choice"]["tile"]["code"], "4m")

        r_g = client.get("/api/game/state")
        self.assertEqual(r_g.status_code, 200)
        self.assertTrue(r_g.json()["ai_engine"]["available"])


class TestWebBridgeMiai(unittest.TestCase):
    """Android / GitHub Pages (Pyodide + WebGPU/WASM) 向けブラウザブリッジ検証"""

    def test_pure_python_parse_and_webgpu_async_bridge(self) -> None:
        import asyncio
        import json
        from backend import miai_engine, web_bridge

        # 実 Mikiri 4p モデルを使ってブラウザ側 MiaiBrowserEngine の挙動を再現するフェイクブリッジ
        _, model_4p = miai_engine._RUNTIME.get_model("4p")

        class FakeWebGpuBridge:
            def __init__(self) -> None:
                self.available = True
                self.backendKind = "webgpu"
                self.resetGeneration = 0
                self.sessions = {}
                self.async_calls = 0
                self.sync_calls = 0

            def getStatus(self):
                return {
                    "available": self.available,
                    "engine": "MIAI (Mikiri WebGPU)" if self.backendKind == "webgpu" else "MIAI (Mikiri WASM SIMD128)",
                    "backend": self.backendKind,
                    "models_loaded": ["4p"],
                    "bots": ["A", "B", "C", "H"],
                    "error": None,
                }

            def _get_sess(self, key, seat, bot, east_only, rebuild):
                if rebuild or key not in self.sessions:
                    if key in self.sessions:
                        self.sessions[key].close()
                    self.sessions[key] = model_4p.new_mjai_session(
                        seat=int(seat), bot=str(bot), east_only=bool(east_only), top_k=128
                    )
                return self.sessions[key]

            def evalSeatDeltaSync(self, seat_key, viewer_seat, bot_id, east_only, delta_json, is_rebuild, with_outcome):
                self.sync_calls += 1
                sess = self._get_sess(seat_key, viewer_seat, bot_id, east_only, is_rebuild)
                delta = json.loads(delta_json)
                if with_outcome and len(delta) > 1:
                    sess.feed(delta[:-1], with_outcome=False)
                    raw = sess.feed(delta[-1], with_outcome=True)
                else:
                    raw = sess.feed(delta, with_outcome=bool(with_outcome))
                return json.dumps(raw)

            async def evalSeatDeltaAsync(self, seat_key, viewer_seat, bot_id, east_only, delta_json, is_rebuild, with_outcome):
                self.async_calls += 1
                return self.evalSeatDeltaSync(seat_key, viewer_seat, bot_id, east_only, delta_json, is_rebuild, with_outcome)

            def evalTailEventsSync(self, viewer_seat, bot_id, east_only, events_json, tail_frames, with_outcome):
                self.sync_calls += 1
                events = json.loads(events_json)
                sess = model_4p.new_mjai_session(
                    seat=int(viewer_seat), bot=str(bot_id), east_only=bool(east_only), top_k=128
                )
                try:
                    if with_outcome and len(events) > 1:
                        sess.feed(events[:-1], with_outcome=False)
                        raw = sess.feed(events[-1], with_outcome=True)
                    else:
                        raw = sess.feed(events, with_outcome=bool(with_outcome))
                    return json.dumps(raw)
                finally:
                    sess.close()

            async def evalTailEventsAsync(self, viewer_seat, bot_id, east_only, events_json, tail_frames, with_outcome):
                self.async_calls += 1
                return self.evalTailEventsSync(viewer_seat, bot_id, east_only, events_json, tail_frames, with_outcome)

            def resetRound(self):
                for s in self.sessions.values():
                    s.close()
                self.sessions.clear()

        fake = FakeWebGpuBridge()
        old_np = miai_engine.np
        try:
            # Pyodide 同様に numpy 無し状態 + WebGPU ブリッジ登録でエンドツーエンド検証
            miai_engine.np = None
            web_bridge.register_miai_bridge(fake)

            async def run_flow():
                st_raw = await web_bridge.handle_api_request_async("GET", "/api/ai/status", None)
                st_env = json.loads(st_raw)
                self.assertEqual(st_env["status"], 200)
                st_body = json.loads(st_env["body"])
                self.assertTrue(st_body["available"])
                self.assertEqual(st_body["backend"], "webgpu")
                self.assertEqual(st_body["engine"], "MIAI (Mikiri WebGPU)")

                # 牌効率解析 (WebGPU async パス)
                eff_raw = await web_bridge.handle_api_request_async(
                    "POST",
                    "/api/efficiency/analyze",
                    json.dumps({"hand_str": "3445m3456p234678s", "dora_str": "2p", "rule_profile": "last_avoid"}),
                )
                eff_body = json.loads(json.loads(eff_raw)["body"])
                self.assertEqual(eff_body["analysis"]["miai_bot"], "C")
                self.assertEqual(eff_body["analysis"]["best_choice"]["tile"]["code"], "4m")

                # 新規対局開始 (WebGPU async パス)
                start_raw = await web_bridge.handle_api_request_async(
                    "POST",
                    "/api/game/new_round?reset_match=true&match_mode=tonpu&starting_wind=east",
                    None,
                )
                start_body = json.loads(json.loads(start_raw)["body"])
                self.assertIn(start_body["phase"], ("wait_user_discard", "wait_user_call", "round_end"))
                self.assertGreater(fake.async_calls, 0)

                # GPU device.lost による WASM SIMD128 自動フォールバックをシミュレート
                fake.resetRound()
                fake.resetGeneration += 1
                fake.backendKind = "wasm"
                if start_body["phase"] == "wait_user_discard":
                    tid = start_body["players"][0]["hand"][-1]["id"]
                    disc_raw = await web_bridge.handle_api_request_async(
                        "POST",
                        "/api/game/discard",
                        json.dumps({"tile_id": tid, "declare_riichi": False}),
                    )
                    disc_body = json.loads(json.loads(disc_raw)["body"])
                    self.assertIn(disc_body["phase"], ("wait_user_discard", "wait_user_call", "round_end"))

            asyncio.run(run_flow())
        finally:
            fake.resetRound()
            web_bridge.register_miai_bridge(None)
            miai_engine.np = old_np


if __name__ == "__main__":
    unittest.main()
