"""『現代麻雀技術論』比較クイズ＆優先度早見表の単体・統合テスト"""

import json
import unittest

from fastapi.testclient import TestClient

from app import app
from backend.genma_theory import (
    BETAORI_SAFETY_TABLE,
    ISOLATED_CROSS_REFERENCE,
    ISOLATED_DETAILED_TABLES,
    ISOLATED_PRIORITY_TABLE,
    PUSH_FOLD_MATRICES,
    evaluate_genma_quiz_answer,
    generate_genma_quiz,
    get_all_reference_tables,
    get_isolated_cross_graph,
)
from backend.web_bridge import handle_api_request


class TestGenmaTheory(unittest.TestCase):
    def test_reference_tables_ordering_and_integrity(self) -> None:
        tables = get_all_reference_tables()
        iso = tables["isolated_table"]
        beta = tables["betaori_table"]
        pf = tables["push_fold_matrices"]

        self.assertEqual(len(iso), 12)
        self.assertEqual([r["order"] for r in iso], list(range(1, 13)))

        self.assertEqual(len(beta), 17)
        self.assertEqual([r["order"] for r in beta], list(range(1, 18)))
        # 放銃率目安が単調非減少であること
        dangers = [r["danger_mid"] for r in beta]
        self.assertEqual(dangers, sorted(dangers))

        for k in ("child_vs_child", "child_vs_dealer", "dealer_vs_child"):
            self.assertIn(k, pf)
            self.assertEqual(len(pf[k]["rows"]), 4)

        det = tables["isolated_detailed_tables"]
        expected_counts = {"19": 21, "28": 18, "37": 25}
        for gk, cnt in expected_counts.items():
            self.assertIn(gk, det)
            rows = det[gk]["rows"]
            self.assertEqual(len(rows), cnt)
            self.assertEqual([r["order"] for r in rows], list(range(1, cnt + 1)))
            for r in rows:
                if r["is_honor"]:
                    self.assertEqual(r["example_codes"], ["3z"])
                else:
                    self.assertGreaterEqual(r["target_pos"], 0)
                    self.assertLess(r["target_pos"], len(r["nums"]))
                    self.assertEqual(len(r["example_codes"]), len(r["nums"]))

        # Web版『現代麻雀技術論』の代表的な序列チェック
        ord19 = {r["shape_label"]: r["order"] for r in det["19"]["rows"]}
        self.assertLess(ord19["147"], ord19["14"])
        self.assertLess(ord19["146"], ord19["孤立客風牌"])
        self.assertLess(ord19["孤立客風牌"], ord19["145"])
        self.assertLess(ord19["124"], ord19["1"])
        self.assertLess(ord19["1"], ord19["134"])
        self.assertLess(ord19["134"], ord19["15"])
        self.assertLess(ord19["15"], ord19["2"])
        self.assertLess(ord19["2"], ord19["13468"])
        self.assertLess(ord19["13468"], ord19["1345"])

        ord28 = {r["shape_label"]: r["order"] for r in det["28"]["rows"]}
        self.assertLess(ord28["245"], ord28["257"])
        self.assertLess(ord28["25"], ord28["268"])
        self.assertLess(ord28["2"], ord28["2456"])
        self.assertLess(ord28["2456"], ord28["2234"])
        self.assertLess(ord28["2234"], ord28["26"])
        self.assertLess(ord28["26"], ord28["3"])

        ord37 = {r["shape_label"]: r["order"] for r in det["37"]["rows"]}
        self.assertLess(ord37["23578"], ord37["2"])
        self.assertLess(ord37["2"], ord37["356"])
        self.assertLess(ord37["336"], ord37["114"])
        self.assertLess(ord37["114"], ord37["36"])
        self.assertLess(ord37["3"], ord37["1234"])
        self.assertLess(ord37["1234"], ord37["37"])
        self.assertLess(ord37["3445"], ord37["2345"])
        self.assertLess(ord37["2345"], ord37["3456"])
        self.assertLess(ord37["1234567"], ord37["2345678"])

    def test_isolated_detailed_quiz_generation_and_scoring(self) -> None:
        saw_mirrored = False
        saw_non_mirrored = False
        for sg in ("all", "19", "28", "37"):
            for seed in range(25):
                q = generate_genma_quiz(
                    category="isolated_detailed",
                    choices=2 if seed % 2 == 0 else 3,
                    subgroup=sg,
                    seed=5000 + seed,
                )
                self.assertEqual(q["category"], "isolated_detailed")
                self.assertEqual(q["ref_tab"], "isolated_detailed")
                if sg != "all":
                    self.assertEqual(q["ref_subgroup"], sg)
                else:
                    self.assertIn(q["ref_subgroup"], ("19", "28", "37"))
                self.assertNotIn("correct_choice_id", q)
                self.assertIn(len(q["options"]), (2, 3))

                for opt in q["options"]:
                    self.assertTrue(opt["tiles"])
                    t_idx = opt["target_index"]
                    self.assertGreaterEqual(t_idx, 0)
                    self.assertLess(t_idx, len(opt["tiles"]))
                    self.assertEqual(opt["tile"]["code"], opt["tiles"][t_idx]["code"])

                res = evaluate_genma_quiz_answer(q["quiz_id"], q["options"][0]["choice_id"])
                self.assertIsNotNone(res)
                self.assertEqual(res["status"], "ok")
                self.assertEqual(res["ref_subgroup"], q["ref_subgroup"])
                correct_det = next(d for d in res["options_detail"] if d["is_correct"])
                min_ord = min(d["order"] for d in res["options_detail"])
                self.assertEqual(correct_det["order"], min_ord)
                self.assertTrue(res["explanation"])
                for d in res["options_detail"]:
                    digits = "".join(ch for ch in d["shape_code"] if ch.isdigit())
                    if digits and d["canonical_shape"].isdigit():
                        if digits != d["canonical_shape"]:
                            saw_mirrored = True
                        else:
                            saw_non_mirrored = True

        self.assertTrue(saw_mirrored)
        self.assertTrue(saw_non_mirrored)

    def test_difficulty_bounds_and_cross_group_dag(self) -> None:
        # 1. 同グループ難易度ごとの最大順位差制約を厳密検証
        expected_max = {
            ("normal", 2): 8,
            ("normal", 3): 12,
            ("close", 2): 3,
            ("close", 3): 5,
            ("adjacent", 2): 2,
            ("adjacent", 3): 3,
        }
        for (diff, ch), limit in expected_max.items():
            for sg in ("19", "28", "37"):
                for seed in range(15):
                    q = generate_genma_quiz(
                        category="isolated_detailed",
                        choices=ch,
                        subgroup=sg,
                        difficulty=diff,
                        seed=7000 + seed,
                    )
                    res = evaluate_genma_quiz_answer(q["quiz_id"], q["options"][0]["choice_id"])
                    orders = [d["order"] for d in res["options_detail"]]
                    self.assertLessEqual(max(orders) - min(orders), limit)

        # 2. グループ横断DAGの整合性（逆転ペアは厳密比較可・ほぼ同等/未確定ペアは比較不可）
        g = get_isolated_cross_graph()
        sl = g["strictly_less"]
        self.assertEqual(len(g["nodes"]), 61)
        self.assertEqual(g["nodes"]["iso28_10_2"]["group"], "28")
        self.assertEqual(g["nodes"]["iso28_10_2"]["order"], 10)
        self.assertEqual(g["nodes"]["iso37_11_3"]["group"], "37")
        self.assertEqual(g["nodes"]["iso37_11_3"]["order"], 11)
        self.assertIn("iso19_18_1346", sl["iso28_01_245"])   # 245 < 1346
        self.assertIn("iso28_05_258", sl["iso19_17_15"])     # 15 < 258
        self.assertIn("iso19_20_13468", sl["iso28_09_267"])  # 267 < 13468
        self.assertIn("iso19_21_1345", sl["iso37_01_23578"]) # 23578 < 1345
        self.assertIn("iso37_11_3", sl["iso28_17_26"])       # 26 < 3
        # 原典で「ほぼ同じ」／未確定ペアは誤って順序付けされていないこと
        self.assertNotIn("iso28_03_2457", sl["iso19_18_1346"])
        self.assertNotIn("iso19_18_1346", sl["iso28_03_2457"])
        self.assertNotIn("iso28_11_24579", sl["iso19_20_13468"])
        self.assertNotIn("iso19_20_13468", sl["iso28_11_24579"])
        self.assertNotIn("iso37_07_36", sl["iso28_15_2456"])
        self.assertNotIn("iso28_15_2456", sl["iso37_07_36"])

        # 3. グループ横断クイズ（2択・3択・全難易度）
        for diff in ("normal", "close", "adjacent"):
            for ch in (2, 3):
                for seed in range(15):
                    q = generate_genma_quiz(
                        category="isolated_detailed",
                        choices=ch,
                        subgroup="cross",
                        difficulty=diff,
                        seed=8000 + seed,
                    )
                    self.assertEqual(q["ref_subgroup"], "cross")
                    self.assertEqual(q["difficulty"], diff)
                    res = evaluate_genma_quiz_answer(q["quiz_id"], q["options"][0]["choice_id"])
                    self.assertIsNotNone(res)
                    # 最低2つの異なるグループが混在していること
                    grps = {d["source_group_label"] for d in res["options_detail"]}
                    self.assertGreaterEqual(len(grps), 2)
                    # 全選択肢がDAG上で厳密な全順序になっていること
                    ordered = sorted(res["options_detail"], key=lambda d: d["order"])
                    for i in range(len(ordered) - 1):
                        self.assertIn(ordered[i + 1]["ref_id"], sl[ordered[i]["ref_id"]])
                    self.assertTrue(ordered[0]["is_correct"])

    def test_isolated_quiz_generation_and_scoring(self) -> None:
        for seed in range(40):
            q = generate_genma_quiz(category="isolated", choices=2 if seed % 2 == 0 else 3, seed=1000 + seed)
            self.assertEqual(q["category"], "isolated")
            self.assertNotIn("correct_choice_id", q)
            self.assertIn(len(q["options"]), (2, 3))

            res = evaluate_genma_quiz_answer(q["quiz_id"], q["options"][0]["choice_id"])
            self.assertIsNotNone(res)
            self.assertEqual(res["status"], "ok")
            # 正解は order が最小（価値が最も低く先に切るべき牌）であること
            correct_det = next(d for d in res["options_detail"] if d["is_correct"])
            min_ord = min(d["order"] for d in res["options_detail"])
            self.assertEqual(correct_det["order"], min_ord)
            self.assertTrue(res["explanation"])

    def test_betaori_quiz_generation_and_scoring(self) -> None:
        for seed in range(40):
            q = generate_genma_quiz(category="betaori", choices=2 if seed % 2 == 0 else 3, seed=2000 + seed)
            self.assertEqual(q["category"], "betaori")
            res = evaluate_genma_quiz_answer(q["quiz_id"], q["options"][0]["choice_id"])
            self.assertIsNotNone(res)
            correct_det = next(d for d in res["options_detail"] if d["is_correct"])
            min_ord = min(d["order"] for d in res["options_detail"])
            self.assertEqual(correct_det["order"], min_ord)
            self.assertTrue(res["highlight_ref_ids"])

    def test_push_fold_quiz_generation_and_scoring(self) -> None:
        saw_direct = False
        saw_compare = False
        for seed in range(40):
            q = generate_genma_quiz(category="push_fold", seed=3000 + seed)
            self.assertEqual(q["category"], "push_fold")
            self.assertEqual(len(q["options"]), 2)
            if q["options"][0]["choice_id"] == "push":
                saw_direct = True
            else:
                saw_compare = True
            res = evaluate_genma_quiz_answer(q["quiz_id"], q["options"][0]["choice_id"])
            self.assertIsNotNone(res)
            self.assertTrue(res["explanation"])
            self.assertTrue(res["highlight_ref_ids"])
        self.assertTrue(saw_direct)
        self.assertTrue(saw_compare)

    def test_fastapi_and_web_bridge_roundtrip(self) -> None:
        client = TestClient(app)
        rt = client.get("/api/genma/tables")
        self.assertEqual(rt.status_code, 200)
        self.assertEqual(len(rt.json()["betaori_table"]), 17)

        rq = client.get("/api/genma/quiz/new?category=mixed&choices=3")
        self.assertEqual(rq.status_code, 200)
        q = rq.json()
        rs = client.post(
            "/api/genma/quiz/submit",
            json={"quiz_id": q["quiz_id"], "selected_choice_id": q["options"][0]["choice_id"]},
        )
        self.assertEqual(rs.status_code, 200)
        self.assertEqual(rs.json()["status"], "ok")

        # 周辺牌あり孤立牌クイズ（FastAPI + 不正サブグループ検証）
        rd = client.get("/api/genma/quiz/new?category=isolated_detailed&choices=3&subgroup=19")
        self.assertEqual(rd.status_code, 200)
        qd = rd.json()
        self.assertEqual(qd["category"], "isolated_detailed")
        self.assertEqual(qd["ref_subgroup"], "19")
        self.assertEqual(len(qd["options"]), 3)
        rds = client.post(
            "/api/genma/quiz/submit",
            json={"quiz_id": qd["quiz_id"], "selected_choice_id": qd["options"][0]["choice_id"]},
        )
        self.assertEqual(rds.status_code, 200)
        self.assertEqual(rds.json()["ref_subgroup"], "19")

        rbad = client.get("/api/genma/quiz/new?category=isolated_detailed&subgroup=99")
        self.assertEqual(rbad.status_code, 400)

        rcross = client.get("/api/genma/quiz/new?category=isolated_detailed&choices=2&subgroup=cross&difficulty=adjacent")
        self.assertEqual(rcross.status_code, 200)
        qcross = rcross.json()
        self.assertEqual(qcross["ref_subgroup"], "cross")
        self.assertEqual(qcross["difficulty"], "adjacent")

        rbad_diff = client.get("/api/genma/quiz/new?category=isolated_detailed&difficulty=godmode")
        self.assertEqual(rbad_diff.status_code, 400)

        # Pyodide web_bridge 往復
        wt = json.loads(handle_api_request("GET", "/api/genma/tables", None))
        self.assertEqual(wt["status"], 200)
        wt_body = json.loads(wt["body"])
        self.assertEqual(len(wt_body["isolated_detailed_tables"]["19"]["rows"]), 21)
        self.assertEqual(len(wt_body["isolated_cross_reference"]["bands"]), 5)
        wq = json.loads(
            handle_api_request(
                "GET",
                "/api/genma/quiz/new?category=isolated_detailed&choices=3&subgroup=cross&difficulty=close",
                None,
            )
        )
        self.assertEqual(wq["status"], 200)
        wq_body = json.loads(wq["body"])
        self.assertEqual(wq_body["ref_subgroup"], "cross")
        self.assertEqual(wq_body["difficulty"], "close")
        ws = json.loads(
            handle_api_request(
                "POST",
                "/api/genma/quiz/submit",
                json.dumps({"quiz_id": wq_body["quiz_id"], "selected_choice_id": wq_body["options"][0]["choice_id"]}),
            )
        )
        self.assertEqual(ws["status"], 200)
        self.assertEqual(json.loads(ws["body"])["status"], "ok")


if __name__ == "__main__":
    unittest.main()
