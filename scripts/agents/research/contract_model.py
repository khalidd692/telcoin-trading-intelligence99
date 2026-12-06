"""Finite contracts for replaying events whose relative order may be unknown."""

import re
from dataclasses import dataclass

MAX_EVENTS = 24
MAX_FACTS = 128
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,63}")
_EVENT_FIELDS = {"id", "after", "requires", "forbids", "add", "remove"}


@dataclass(frozen=True)
class Event:
    id: str
    after: frozenset[str]
    requires: frozenset[str]
    forbids: frozenset[str]
    add: frozenset[str]
    remove: frozenset[str]


@dataclass(frozen=True)
class Contract:
    initial: frozenset[str]
    events: tuple[Event, ...]
    goals: frozenset[str]


def _names(values, field):
    if not isinstance(values, list) or len(values) > MAX_FACTS:
        raise ValueError(f"{field} must be a list of at most {MAX_FACTS} names")
    if any(not isinstance(value, str) or not _NAME.fullmatch(value) for value in values):
        raise ValueError(f"{field} contains an invalid name")
    if len(set(values)) != len(values):
        raise ValueError(f"{field} contains a duplicate name")
    return frozenset(values)


def parse_contract(value):
    if not isinstance(value, dict) or set(value) != {"initial", "events", "goals"}:
        raise ValueError("contract fields must be initial, events and goals")
    initial = _names(value["initial"], "initial")
    goals = _names(value["goals"], "goals")
    raw_events = value["events"]
    if not isinstance(raw_events, list) or len(raw_events) > MAX_EVENTS:
        raise ValueError(f"events must be a list of at most {MAX_EVENTS} objects")
    events = []
    facts = set(initial | goals)
    for raw in raw_events:
        if not isinstance(raw, dict) or set(raw) != _EVENT_FIELDS:
            raise ValueError("event fields must be id, after, requires, forbids, add and remove")
        _names([raw["id"]], "event id")
        fields = {key: _names(raw[key], key) for key in sorted(_EVENT_FIELDS - {"id"})}
        event = Event(raw["id"], **fields)
        if event.add & event.remove:
            raise ValueError(f"event {event.id} both adds and removes a fact")
        facts.update(event.requires | event.forbids | event.add | event.remove)
        events.append(event)
    ids = {event.id for event in events}
    if len(ids) != len(events) or any(event.after - ids for event in events):
        raise ValueError("event identifiers must be unique and all dependencies must exist")
    if len(facts) > MAX_FACTS:
        raise ValueError(f"contract must contain at most {MAX_FACTS} distinct facts")
    return Contract(initial, tuple(sorted(events, key=lambda event: event.id)), goals)
