"""複数枚複合形（4〜10枚形）分解・ツモ変化・相性ラボの単体・統合テスト"""

import json
import unittest

from fastapi.testclient import TestClient

from app import app
from backend.compound_shapes import (
    COMPOUND_SHAPE_CATALOG,
    analyze_compound_shape,
    evaluate_compound_quiz_answer,
    find_waits_mentsu_only,
    find_waits_with_pair,
    generate_compound_quiz,
    parse_single_suit_shape,
)
from backend.web_bridge import handle_api_request


class TestCompoundShapes(unittest.TestCase):
    def test_exact_waits_across_4_5_7_10_shapes(self) -> None:
        # 4連形 3456m -> 3,6
        c4, _, _ = parse_single_suit_shape("3456m")
        self.assertEqual(find_waits_with_pair(c4)["waits"], [3, 6])

        # 5連形 23456p -> 面子完成待ち 1,4,7
        c5, _, _ = parse_single_suit_shape("23456p")
        self.assertEqual(find_waits_mentsu_only(c5)["waits"], [1, 4, 7])

        # 7連形 2345678s -> 2,5,8
        c7, _, _ = parse_single_suit_shape("2345678s")
        self.assertEqual(find_waits_with_pair(c7)["waits"], [2, 5, 8])

        # 暗刻＋4連形 3334567m -> 5面張 2,4,5,7,8
        c7_5, _, _ = parse_single_suit_shape("3334567m")
        self.assertEqual(find_waits_with_pair(c7_5)["waits"], [2, 4, 5, 7, 8])

        # 中暗刻 3444567p -> 4面張 2,3,5,8
        c7_4, _, _ = parse_single_suit_shape("3444567p")
        self.assertEqual(find_waits_with_pair(c7_4)["waits"], [2, 3, 5, 8])

        # 10枚形 2223456789m -> 6面張 1,3,4,6,7,9
        c10, _, _ = parse_single_suit_shape("2223456789m")
        self.assertEqual(find_waits_with_pair(c10)["waits"], [1, 3, 4, 6, 7, 9])

    def test_344566m_exact_draw_changes_and_compatibility(self) -> None:
        an = analyze_compound_shape("344566m")
        self.assertEqual(an["shape_code"], "344566m")
        self.assertEqual(an["tile_count"], 6)

        by_draw = {r["draw"]: r for r in an["draw_rows"]}
        # 2m引き -> 打6mで2面子完成（234+456）
        self.assertIn(2, by_draw)
        self.assertEqual(by_draw[2]["best_has_head"]["discard"], 6)
        self.assertEqual(by_draw[2]["best_has_head"]["kind"], "mentsu_complete")

        # 3m引き -> 維持で 2m・5m 待ち（両面）
        self.assertIn(3, by_draw)
        self.assertEqual(by_draw[3]["keep"]["waits"], [2, 5])

        # 5m引き -> 打3mで一盃口2面子完成（445566）、維持で 3m・6m 待ち
        self.assertIn(5, by_draw)
        self.assertEqual(by_draw[5]["best_has_head"]["discard"], 3)
        self.assertIn("一盃口", by_draw[5]["best_has_head"]["yaku"])
        self.assertEqual(by_draw[5]["keep"]["waits"], [3, 6])

        # 6m引き -> 打4mで2面子完成（345+666）、維持で 2m・4m・5m 3面張
        self.assertIn(6, by_draw)
        self.assertEqual(by_draw[6]["best_has_head"]["discard"], 4)
        self.assertEqual(by_draw[6]["best_has_head"]["kind"], "mentsu_complete")
        self.assertEqual(by_draw[6]["keep"]["waits"], [2, 4, 5])
        self.assertEqual(by_draw[6]["best_headless"]["action"], "keep")

        # 面子完成ツモは 2, 5, 6 の3種9枚
        mc_nums = [d["num"] for d in an["ukeire_summary"]["mentsu_complete_draws"]]
        self.assertEqual(mc_nums, [2, 5, 6])
        self.assertEqual(an["ukeire_summary"]["mentsu_complete_tiles"], 9)

        # スリム化：打4で34566（1面子+雀頭）、打6で34456（両面2面子待ち）
        slim_map = {s["discard"]: s for s in an["slim_discards"]}
        self.assertEqual(slim_map[4]["after_code"], "34566m")
        self.assertEqual(slim_map[6]["after_code"], "34456m")

    def test_all_catalog_items_analyze_cleanly(self) -> None:
        self.assertEqual(len(COMPOUND_SHAPE_CATALOG), 36)
        for item in COMPOUND_SHAPE_CATALOG:
            an = analyze_compound_shape(f"{item['digits']}m")
            self.assertEqual(an["digits"], item["digits"])
            self.assertEqual(len(an["compatibility"]), 4)

    def test_all_quiz_modes_and_types_generation_and_scoring(self) -> None:
        for qt in ("all", "ukeire", "draw_action", "waits"):
            for lf in ("all", "len4", "len5", "len6", "len7", "len8_10"):
                q = generate_compound_quiz(mode="draw_drill", quiz_type=qt, length_filter=lf, seed=101)
                self.assertEqual(q["mode"], "draw_drill")
                if q["input_kind"] == "multi_tile":
                    res_wrong = evaluate_compound_quiz_answer(q["quiz_id"], selected_nums=[])
                    self.assertIsNotNone(res_wrong)
                    self.assertFalse(res_wrong["is_correct"])
                    res_ok = evaluate_compound_quiz_answer(q["quiz_id"], selected_nums=res_wrong["correct_nums"])
                    self.assertTrue(res_ok["is_correct"])
                else:
                    res = evaluate_compound_quiz_answer(q["quiz_id"], selected_choice_id=q["options"][0]["choice_id"])
                    self.assertIsNotNone(res)
                    self.assertEqual(res["status"], "ok")

        for qt in ("all", "compat_slim", "compat_compare"):
            for seed in range(10):
                q = generate_compound_quiz(mode="compat_drill", quiz_type=qt, length_filter="all", seed=200 + seed)
                self.assertEqual(q["mode"], "compat_drill")
                res = evaluate_compound_quiz_answer(q["quiz_id"], selected_choice_id=q["options"][0]["choice_id"])
                self.assertIsNotNone(res)
                self.assertTrue(res["explanation"])

    def test_fastapi_and_web_bridge_roundtrip(self) -> None:
        client = TestClient(app)

        rc = client.get("/api/compound/catalog?category=len6")
        self.assertEqual(rc.status_code, 200)
        self.assertEqual(len(rc.json()["items"]), 8)

        ra = client.get("/api/compound/analyze?shape=344566m")
        self.assertEqual(ra.status_code, 200)
        self.assertEqual(ra.json()["shape_code"], "344566m")

        rbad = client.get("/api/compound/analyze?shape=11111m")
        self.assertEqual(rbad.status_code, 400)

        rq = client.get("/api/compound/quiz/new?mode=draw_drill&quiz_type=waits&length=len7")
        self.assertEqual(rq.status_code, 200)
        q = rq.json()
        rs = client.post(
            "/api/compound/quiz/submit",
            json={"quiz_id": q["quiz_id"], "selected_nums": [1, 4, 7]},
        )
        self.assertEqual(rs.status_code, 200)
        self.assertEqual(rs.json()["status"], "ok")

        # Pyodide web_bridge 往復
        wa = json.loads(handle_api_request("GET", "/api/compound/analyze?shape=344566p", None))
        self.assertEqual(wa["status"], 200)
        self.assertEqual(json.loads(wa["body"])["shape_code"], "344566p")

        wq = json.loads(
            handle_api_request("GET", "/api/compound/quiz/new?mode=compat_drill&quiz_type=compat_slim&length=len6", None)
        )
        self.assertEqual(wq["status"], 200)
        wq_body = json.loads(wq["body"])
        ws = json.loads(
            handle_api_request(
                "POST",
                "/api/compound/quiz/submit",
                json.dumps({"quiz_id": wq_body["quiz_id"], "selected_choice_id": wq_body["options"][0]["choice_id"]}),
            )
        )
        self.assertEqual(ws["status"], 200)
        self.assertEqual(json.loads(ws["body"])["status"], "ok")


if __name__ == "__main__":
    unittest.main()
