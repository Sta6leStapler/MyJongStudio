import unittest

from backend.engine import calculate_shanten, get_ukeire_for_13_tiles
from backend.tiles import tiles136_to_counts34
from backend.riichi_reading import (
    DiscardTile,
    PlayerRiver,
    analyze_riichi_board,
    generate_riichi_reading_problem,
    evaluate_user_selection,
)


class TestRiichiReadingCore(unittest.TestCase):
    def _assert_problem_integrity(self, prob, expect_advanced: bool = False):
        # 1. 全牌136IDに重複がないこと（同一牌種5枚以上も自動的に不可能）
        all_ids = list(prob.riichi_hand136) + list(prob.user_hand136) + [prob.dora_indicator136]
        for p in prob.players:
            all_ids.extend(d.tile136 for d in p.discards)
        self.assertEqual(len(all_ids), len(set(all_ids)), "牌IDに重複があります")
        counts_all = tiles136_to_counts34(all_ids)
        self.assertTrue(all(c <= 4 for c in counts_all), "同一牌種が5枚以上存在します")

        # 2. 自家手牌は13〜14枚、リーチ者手牌は13枚テンパイ
        self.assertIn(len(prob.user_hand136), (13, 14))
        self.assertEqual(len(prob.riichi_hand136), 13)
        rc34 = tiles136_to_counts34(prob.riichi_hand136)
        self.assertEqual(calculate_shanten(rc34), 0, "リーチ者手牌がテンパイではありません")
        uk = get_ukeire_for_13_tiles(rc34)
        computed_waits = sorted(item["tile34"] for item in uk["tiles"])
        self.assertEqual(computed_waits, sorted(prob.actual_waits34))

        # 3. リーチ宣言牌と非フリテン検証
        riichi_river = prob.players[prob.riichi_seat]
        self.assertTrue(riichi_river.is_riichi)
        self.assertGreaterEqual(len(riichi_river.discards), 7)
        last_discard = riichi_river.discards[-1]
        self.assertTrue(last_discard.is_riichi_declaration)
        self.assertFalse(last_discard.is_tsumogiri)
        self.assertEqual(last_discard.tile136, prob.declaration_tile136)

        riichi_discards34 = {d.tile34 for d in riichi_river.discards}
        for w in prob.actual_waits34:
            self.assertNotIn(w, riichi_discards34, "リーチ者がフリテンになっています")

        # 4. 消去法・絞り込み要素の検証
        an = prob.analysis
        self.assertTrue(
            set(prob.actual_waits34).issubset(set(an.expected_target_tiles34)),
            "実際の待ち牌が模範解答に含まれていません",
        )
        self.assertTrue(
            any(3 <= ((w % 9) + 1) <= 7 for w in an.step1.wall_tiles34),
            "3〜7の4枚見え（壁）が存在しません",
        )
        self.assertGreater(len(an.step1.early_discards), 0, "早切り牌が存在しません")
        self.assertTrue(
            any(a.status in ("filtered_2plus", "wall_4") for a in an.step2.around_tiles),
            "宣言牌周辺の2枚見えフィルタ対象が存在しません",
        )
        self.assertGreaterEqual(len(an.expected_target_tiles34), 2)
        self.assertLessEqual(len(an.expected_target_tiles34), 8)
        self.assertTrue(bool(an.step1.summary_text))
        self.assertTrue(bool(an.step2.summary_text))

        # 5. 上級モードの矛盾パターン検証
        if expect_advanced:
            s3 = an.step3
            self.assertTrue(s3.has_contradiction, "上級問題に矛盾パターンが含まれていません")
            self.assertIsNotNone(s3.wall_adjacent_tile34)
            decl_t34 = prob.declaration_tile136 // 4
            self.assertEqual(decl_t34 // 9, s3.wall_adjacent_tile34 // 9)
            self.assertEqual(abs(decl_t34 - s3.wall_adjacent_tile34), 1)
            self.assertEqual(an.visible_counts34[s3.wall_adjacent_tile34], 4)
            self.assertGreater(len(s3.negated_suji), 0)
            for ns in s3.negated_suji:
                self.assertNotIn(ns, an.step1.honmei_suji)
            self.assertTrue(bool(s3.summary_text))

    def test_generate_standard_all_wait_types(self):
        for wait_type in ("ryanmen", "kanchan", "penchan", "shanpon", "mixed"):
            for seed in range(10, 15):
                prob = generate_riichi_reading_problem(
                    difficulty="standard",
                    wait_type=wait_type,
                    seed=seed,
                )
                self._assert_problem_integrity(prob, expect_advanced=False)
                if wait_type != "mixed":
                    self.assertEqual(prob.wait_category, wait_type)

    def test_generate_advanced_contradiction_patterns(self):
        for wait_type in ("ryanmen", "kanchan", "shanpon", "mixed"):
            for seed in range(100, 106):
                prob = generate_riichi_reading_problem(
                    difficulty="advanced",
                    wait_type=wait_type,
                    seed=seed,
                )
                self._assert_problem_integrity(prob, expect_advanced=True)

    def test_analyzer_deterministic_wall_early_gukei_contradiction(self):
        """
        手組みの盤面で、現物消去・壁(5p 4枚見え)・早切り(3p)・愚形2枚見え除外・
        上級矛盾(宣言牌6pの隣5pが4枚見えで4-7p否定)が正確に判定されることを検証する。
        """
        # tile34: 3p=11, 4p=12, 5p=13, 6p=14, 7p=15, 8p=16, 1m=0, 9s=26
        # リーチ者(seat=2): 2巡目に3p早切り、最終宣言牌に6p
        p2 = PlayerRiver(
            seat=2,
            name="対家（リーチ）",
            wind=2,
            is_riichi=True,
            riichi_turn=4,
            discards=[
                DiscardTile(tile136=27 * 4, turn=1),         # 東
                DiscardTile(tile136=11 * 4, turn=2),         # 3p (早切り)
                DiscardTile(tile136=4 * 4, turn=3),          # 5m (2-5m, 5-8m現物消去)
                DiscardTile(tile136=14 * 4, turn=4, is_tsumogiri=False, is_riichi_declaration=True),  # 6p宣言牌
            ],
        )
        # 他家河＋自家手牌で 5p(13) を4枚見え、7p(15) を2枚見えにする
        p0 = PlayerRiver(seat=0, name="自家", wind=0, discards=[DiscardTile(tile136=13 * 4 + 0, turn=1)])
        p1 = PlayerRiver(seat=1, name="下家", wind=1, discards=[DiscardTile(tile136=13 * 4 + 1, turn=1), DiscardTile(tile136=15 * 4 + 0, turn=2)])
        p3 = PlayerRiver(seat=3, name="上家", wind=3, discards=[DiscardTile(tile136=13 * 4 + 2, turn=1), DiscardTile(tile136=15 * 4 + 1, turn=2)])
        user_hand = [
            13 * 4 + 3,  # 5p の4枚目 -> これで5pが4枚見えの壁！
            0 * 4, 1 * 4, 2 * 4, 9 * 4, 18 * 4, 19 * 4, 20 * 4, 21 * 4, 22 * 4, 23 * 4, 24 * 4, 25 * 4,
        ]
        dora_ind = 31 * 4  # 白

        analysis = analyze_riichi_board(
            players=[p0, p1, p2, p3],
            riichi_seat=2,
            user_hand136=user_hand,
            dora_indicator136=dora_ind,
            declaration_tile136=14 * 4,
        )

        # 壁チェック: 5p(13) が4枚見えで 3-6p, 4-7p が否定される
        self.assertIn(13, analysis.step1.wall_tiles34)
        self.assertIn("4-7p", analysis.step1.eliminated_by_wall.get("5p", []))
        self.assertNotIn("4-7p", analysis.step1.honmei_suji)

        # 早切りチェック: 3p(11) の早切りにより 1-4p, 2-5p が薄い
        self.assertIn("1-4p", analysis.step1.weakened_by_early_discard)
        self.assertIn("2-5p", analysis.step1.weakened_by_early_discard)

        # 愚形フィルタチェック: 宣言牌6p(14) 周辺(4p, 5p, 7p, 8p)のうち
        # 5pは4枚見え、7pは2枚見えで除外され、4p・8pは警戒候補に残る
        self.assertIn(15, analysis.step2.filtered_out_tiles34)  # 7p (2枚見え除外)
        self.assertIn(13, analysis.step2.filtered_out_tiles34)  # 5p (4枚見え除外)
        self.assertIn(12, analysis.step2.dangerous_gukei_tiles34)  # 4p
        self.assertIn(16, analysis.step2.dangerous_gukei_tiles34)  # 8p

        # 矛盾判定チェック: 宣言牌6pの下隣5pが4枚見え + 過去3p切り -> 4-7p が矛盾否定される
        self.assertTrue(analysis.step3.has_contradiction)
        self.assertEqual(analysis.step3.wall_adjacent_tile34, 13)
        self.assertIn("4-7p", analysis.step3.negated_suji)

    def test_evaluator_scoring(self):
        prob = generate_riichi_reading_problem(difficulty="standard", wait_type="ryanmen", seed=42)
        expected = prob.analysis.expected_target_tiles34

        # 1. 完全一致 -> 100点 / S
        res_perfect = evaluate_user_selection(prob, expected, elapsed_seconds=12.3)
        self.assertEqual(res_perfect.score, 100)
        self.assertEqual(res_perfect.rank, "S")
        self.assertTrue(res_perfect.exact_match)
        self.assertTrue(res_perfect.hit_actual_wait)

        # 2. 空選択 -> 0点 / C
        res_empty = evaluate_user_selection(prob, [], elapsed_seconds=5.0)
        self.assertEqual(res_empty.score, 0)
        self.assertEqual(res_empty.rank, "C")
        self.assertFalse(res_empty.hit_actual_wait)

        # 3. 実際の待ち牌をすべて含みつつ1枚だけ過剰選択 -> 高得点
        extra = next(t for t in range(34) if t not in expected)
        res_over = evaluate_user_selection(prob, expected + [extra], elapsed_seconds=18.0)
        self.assertGreaterEqual(res_over.score, 80)
        self.assertTrue(res_over.hit_actual_wait)
        self.assertEqual(res_over.false_positives34, [extra])
        self.assertEqual(res_over.missed_tiles34, [])

    def test_fastapi_endpoints_roundtrip(self):
        from fastapi.testclient import TestClient
        from app import app, RIICHI_READING_CACHE

        client = TestClient(app)
        for diff in ("standard", "advanced"):
            r_new = client.get(f"/api/riichi-reading/new?difficulty={diff}&wait_type=mixed")
            self.assertEqual(r_new.status_code, 200)
            pub = r_new.json()

            # 公開ペイロードに正解手牌が漏洩していないこと
            self.assertIn("problem_id", pub)
            self.assertNotIn("riichi_hand", pub)
            self.assertNotIn("actual_waits", pub)
            self.assertEqual(len(pub["players"]), 4)
            self.assertIn(len(pub["user_hand"]), (13, 14))
            # 卓中央表示メタデータ（局・本場・供託・4家持ち点合計=100,000）
            self.assertIn("round_label", pub)
            self.assertGreaterEqual(pub["riichi_sticks"], 1)
            self.assertGreaterEqual(pub["honba"], 0)
            total_points = sum(pl["score"] for pl in pub["players"]) + pub["riichi_sticks"] * 1000
            self.assertEqual(total_points, 100000)

            # サーバーキャッシュから模範解答を取り出して満点提出テスト
            prob = RIICHI_READING_CACHE[pub["problem_id"]]
            r_sub = client.post(
                "/api/riichi-reading/submit",
                json={
                    "problem_id": pub["problem_id"],
                    "selected_tiles34": prob.analysis.expected_target_tiles34,
                    "elapsed_seconds": 14.5,
                },
            )
            self.assertEqual(r_sub.status_code, 200)
            body = r_sub.json()
            self.assertEqual(body["evaluation"]["score"], 100)
            self.assertEqual(body["evaluation"]["rank"], "S")
            self.assertEqual(len(body["solution"]["riichi_hand"]), 13)
            self.assertTrue(body["solution"]["analysis"]["step1"]["summary_text"])
            self.assertTrue(body["solution"]["analysis"]["step2"]["summary_text"])
            if diff == "advanced":
                self.assertTrue(body["solution"]["analysis"]["step3"]["has_contradiction"])

    def test_realistic_discard_ordering(self):
        from backend.tiles import get_dora_tile34, is_aka

        for seed in range(200, 215):
            prob = generate_riichi_reading_problem(
                difficulty="advanced" if seed % 2 else "standard",
                wait_type="mixed",
                seed=seed,
            )
            dora_t34 = get_dora_tile34(prob.dora_indicator136 // 4)
            for p in prob.players:
                self.assertGreaterEqual(len(p.discards), 7)
                # 1巡目は必ず手出し（配牌整理）
                self.assertFalse(p.discards[0].is_tsumogiri, "1巡目がツモ切りになっています")
                # 1〜2巡目にドラや赤5を切らない（特殊な枯渇時を除く）
                for d in p.discards[:2]:
                    self.assertNotEqual(d.tile34, dora_t34, "序盤1〜2巡目にドラを切っています")
                    self.assertFalse(is_aka(d.tile136), "序盤1〜2巡目に赤5を切っています")

            # リーチ者の序盤1〜4巡目で、早切り数牌(3,4,6,7)の後ろにオタ風や1/9端牌が来ていないこと
            rp = prob.players[prob.riichi_seat]
            early4 = rp.discards[:4]
            early_nums_idx = [
                i for i, d in enumerate(early4)
                if d.tile34 < 27 and ((d.tile34 % 9) + 1) in (3, 4, 6, 7)
            ]
            if early_nums_idx:
                first_mid_idx = early_nums_idx[0]
                for after_d in early4[first_mid_idx + 1:]:
                    # 早切りより後にオタ風や1/9が来ないこと
                    if after_d.tile34 >= 27:
                        is_yaku = (
                            after_d.tile34 >= 31
                            or (after_d.tile34 - 27) in (prob.round_wind % 4, rp.wind % 4)
                        )
                        self.assertTrue(is_yaku, "早切り数牌の後にオタ風を切っています")
                    else:
                        n = (after_d.tile34 % 9) + 1
                        self.assertNotIn(n, (1, 9), "早切り数牌の後に1・9端牌を切っています")


if __name__ == "__main__":
    unittest.main()
