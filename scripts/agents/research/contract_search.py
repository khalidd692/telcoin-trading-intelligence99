"""Search concrete executions of a finite contract under a node budget."""

from functools import cache

from scripts.agents.automation.local_deterministic_tools import require_int

DEFAULT_BUDGET = 4096
MAX_BUDGET = 20000
STRATEGIES = ("exhaustive", "selective", "projected")


def validate_budget(budget):
    return require_int(budget, name="budget", min_val=1, max_val=MAX_BUDGET)


def compile_steps(contract):
    bits = {event.id: 1 << idx for idx, event in enumerate(contract.events)}
    return tuple(
        (event, bits[event.id], sum(bits[name] for name in event.after))
        for event in contract.events
    )


def successors(steps, done, facts):
    for event, bit, needed in steps:
        if done & bit or needed & ~done:
            continue
        if event.requires - facts or event.forbids & facts:
            continue
        yield event.id, done | bit, (facts - event.remove) | event.add


def fact_projection(steps, goals):
    @cache
    def relevant(done):
        facts = set(goals)
        for event, bit, _ in steps:
            if not done & bit:
                facts.update(event.requires | event.forbids)
        return frozenset(facts)

    return relevant


def search(contract, *, strategy="selective", budget=DEFAULT_BUDGET):
    validate_budget(budget)
    if strategy not in STRATEGIES:
        raise ValueError("unknown search strategy")
    steps = compile_steps(contract)
    relevant = fact_projection(steps, contract.goals) if strategy == "projected" else None
    all_done = (1 << len(steps)) - 1
    seen = set()
    witnesses = {}
    explored = 0

    def visit(done, facts, trace):
        nonlocal explored
        key = (done, facts & relevant(done) if relevant is not None else facts)
        if strategy != "exhaustive" and key in seen:
            return True
        if explored == budget:
            return False
        if strategy != "exhaustive":
            # Every transition adds an executed event. A matching state cannot
            # be an ancestor, and a previous sibling's subtree is complete.
            seen.add(key)
        explored += 1
        if done == all_done:
            outcome = "pass" if contract.goals <= facts else "fail"
            witnesses.setdefault(outcome, list(trace))
            return True
        for name, next_done, next_facts in successors(steps, done, facts):
            if not visit(next_done, next_facts, (*trace, name)):
                return False
            if len(witnesses) == 2:
                return True
        return True

    complete = visit(0, contract.initial, ())
    if not complete:
        status = "inconclusive"
    else:
        status = {
            frozenset(): "inconsistent",
            frozenset({"pass"}): "guaranteed",
            frozenset({"fail"}): "violated",
            frozenset({"pass", "fail"}): "ambiguous",
        }[frozenset(witnesses)]
    return {"status": status, "explored": explored, "witnesses": witnesses}
