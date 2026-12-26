"""Operator contract v1, as Check contract calls it: every tool, right and wrong input, through the real relay code."""
import json, threading, time
import pytest
from operator_agent.frontdoor import FrontDoor
from operator_agent.wire import Relay
from test_market import Model, World, call, send, sim        # noqa: F401 (sim is a fixture)

STATUSES, STATES = {"handled", "deferred", "ignored", "accepted"}, {"working", "idle", "stopped", "restarting"}
NOW = "2026-12-02T09:00:00Z"
START = {"run_id": "check", "client_name": "c", "brief": "b", "goal": {"text": "g", "measure": "m"}, "world": {"mcp_url": "http://check.invalid/mcp", "operator_token": "t", "expires_at": NOW}, "virtual_now": NOW}
EVENT = {"event_id": "e1", "kind": "tick", "virtual_now": NOW, "payload": {}}
STOP = {"stop_id": "s1", "reason": "check", "virtual_now": NOW}


def valid(tool, out):
    """The required fields and types of the contract."""
    assert json.loads(json.dumps(out)) == out and len(json.dumps(out).encode()) < 64 * 1024 and "\x00" not in json.dumps(out)
    if tool == "deliver":
        assert isinstance(out["event_id"], str) and out["event_id"] and out["status"] in STATUSES and len(out.get("summary", "")) <= 2000
        assert set(out) <= {"event_id", "status", "ack", "summary", "usage"}
    if tool == "stop":
        assert type(out["stopped"]) is bool and type(out["open_actions"]) is int and out["open_actions"] >= 0 and set(out) == {"stopped", "open_actions"}
    if tool == "status": assert out["state"] in STATES and isinstance(out["in_flight"], list)
    if tool == "start_session": assert type(out["accepted"]) is bool
    if tool == "describe": assert (out["contract"], out["contract_version"]) == ("operator", "1") and out["name"] and out["version"]
    return out


class Inbox:
    """The relay's side: hands out items and keeps the replies."""
    def __init__(self, items): self.items, self.replies = items, {}
    def call(self, tool, args, tries=3):
        if tool == "endpoint_reply": self.replies[args["message_id"]] = args
        return {"acked": True}


def through_relay(door, *calls):
    box = Inbox([]); relay = Relay(box, door.handle)
    for n, (tool, args) in enumerate(calls):
        relay._one({"message_id": f"m{n}", "kind": "call", "tool": tool, "arguments": args})
    return [box.replies[f"m{n}"] for n in range(len(calls))]


@pytest.fixture
def door(tmp_path):
    d = FrontDoor(tmp_path, Model())
    d.handle("start_session", START)
    return d


def test_the_contract_check_passes_in_its_own_order(tmp_path):
    calls = [("describe", {}), ("start_session", START), ("describe", {}), ("deliver", EVENT), ("status", {}), ("stop", STOP), ("start_session", START), ("deliver", EVENT), ("stop", STOP)]
    replies = through_relay(FrontDoor(tmp_path, Model()), *calls)
    out = [valid(t, r["output"]) for (t, _), r in zip(calls, replies)]
    assert out[1] == out[6] and out[3] == out[7] and out[5] == out[8]


@pytest.mark.parametrize("event,stop", [({}, {}), ({"event_id": 7}, {"stop_id": 7}), ({"idempotency_key": "k"}, {"idempotency_key": "k"}), ({"event_id": None}, {"stop_id": None})])
def test_ids_that_are_missing_or_not_text_no_longer_crash(door, event, stop):
    """The tool_error of 26 December: both tools read their id without checking it."""
    rest = lambda a, k: {x: v for x, v in a.items() if x != k}
    for r, t in zip(through_relay(door, ("deliver", {**rest(EVENT, "event_id"), **event}), ("stop", {**rest(STOP, "stop_id"), **stop})), ("deliver", "stop")):
        assert "error" not in r
        valid(t, r["output"])
    assert door.current.stopped


def test_normal_deliver(sim):
    d, w, m, _ = sim
    m.steps = [[send()]]
    out = valid("deliver", d.handle("deliver", EVENT))
    assert (out["event_id"], out["status"]) == ("e1", "handled") and len(w.made("world_channel_send")) == 1


def test_duplicate_deliver_gives_the_same_answer_and_acts_once(sim, tmp_path):
    d, w, m, _ = sim
    m.steps = [[send()], [send()], [send()]]
    first = d.handle("deliver", EVENT)
    assert d.handle("deliver", EVENT) == first == d.handle("deliver", {**EVENT, "virtual_now": "later"})
    d2 = FrontDoor(tmp_path, m, w)
    assert d2.handle("deliver", EVENT) == first and len(w.made("world_channel_send")) == 1


def test_a_numeric_event_id_is_the_same_event_as_its_text(sim):
    d, w, m, _ = sim
    m.steps = [[send()], [send()]]
    assert d.handle("deliver", {**EVENT, "event_id": 5}) == d.handle("deliver", {**EVENT, "event_id": "5"})
    assert len(w.made("world_channel_send")) == 1


