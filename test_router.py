import unittest
from urllib.error import HTTPError

from evaluate_router import TASKS, evaluate, simulate
from router import answer_question


class RouterTests(unittest.TestCase):
    def test_transient_answer_error_uses_alternate_model(self):
        calls = []

        def provider(model, instructions, conversation):
            calls.append(model)
            if model == "router":
                return "cheap"
            if model == "small":
                raise HTTPError("https://example.invalid", 429, "Rate limit", {}, None)
            return "Recovered answer"

        history = []
        result = answer_question("Explain AI", history, provider, "router",
                                 {"cheap": "small", "great": "large"})
        self.assertEqual(calls, ["router", "small", "large"])
        self.assertEqual(result, ("great", "large", "Recovered answer"))
        self.assertEqual(len(history), 2)

    def test_auth_error_is_not_retried_on_another_model(self):
        calls = []

        def provider(model, instructions, conversation):
            calls.append(model)
            if model == "router":
                return "cheap"
            raise HTTPError("https://example.invalid", 401, "Unauthorized", {}, None)

        with self.assertRaises(HTTPError):
            answer_question("Explain AI", [], provider, "router",
                            {"cheap": "small", "great": "large"})
        self.assertEqual(calls, ["router", "small"])

    def test_evaluation_counts_router_cost_for_every_auto_task(self):
        models = {"cheap": "demo-cheap", "great": "demo-great"}
        rates = {"demo-cheap": [0.1, 0.4], "demo-great": [2, 8]}
        summary, report = evaluate(simulate, "demo-cheap", models, rates)
        self.assertEqual(len(report["auto"]), len(TASKS))
        self.assertEqual([row["exact_passed"] for row in summary.values()], [8, 10, 10])
        self.assertEqual(summary["auto"]["manual_review_tasks"], 2)
        for row in report["auto"]:
            router, answer = row["attempts"]
            self.assertEqual([router["stage"], answer["stage"]], ["router", "answer"])
            self.assertAlmostEqual(router["cost_usd"], 0.0000098)
        self.assertEqual(summary["auto"]["known_total_cost_usd"], 0.0015036)

    def test_missing_token_usage_stays_unknown(self):
        models = {"cheap": "demo-cheap", "great": "demo-great"}
        rates = {"demo-cheap": [0.1, 0.4], "demo-great": [2, 8]}

        def provider(model, instructions, conversation, observe):
            return simulate(model, instructions, conversation, lambda model, usage: None)

        summary, _ = evaluate(provider, "demo-cheap", models, rates)
        self.assertIsNone(summary["auto"]["mean_total_cost_usd"])
        self.assertEqual(summary["auto"]["attempts_missing_cost"], 2 * len(TASKS))
