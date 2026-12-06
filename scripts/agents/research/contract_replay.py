"""CLI and bounded search for a decision-changing clarification."""

import argparse
import json
import sys
from dataclasses import replace
from itertools import combinations

from .contract_model import parse_contract
from .contract_plan import PLAN_STRATEGIES, plan_workload
from .contract_search import DEFAULT_BUDGET, STRATEGIES, search, validate_budget

MAX_INPUT_BYTES = 65536
MAX_RELATIONS = 8


def _ordered(contract, before, after):
    events = tuple(
        replace(event, after=event.after | {before}) if event.id == after else event
        for event in contract.events
    )
    return replace(contract, events=events)


def clarification(contract, *, budget=DEFAULT_BUDGET):
    validate_budget(budget)
    base = search(contract, budget=budget)
    result = {"status": "not_ambiguous", "explored": base["explored"], "base": base, "tested": []}
    if base["status"] == "inconclusive":
        result["status"] = "inconclusive"
    if base["status"] != "ambiguous":
        return result

    passing = base["witnesses"]["pass"]
    failing = {name: idx for idx, name in enumerate(base["witnesses"]["fail"])}
    relations = [
        (a, b) for a, b in combinations(passing, 2) if failing[a] > failing[b]
    ]
    probes = relations[:MAX_RELATIONS]
    incomplete = len(probes) < len(relations)
    for index, (a, b) in enumerate(probes):
        # Reserve budget for both directions and for later candidate questions.
        allowance = (budget - result["explored"]) // (2 * (len(probes) - index))
        if allowance < 1:
            incomplete = True
            break
        outcomes = []
        for before, after in ((a, b), (b, a)):
            outcome = search(_ordered(contract, before, after), budget=allowance)
            result["explored"] += outcome["explored"]
            outcomes.append({"before": before, "after": after, **outcome})
        result["tested"].append(outcomes)
        statuses = {outcome["status"] for outcome in outcomes}
        if statuses == {"guaranteed", "violated"}:
            result.update(status="clarify", question=outcomes)
            return result
        incomplete |= "inconclusive" in statuses
    result["status"] = "inconclusive" if incomplete else "no_question_found"
    return result


def _unique_fields(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("JSON object contains duplicate fields")
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    replay = commands.add_parser("search")
    replay.add_argument("--strategy", choices=STRATEGIES, default="selective")
    plan = commands.add_parser("plan")
    plan.add_argument("--strategy", choices=PLAN_STRATEGIES, default="heuristic")
    commands.add_parser("clarify")
    for command in commands.choices.values():
        command.add_argument("--budget", type=int, default=DEFAULT_BUDGET)
    args = parser.parse_args(argv)
    try:
        payload = sys.stdin.buffer.read(MAX_INPUT_BYTES + 1)
        if len(payload) > MAX_INPUT_BYTES:
            raise ValueError(f"input exceeds {MAX_INPUT_BYTES} bytes")
        value = json.loads(payload.decode("utf-8"), object_pairs_hook=_unique_fields)
        if args.command == "plan":
            result = plan_workload(value, strategy=args.strategy, budget=args.budget)
        elif args.command == "search":
            result = search(parse_contract(value), strategy=args.strategy, budget=args.budget)
        else:
            result = clarification(parse_contract(value), budget=args.budget)
    except (ValueError, RecursionError) as error:
        print(json.dumps({"status": "invalid", "error": str(error)}))
        return 2
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
