"""Bounded minimum-cost planning over the same finite event transitions."""

import heapq
from itertools import count

from scripts.agents.automation.local_deterministic_tools import require_int

from .contract_model import MAX_EVENTS, parse_contract
from .contract_search import DEFAULT_BUDGET, compile_steps, fact_projection, successors, validate_budget

PLAN_STRATEGIES = ("uniform", "heuristic")
MAX_LABELS = 60_000


def _parse_workload(value):
    if not isinstance(value, dict) or not isinstance(value.get("events"), list):
        raise ValueError("expected a contract with a list of priced events")
    if len(value["events"]) > MAX_EVENTS:
        raise ValueError(f"events must contain at most {MAX_EVENTS} objects")
    events, costs = [], {}
    for event in value["events"]:
        if not isinstance(event, dict) or not isinstance(event.get("id"), str):
            raise ValueError("priced events require a string id")
        costs[event["id"]] = require_int(event.get("cost"), name="cost", min_val=0, max_val=10_000)
        events.append({key: field for key, field in event.items() if key != "cost"})
    return parse_contract({**value, "events": events}), costs


def _relaxed_bound(steps, costs, goals, done, facts):
    # Ignore remaining order constraints, negative guards and deletes, and use
    # max rather than sum so a shared producer is never charged twice.
    prices = dict.fromkeys(facts, 0)
    remaining = [(event, costs[event.id]) for event, bit, _ in steps if not done & bit]
    while True:
        changed = False
        for event, cost in remaining:
            if not event.requires <= prices.keys():
                continue
            price = cost + max((prices[fact] for fact in event.requires), default=0)
            for fact in event.add:
                if fact not in prices or price < prices[fact]:
                    prices[fact] = price
                    changed = True
        if not changed:
            break
    if not goals <= prices.keys():
        return None
    return max((prices[fact] for fact in goals), default=0)


def plan_workload(value, *, strategy="heuristic", budget=DEFAULT_BUDGET):
    validate_budget(budget)
    if strategy not in PLAN_STRATEGIES:
        raise ValueError("unknown planning strategy")
    contract, costs = _parse_workload(value)
    steps = compile_steps(contract)
    relevant = fact_projection(steps, contract.goals)

    def bound(done, facts):
        if strategy == "uniform":
            return 0
        return _relaxed_bound(steps, costs, contract.goals, done, facts)

    start = (0, contract.initial & relevant(0))
    initial_bound = bound(*start)
    if initial_bound is None:
        return {"status": "unreachable", "explored": 1, "cost": None, "plan": None}
    order = count()
    frontier = [(initial_bound, 0, next(order), start, ())]
    best = {start: 0}
    explored = 0
    while frontier:
        _, paid, _, state, trace = heapq.heappop(frontier)
        if best[state] != paid:
            continue
        if explored >= budget:
            return {"status": "inconclusive", "explored": explored, "cost": None, "plan": None}
        explored += 1
        if contract.goals <= state[1]:
            return {"status": "optimal", "explored": explored, "cost": paid, "plan": list(trace)}
        for name, done, facts in successors(steps, *state):
            child = (done, facts & relevant(done))
            cost = paid + costs[name]
            if child in best and best[child] <= cost:
                continue
            estimate = bound(*child)
            if estimate is None:
                continue
            if len(best) >= MAX_LABELS or len(frontier) >= MAX_LABELS:
                return {"status": "inconclusive", "explored": explored, "cost": None, "plan": None}
            best[child] = cost
            heapq.heappush(frontier, (cost + estimate, cost, next(order), child, (*trace, name)))
    return {"status": "unreachable", "explored": explored, "cost": None, "plan": None}
