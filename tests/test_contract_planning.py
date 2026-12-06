import unittest

from scripts.agents.research import contract_replay
from scripts.agents.research.contract_model import parse_contract
from scripts.agents.research.contract_search import search
from tests.test_contract_replay import contract, event


class ContractPlanningTests(unittest.TestCase):
    def test_projection_preserves_a_negative_guard_until_last_read(self):
        model = parse_contract(contract(
            event("raise_flag", add=["flag"]), event("clear_flag", remove=["flag"]),
            event("review", after=["raise_flag", "clear_flag"], forbids=["flag"], add=["accepted"]),
        ))
        result = search(model, strategy="projected")
        self.assertEqual(result["status"], "guaranteed")
        self.assertEqual(result["witnesses"]["pass"], ["raise_flag", "clear_flag", "review"])

    def test_projection_forgets_terminal_irrelevant_facts_and_keeps_real_witness(self):
        events = [event(f"write_{index}", add=["flag"]) if index % 2 else
                  event(f"write_{index}", remove=["flag"]) for index in range(7)]
        model = parse_contract(contract(*events, initial=["accepted"]))
        self.assertEqual(search(model, strategy="selective", budget=128)["status"], "inconclusive")
        result = search(model, strategy="projected", budget=128)
        self.assertEqual((result["status"], result["explored"]), ("guaranteed", 128))
        self.assertEqual(set(result["witnesses"]["pass"]), {step["id"] for step in events})

    def test_cost_can_be_zero_and_after_is_a_real_prerequisite(self):
        workload = contract(
            event("fallback", add=["accepted"], cost=7),
            event("inspect", cost=0, add=["ready"]),
            event("publish", after=["inspect"], requires=["ready"], add=["accepted"], cost=3),
            event("irrelevant", cost=4),
        )
        for strategy in ("uniform", "heuristic"):
            with self.subTest(strategy=strategy):
                result = contract_replay.plan_workload(workload, strategy=strategy)
                self.assertEqual((result["status"], result["cost"], result["plan"]),
                                 ("optimal", 3, ["inspect", "publish"]))

    def test_relaxed_reachability_does_not_ignore_concrete_deletes(self):
        workload = contract(
            event("compile", remove=["source"], add=["built"], cost=0),
            event("verify", requires=["source", "built"], add=["accepted"], cost=1),
            initial=["source"],
        )
        self.assertEqual(contract_replay.plan_workload(workload)["status"], "unreachable")
        self.assertEqual(contract_replay.plan_workload(workload, strategy="uniform", budget=1)["status"],
                         "inconclusive")

    def test_a_plan_is_only_an_optimum_after_the_goal_is_popped(self):
        workload = contract(event("direct", add=["accepted"], cost=1))
        self.assertEqual(contract_replay.plan_workload(workload, budget=1),
                         {"status": "inconclusive", "explored": 1, "cost": None, "plan": None})
        self.assertEqual(contract_replay.plan_workload(workload, budget=2)["status"], "optimal")

    def test_cost_validation_rejects_booleans_negative_float_and_missing(self):
        for changes in ({"cost": True}, {"cost": -1}, {"cost": 1.0}, {}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                contract_replay.plan_workload(contract(event("invalid", **changes)))
