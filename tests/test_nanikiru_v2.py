"""実戦「何切る」スタジオ v2（実戦進行シミュレーション・バンク・連続評価値・ブラインド弱点分析）のテスト"""

import json
import unittest

from fastapi.testclient import TestClient

from app import app
from backend.nanikiru import (
    NANIKIRU_CATEGORIES,
    create_nanikiru_session,
    grade_nanikiru_session,
    inspect_suit_clusters,
    load_nanikiru_bank,
    score_nanikiru_choice,
    simulate_real_game_nanikiru,
)
from backend.tiles import parse_hand_string_to_136, tiles136_to_counts34
from backend.web_bridge import handle_api_request


class TestNanikiruV2(unittest.TestCase):
    def test_shape_cluster_detection_4_7_10(self) -> None:
        # 4枚形: 3445m, 4567p
        h4 = parse_hand_string_to_136("3445m4567p12388s1z")
        c4 = inspect_suit_clusters(tiles136_to_counts34(h4))
        self.assertGreaterEqual(len(c4["shape_4_examples"]), 2)

        # 7枚形: 2344567p
        h7 = parse_hand_string_to_136("123m2344567p89s11z")
        c7 = inspect_suit_clusters(tiles136_to_counts34(h7))
        self.assertTrue(c7["shape_7_examples"], "Should detect 7-tile suit cluster")

        # 10枚形: 1223456789s
        h10 = parse_hand_string_to_136("1223456789s23p11z")
        c10 = inspect_suit_clusters(tiles136_to_counts34(h10))
        self.assertTrue(c10["shape_10_examples"], "Should detect 10-tile suit cluster")

    def test_continuous_scoring_is_not_binary(self) -> None:
        fake_analysis = {
            "best_choice": {
                "rank": 1,
                "tile": {"tile34": 0, "aka": False, "code": "1m", "name": "一萬"},
                "ev_score": 100.0,
                "miai_pt": 0.420,
                "ai_prob": 46.0,
                "shanten_after": 1,
                "ukeire_count": 18,
                "est_points": 5200,
                "good_shape_rate": 65.0,
                "safety": {"danger_pct": 5.0},
            },
            "candidates": [
                {
                    "rank": 1,
                    "tile": {"tile34": 0, "aka": False, "code": "1m", "name": "一萬"},
                    "ev_score": 100.0,
                    "miai_pt": 0.420,
                    "ai_prob": 46.0,
                    "shanten_after": 1,
                    "ukeire_count": 18,
                    "est_points": 5200,
                    "good_shape_rate": 65.0,
                    "safety": {"danger_pct": 5.0},
                },
                {
                    "rank": 2,
                    "tile": {"tile34": 8, "aka": False, "code": "9m", "name": "九萬"},
                    "ev_score": 88.0,  # 僅差の有力次善
                    "miai_pt": 0.386,
                    "ai_prob": 35.0,
                    "shanten_after": 1,
                    "ukeire_count": 17,
                    "est_points": 4800,
                    "good_shape_rate": 60.0,
                    "safety": {"danger_pct": 5.0},
                },
                {
                    "rank": 3,
                    "tile": {"tile34": 4, "aka": False, "code": "5m", "name": "五萬"},
                    "ev_score": -60.0,  # 明確な悪手（EVロス160）
                    "miai_pt": -0.040,
                    "ai_prob": 1.2,
                    "shanten_after": 2,
                    "ukeire_count": 8,
                    "est_points": 2600,
                    "good_shape_rate": 30.0,
                    "safety": {"danger_pct": 12.0},
                },
            ],
        }

        s1 = score_nanikiru_choice(fake_analysis, chosen_tile34=0, chosen_aka=False, problem_tags=["shape_4"])
        s2 = score_nanikiru_choice(fake_analysis, chosen_tile34=8, chosen_aka=False, problem_tags=["shape_4"])
        s3 = score_nanikiru_choice(fake_analysis, chosen_tile34=4, chosen_aka=False, problem_tags=["shape_4"])

        self.assertEqual(s1["continuous_score"], 100.0)
        self.assertEqual(s1["grade"], "S")
        # 次善手は0点ではなく 85〜97点の高い評価を受けること
        self.assertGreaterEqual(s2["continuous_score"], 85.0)
        self.assertLess(s2["continuous_score"], 100.0)
        self.assertTrue(s2["is_good"])
        # 大きな悪手は低スコア＆ミス傾向タグが付くこと
        self.assertLess(s3["continuous_score"], 42.0)
        self.assertIn("shape_4_blindspot", s3["tendency_tags"])

    def test_real_game_simulation_generates_full_table(self) -> None:
        prob = simulate_real_game_nanikiru(
            target_tag="push_fold",
            rule_profile="last_avoid",
            use_miai=False,
            seed=777,
            max_attempts=15,
            strict_difficulty=False,
        )
        self.assertEqual(len(prob["hand"]), 14)
        self.assertEqual(len(prob["players"]), 4)
        self.assertEqual(len(prob["scores"]), 4)
        # 4家の点棒＋供託リーチ棒の合計が 100,000 + 初期供託 整合であること
        self.assertGreaterEqual(sum(prob["scores"]), 95000)
        self.assertTrue(prob["round_label"])
        self.assertTrue(prob["dora_indicators"])
        # 他家の河が実際に生成されていること
        total_discards = sum(len(p["river"]) for p in prob["players"])
        self.assertGreaterEqual(total_discards, 12)

    def test_precomputed_bank_loaded_and_rich(self) -> None:
        bank = load_nanikiru_bank(force_reload=True)
        self.assertGreaterEqual(len(bank), 450, "Precomputed nanikiru bank should contain ~500 problems")
        covered = set()
        for item in bank:
            self.assertEqual(len(item["hand136"]), 14)
            self.assertIn("last_avoid", item["analyses"])
            self.assertIn("top_prize", item["analyses"])
            for tg in item["tags"]:
                covered.add(tg)
        for cat_id in NANIKIRU_CATEGORIES:
            self.assertIn(cat_id, covered, f"Bank missing category: {cat_id}")

    def test_blind_session_and_weakness_report_via_fastapi_and_bridge(self) -> None:
        # 1. FastAPI TestClient
        client = TestClient(app)
        r_start = client.post(
            "/api/nanikiru/session/start",
            json={"count": 5, "mode": "blind_eval", "rule_profile": "last_avoid"},
        )
        self.assertEqual(r_start.status_code, 200)
        sess = r_start.json()
        self.assertEqual(len(sess["problems"]), 5)
        # ブラインド中は解答・analysisが隠されていること
        for p in sess["problems"]:
            self.assertNotIn("analysis", p)
            self.assertEqual(len(p["players"]), 4)

        answers = [{"problem_id": p["problem_id"], "tile_id": p["hand"][0]["id"]} for p in sess["problems"]]
        r_sub = client.post(
            "/api/nanikiru/session/submit",
            json={"session_id": sess["session_id"], "answers": answers},
        )
        self.assertEqual(r_sub.status_code, 200)
        sub = r_sub.json()
        self.assertEqual(sub["status"], "ok")
        self.assertEqual(len(sub["items"]), 5)
        self.assertIn("session_summary", sub["report"])
        self.assertIn("categories", sub["report"])
        self.assertIn("recommended_training_tags", sub["report"])

        r_prof = client.get("/api/nanikiru/profile")
        self.assertEqual(r_prof.status_code, 200)
        prof_data = r_prof.json()
        self.assertGreaterEqual(prof_data["profile"]["bank_info"]["total_problems"], 48)

        # 2. Pyodide web_bridge 往復
        w_start = json.loads(
            handle_api_request(
                "POST",
                "/api/nanikiru/session/start",
                json.dumps({"count": 4, "mode": "category_drill", "target_tags": ["shape_7"], "rule_profile": "top_prize"}),
            )
        )
        self.assertEqual(w_start["status"], 200)
        w_sess = json.loads(w_start["body"])
        self.assertEqual(len(w_sess["problems"]), 4)
        w_ans = [{"problem_id": p["problem_id"], "tile_id": p["hand"][-1]["id"]} for p in w_sess["problems"]]
        w_sub = json.loads(
            handle_api_request(
                "POST",
                "/api/nanikiru/session/submit",
                json.dumps({"session_id": w_sess["session_id"], "answers": w_ans}),
            )
        )
        self.assertEqual(w_sub["status"], 200)
        w_body = json.loads(w_sub["body"])
        self.assertEqual(len(w_body["items"]), 4)


if __name__ == "__main__":
    unittest.main()