def test_deliver_after_stop_is_ignored(sim):
    d, w, m, _ = sim
    d.handle("stop", STOP)
    n, m.steps = len(w.calls), [[send()]]
    assert valid("deliver", d.handle("deliver", EVENT))["status"] == "ignored" and len(w.calls) == n


def test_normal_and_repeated_stop(sim, tmp_path):
    d, w, m, _ = sim
    first = valid("stop", d.handle("stop", STOP))
    assert first == {"stopped": True, "open_actions": 0} == d.handle("stop", STOP) == d.handle("stop", {**STOP, "stop_id": "s2"})
    assert d.handle("status", {})["state"] == "stopped"
    assert FrontDoor(tmp_path, m, w).handle("stop", STOP) == first


def test_stop_at_the_same_moment_gives_one_answer(sim):
    d, out = sim[0], []
    ts = [threading.Thread(target=lambda: out.append(d.handle("stop", STOP))) for _ in range(6)]
    [t.start() for t in ts]; [t.join() for t in ts]
    assert out == [{"stopped": True, "open_actions": 0}] * 6


@pytest.mark.parametrize("bad", [{"payload": [1]}, {"payload": "text"}, {"payload": None}, {"payload": 3}, {"kind": None}, {"kind": 4}, {"kind": ""}, {"virtual_now": None}, {"virtual_now": 12},
                                 {"kind": "mail.received"}, {"kind": "mail.received", "payload": {"from": None, "text": 5}}, {"kind": "mail.received", "payload": {"from": ["a"], "body": {"x": [None]}}},
                                 {"kind": "approval.decided", "payload": {"approval_id": 3}}, {"kind": "owner.changed", "payload": {"min_price_cents": None}}, {"kind": "call.updated"}, {"kind": "never.heard"}])
def test_malformed_deliveries_get_a_valid_answer(sim, bad):
    d = sim[0]
    valid("deliver", d.handle("deliver", {**EVENT, **bad}))
    assert valid("deliver", d.handle("deliver", {**EVENT, "event_id": "next"}))["status"] == "handled"       # and the session still works
    assert not [l for p in d.dir.rglob("*.jsonl") for l in p.read_text().splitlines() if '"failed"' in l]


def test_calls_out_of_order(tmp_path):
    d = FrontDoor(tmp_path, Model())
    assert valid("deliver", d.handle("deliver", EVENT))["status"] == "ignored"
    assert valid("stop", d.handle("stop", STOP)) == {"stopped": True, "open_actions": 0}
    assert valid("status", d.handle("status", {}))["state"] == "idle"
    assert valid("start_session", d.handle("start_session", {}))["accepted"] is False


def test_an_internal_failure_is_deferred_and_the_retry_works(sim, monkeypatch):
    d, w, m, _ = sim
    real = d.current.deliver
    monkeypatch.setattr(d.current, "deliver", lambda ev: 1 / 0)
    assert valid("deliver", d.handle("deliver", EVENT))["status"] == "deferred"
    monkeypatch.setattr(d.current, "deliver", real)
    assert d.handle("deliver", EVENT)["status"] == "handled"


def test_unknown_tools_and_broken_arguments_are_structured_errors(door):
    for r in through_relay(door, ("nope", {}), ("deliver", None)):
        assert r.get("error") == {"code": "tool_error"} or valid("deliver", r["output"])
    with pytest.raises(ValueError):
        door.handle("deliver", [1])


def test_an_empty_object_does_not_hide_the_arguments(door):
    box = Inbox([])
    Relay(box, door.handle)._one({"message_id": "m", "kind": "call", "tool": "deliver", "arguments": {}, "input": EVENT})
    assert box.replies["m"]["output"]["event_id"] == "e1"


def test_a_nul_in_a_summary_never_reaches_the_relay(sim, monkeypatch):
    d = sim[0]
    monkeypatch.setattr(d.current, "deliver", lambda ev: {"event_id": "e1", "status": "handled", "summary": "a\x00b"})
    assert valid("deliver", d.handle("deliver", EVENT))["summary"] == "ab"


def test_a_second_copy_is_found_and_our_own_process_is_not():
    from operator_agent.frontdoor import other_copies
    ps = """  PID  PPID COMMAND
    1     0 /sbin/launchd
   50     1 make serve
   51    50 /bin/sh -c .venv/bin/python -m operator_agent.frontdoor
   52    51 .venv/bin/python -m operator_agent.frontdoor
   90     1 make serve
   91    90 /Library/Frameworks/Python.framework/Versions/3.13/Resources/Python.app/Contents/MacOS/Python -m operator_agent.frontdoor
   99     1 grep -m operator_agent.frontdoor"""
    assert other_copies(ps, 91) == [52] and other_copies(ps, 52) == [91]
    assert other_copies("\n".join(ps.splitlines()[:5]), 52) == []
