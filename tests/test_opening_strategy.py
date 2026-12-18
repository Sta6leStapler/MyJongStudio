"""配牌・序盤の進行判断トレーニング（メンゼン vs ホンイツ/チートイツ）の単体・統合テスト"""

import json
import unittest

from fastapi.testclient import TestClient

from app import app
from backend.opening_strategy import (
    analyze_opening_hand,
    evaluate_opening_strategy_answer,
    generate_opening_strategy_problem,
)
from backend.tiles import parse_hand_string_to_136
from backend.web_bridge import handle_api_request


class TestOpeningStrategyCore(unittest.TestCase):
    def _assert_common_invariants(self, prob) -> None:
        self.assertEqual(len(prob.hand136), 14)
        self.assertEqual(prob.hand136, sorted(prob.hand136))

        # 手牌＋ドラ表示牌＋他家河で牌ID重複がないこと
        all_ids = list(prob.hand136) + [prob.dora_indicator136]
        for rv in prob.opponent_rivers:
            all_ids.extend(rv.discards)
        self.assertEqual(len(all_ids), len(set(all_ids)), "Duplicate tile136 detected across board")

        # 公開辞書に正解・解説が漏れていないこと
        pub = prob.to_public_dict()
        self.assertEqual(len(pub["hand"]), 14)
        self.assertNotIn("correct_route", pub)
        self.assertNotIn("explanation", pub)
        self.assertEqual(len(pub["route_options"]), 4)

        # 構造化解説が充実していること
        exp = prob.explanation
        self.assertTrue(exp.headline)
        self.assertTrue(exp.shape_and_value_basis)
        self.assertTrue(exp.why_this_route)
        self.assertTrue(exp.why_this_discard)
        self.assertEqual(len(exp.rejected_routes), 3)

    def test_archetype_a_good_shape_high_value(self) -> None:
        saw_rich_suit_trap = False
        for seed in range(30):
            prob = generate_opening_strategy_problem(archetype="A", seed=100 + seed)
            self._assert_common_invariants(prob)
            self.assertEqual(prob.archetype, "A")
            self.assertEqual(prob.correct_route, "menzen")
            self.assertGreaterEqual(prob.analysis.ryanmen_count, 1)
            self.assertGreaterEqual(prob.analysis.completed_mentsu, 2)
            self.assertGreaterEqual(prob.analysis.menzen_expected_han, 3)
            if prob.sub_pattern == "a_rich_suit_trap":
                saw_rich_suit_trap = True
                dom_cnt = prob.analysis.suit_counts[prob.analysis.dominant_suit]
                self.assertGreaterEqual(dom_cnt, 8)
        self.assertTrue(saw_rich_suit_trap, "Pattern A should include one-suit-heavy trap hands")

    def test_archetype_b_bad_shape_honitsu_or_chiitoitsu(self) -> None:
        saw_honitsu = False
        saw_chiitoitsu = False
        for seed in range(40):
            prob = generate_opening_strategy_problem(archetype="B", seed=200 + seed)
            self._assert_common_invariants(prob)
            self.assertEqual(prob.archetype, "B")
            self.assertIn(prob.correct_route, ("honitsu", "chiitoitsu"))
            self.assertEqual(prob.analysis.ryanmen_count, 0)
            self.assertLessEqual(prob.analysis.dora_count, 1)
            # 第一打正解は孤立役牌(字牌>=27)ではなく他色のバラ数牌(<27)であること
            for t34 in prob.correct_discards34:
                self.assertLess(t34, 27, f"Pattern B first discard must be off-suit numbered tile, got {t34}")
            if prob.correct_route == "honitsu":
                saw_honitsu = True
            else:
                saw_chiitoitsu = True
                self.assertGreaterEqual(prob.analysis.pair_count, 4)
        self.assertTrue(saw_honitsu)
        self.assertTrue(saw_chiitoitsu)

    def test_archetype_c_trap_yaku_honitsu(self) -> None:
        saw_chanta = False
        saw_sanshoku = False
        for seed in range(30):
            prob = generate_opening_strategy_problem(archetype="C", seed=300 + seed)
            self._assert_common_invariants(prob)
            self.assertEqual(prob.archetype, "C")
            self.assertEqual(prob.correct_route, "honitsu")
            self.assertEqual(prob.analysis.ryanmen_count, 0)
            self.assertGreaterEqual(prob.analysis.gukei_total, 3)
            self.assertGreaterEqual(prob.analysis.dominant_with_honors, 9)
            # 第一打正解は字牌ではなく他色の愚形数牌であること
            for t34 in prob.correct_discards34:
                self.assertLess(t34, 27)
            if prob.sub_pattern == "c_chanta_trap":
                saw_chanta = True
            elif prob.sub_pattern == "c_sanshoku_trap":
                saw_sanshoku = True
        self.assertTrue(saw_chanta)
        self.assertTrue(saw_sanshoku)

    def test_archetype_d_balance_kuttsuki(self) -> None:
        saw_dead_yakuhai = False
        for seed in range(30):
            prob = generate_opening_strategy_problem(archetype="D", seed=400 + seed)
            self._assert_common_invariants(prob)
            self.assertEqual(prob.archetype, "D")
            self.assertEqual(prob.correct_route, "tanyao_balance")
            # 正解第一打に中張くっつき牌(3〜7)が含まれないこと
            for t34 in prob.correct_discards34:
                if t34 < 27:
                    num = (t34 % 9) + 1
                    self.assertIn(num, (1, 9), "Pattern D must keep 3..7 kuttsuki tiles")
            if prob.sub_pattern == "d_dead_yakuhai_balance":
                saw_dead_yakuhai = True
                total_river_tiles = sum(len(rv.discards) for rv in prob.opponent_rivers)
                self.assertGreaterEqual(total_river_tiles, 2)
        self.assertTrue(saw_dead_yakuhai)

    def test_analyzer_taatsu_counts(self) -> None:
        # 234m 67m 34p 88p 13s 89s 1z -> 面子1(234m), 両面2(67m,34p), 対子1(88p), カンチャン1(13s), ペンチャン1(89s)
        hand = parse_hand_string_to_136("23467m3488p1389s1z")
        dora_ind = parse_hand_string_to_136("9m")[0]
        bd = analyze_opening_hand(hand, dora_ind, round_wind=0, seat_wind=1)
        self.assertEqual(bd.completed_mentsu, 1)
        self.assertEqual(bd.ryanmen_count, 2)
        self.assertEqual(bd.kanchan_count, 1)
        self.assertEqual(bd.penchan_count, 1)
        self.assertEqual(bd.pair_count, 1)
        self.assertEqual(bd.gukei_total, 2)

    def test_evaluator_scoring_cases(self) -> None:
        prob = generate_opening_strategy_problem(archetype="B", seed=42)
        wrong_route = "menzen"
        wrong_tile_id = next(t for t in prob.hand136 if (t // 4) not in prob.correct_discards34)

        ev_perfect = evaluate_opening_strategy_answer(prob, prob.correct_route, prob.primary_discard136, 4.2)
        self.assertEqual(ev_perfect.score, 100)
        self.assertEqual(ev_perfect.rank, "S")
        self.assertTrue(ev_perfect.route_correct)
        self.assertTrue(ev_perfect.discard_correct)

        ev_route_only = evaluate_opening_strategy_answer(prob, prob.correct_route, wrong_tile_id, 5.0)
        self.assertEqual(ev_route_only.score, 60)
        self.assertEqual(ev_route_only.rank, "B")
        self.assertTrue(ev_route_only.route_correct)
        self.assertFalse(ev_route_only.discard_correct)

        ev_disc_only = evaluate_opening_strategy_answer(prob, wrong_route, prob.primary_discard136, 5.0)
        self.assertEqual(ev_disc_only.score, 40)
        self.assertEqual(ev_disc_only.rank, "C")
        self.assertFalse(ev_disc_only.route_correct)
        self.assertTrue(ev_disc_only.discard_correct)

        ev_miss = evaluate_opening_strategy_answer(prob, wrong_route, wrong_tile_id, 5.0)
        self.assertEqual(ev_miss.score, 0)
        self.assertEqual(ev_miss.rank, "C")

    def test_fastapi_and_web_bridge_roundtrip(self) -> None:
        # 1. FastAPI TestClient
        client = TestClient(app)
        r_new = client.get("/api/opening-strategy/new?archetype=C")
        self.assertEqual(r_new.status_code, 200)
        pub = r_new.json()
        self.assertEqual(len(pub["hand"]), 14)

        r_sub = client.post(
            "/api/opening-strategy/submit",
            json={
                "problem_id": pub["problem_id"],
                "selected_route": "honitsu",
                "selected_tile_id": pub["hand"][0]["id"],
                "elapsed_seconds": 3.5,
            },
        )
        self.assertEqual(r_sub.status_code, 200)
        sub = r_sub.json()
        self.assertEqual(sub["status"], "ok")
        self.assertTrue(sub["evaluation"]["route_correct"])
        self.assertEqual(sub["solution"]["archetype"], "C")

        # 2. Pyodide web_bridge
        w_new_env = json.loads(handle_api_request("GET", "/api/opening-strategy/new?archetype=A", None))
        self.assertEqual(w_new_env["status"], 200)
        w_pub = json.loads(w_new_env["body"])
        w_sub_env = json.loads(
            handle_api_request(
                "POST",
                "/api/opening-strategy/submit",
                json.dumps(
                    {
                        "problem_id": w_pub["problem_id"],
                        "selected_route": "menzen",
                        "selected_tile_id": w_pub["hand"][-1]["id"],
                        "elapsed_seconds": 2.1,
                    }
                ),
            )
        )
        self.assertEqual(w_sub_env["status"], 200)
        w_sub = json.loads(w_sub_env["body"])
        self.assertEqual(w_sub["solution"]["archetype"], "A")
        self.assertTrue(w_sub["evaluation"]["route_correct"])


if __name__ == "__main__":
    unittest.main()
