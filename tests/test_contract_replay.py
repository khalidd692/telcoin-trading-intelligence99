"""Public development tests. The independent acceptance reserve lives elsewhere."""

import json
from pathlib import Path
import subprocess
import sys
import unittest

from scripts.agents.research.contract_model import parse_contract
from scripts.agents.research.contract_replay import MAX_INPUT_BYTES, clarification
from scripts.agents.research.contract_search import search


def event(name, **changes):
    return {"id": name, "after": [], "requires": [], "forbids": [], "add": [], "remove": [], **changes}


def contract(*events, initial=(), goals=("accepted",)):
    return {"initial": list(initial), "events": list(events), "goals": list(goals)}


class ContractReplayTests(unittest.TestCase):
    def test_incomplete_prefix_has_no_outcome(self):
        value = parse_contract(contract(
            event("release", requires=["ready"], add=["accepted"]),
            event("reset", remove=["ready"]), initial=["ready"],
        ))
        self.assertEqual(search(value), {
            "status": "guaranteed", "explored": 4, "witnesses": {"pass": ["release", "reset"]},
        })

    def test_same_events_with_different_facts_are_distinct_states(self):
        value = parse_contract(contract(
            event("accept", add=["accepted"]), event("expire", remove=["accepted"]),
        ))
        result = search(value)
        self.assertEqual(result["status"], "ambiguous")
        self.assertEqual(result["witnesses"], {"pass": ["expire", "accept"], "fail": ["accept", "expire"]})
        self.assertEqual(search(value, budget=3)["status"], "inconclusive")

    def test_repeated_futures_save_budget_without_changing_the_answer(self):
        value = parse_contract(contract(*(event(f"ack{i}") for i in range(7)), initial=["accepted"]))
        self.assertEqual(search(value, strategy="exhaustive", budget=128)["status"], "inconclusive")
        result = search(value, budget=128)
        self.assertEqual((result["status"], result["explored"]), ("guaranteed", 128))

    def test_empty_and_impossible_contracts_are_distinct(self):
        self.assertEqual(search(parse_contract(contract()), budget=1)["status"], "violated")
        self.assertEqual(search(parse_contract(contract(goals=())), budget=1)["witnesses"], {"pass": []})
        impossible = contract(event("first", after=["second"]), event("second", after=["first"]))
        self.assertEqual(search(parse_contract(impossible), budget=1)["status"], "inconsistent")
        contradictory = contract(event("first", requires=["x"], forbids=["x"]))
        self.assertEqual(search(parse_contract(contradictory))["status"], "inconsistent")

    def test_clarification_only_after_both_answers_are_proven(self):
        value = parse_contract(contract(
            event("accept", add=["accepted"]), event("expire", remove=["accepted"]),
        ))
        early = clarification(value, budget=10)
        self.assertEqual(early["status"], "inconclusive")
        self.assertNotIn("question", early)
        self.assertLessEqual(early["explored"], 10)
        result = clarification(value, budget=11)
        self.assertEqual((result["status"], result["explored"]), ("clarify", 11))
        self.assertEqual([row["status"] for row in result["question"]], ["guaranteed", "violated"])

    def test_single_order_does_not_always_resolve_two_conflicts(self):
        value = parse_contract(contract(
            event("ack_a", add=["a"]), event("reset_a", remove=["a"]),
            event("ack_b", add=["b"]), event("reset_b", remove=["b"]), goals=["a", "b"],
        ))
        result = clarification(value)
        self.assertEqual(result["status"], "no_question_found")
        self.assertNotIn("question", result)

    def test_bad_schema_and_boolean_budget_are_rejected(self):
        for value in (
            contract(event("x", after=["unknown"])), contract(event("x"), event("x")),
            contract(event("x", add=["a"], remove=["a"])), contract(initial=[True]),
            contract(initial=["same", "same"]), contract(event("x", metadata=True)),
        ):
            with self.subTest(value=value), self.assertRaises(ValueError):
                parse_contract(value)
        with self.assertRaises(ValueError):
            search(parse_contract(contract()), budget=True)

    def test_cli_rejects_duplicate_fields_invalid_utf8_and_oversize_payload(self):
        for raw in (b'{"initial":[],"initial":[],"events":[],"goals":[]}', b"\xff", b" " * (MAX_INPUT_BYTES + 1)):
            with self.subTest(size=len(raw)):
                run = subprocess.run(
                    [sys.executable, "-B", "-m", "scripts.agents.research.contract_replay", "search"],
                    input=raw, capture_output=True, timeout=5, cwd=Path(__file__).resolve().parents[1],
                )
                self.assertEqual(run.returncode, 2)
                self.assertEqual(json.loads(run.stdout)["status"], "invalid")
