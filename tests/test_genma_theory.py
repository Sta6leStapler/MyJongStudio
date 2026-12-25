"""『現代麻雀技術論』比較クイズ＆優先度早見表の単体・統合テスト"""

import json
import unittest

from fastapi.testclient import TestClient

from app import app
from backend.genma_theory import (
    BETAORI_SAFETY_TABLE,
    ISOLATED_PRIORITY_TABLE,
    PUSH_FOLD_MATRICES,
    evaluate_genma_quiz_answer,
    generate_genma_quiz,
    get_all_reference_tables,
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

        # Pyodide web_bridge 往復
        wt = json.loads(handle_api_request("GET", "/api/genma/tables", None))
        self.assertEqual(wt["status"], 200)
        wq = json.loads(handle_api_request("GET", "/api/genma/quiz/new?category=betaori&choices=2", None))
        self.assertEqual(wq["status"], 200)
        wq_body = json.loads(wq["body"])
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
