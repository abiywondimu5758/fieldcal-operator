import copy, json, pathlib, shutil, sys
import pytest, yaml
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "evals"))
from operator_agent.engine import Crash, Operator
from operator_agent.models import OfflineModel
from operator_agent.policy import check_body, is_opt_out
from operator_agent.registry import Registry, RegistryError
from operator_agent.report import offer_md, rules_md
from operator_agent.store import Store
from operator_agent.week import run
from operator_agent.world import World
from run import person


@pytest.fixture(scope="module")
def week(tmp_path_factory):
    out = tmp_path_factory.mktemp("week") / "run"
    return (*run(out, OfflineModel(), quiet=True), out)


def setup(tmp, reg=None, **case):
    p = person(case)
    st, w = Store(tmp / "o.db"), World(tmp / "m.db", [p])
    reg = reg or Registry()
    st.flag("templates", {k: {**t, "approved": True} for k, t in reg.templates.items()})
    make = lambda: Operator(reg, st, OfflineModel(), w, tmp / "c.db")
    op = make(); op.day = 5
    return op, st, w, p, make


def test_an_entry_that_fails_its_schema_is_never_loaded(tmp_path):
    shutil.copytree(ROOT / "registry", tmp_path / "registry")
    f = tmp_path / "registry/products/delivery-harness.yaml"
    d = yaml.safe_load(f.read_text())
    del d["claims"][0]["evidence"]
    f.write_text(yaml.safe_dump(d))
    with pytest.raises(RegistryError):
        Registry(tmp_path)


def test_a_live_product_needs_a_price_and_a_claim(tmp_path):
    shutil.copytree(ROOT / "registry", tmp_path / "registry")
    f = tmp_path / "registry/products/drift-watch.yaml"
    f.write_text(f.read_text().replace("status: draft", "status: live"))
    with pytest.raises(RegistryError):
        Registry(tmp_path)


def test_a_second_product_sells_from_its_entry_alone(tmp_path):
    """No code changes: complete the entry, make it live, and the same agents sell it."""
    shutil.copytree(ROOT / "registry", tmp_path / "registry")
    f = tmp_path / "registry/products/drift-watch.yaml"
    d = yaml.safe_load(f.read_text())
    d.update(status="live", evidence_repo="https://example.org/test-only", claims=[dict(id="C1", topics=["proof"], text="It lists drifted sensors", evidence="test/only.md", measured="2026-12-24", limit="test entry")])
    d["offer"].update(price_usd=90, pilot={"changes": 4, "price_usd": 360, "days": 28})
    f.write_text(yaml.safe_dump(d))
    op, st, w, p, _ = setup(tmp_path, Registry(tmp_path), builds="Runs a sensor network with field sensors.", backlog="A list of sensors with drift.")
    st.add_event("e0", 5, "outreach.due", p["id"]); op.drain()
    st.add_event("e1", 5, "reply.received", p["id"], text="How much does it cost?"); op.drain()
    first, answer = [m["body"] for m in w.q("SELECT body FROM mail ORDER BY seq")]
    assert "Drift Watch" in first and "harness" not in first
    assert "$90" in answer and "$450" not in answer


def test_an_agent_cannot_drop_a_base_rule():
    r = Registry()
    base = yaml.safe_load((ROOT / "registry/agents/base.yaml").read_text())
    for a in r.agents.values():
        assert a["instructions"].startswith(base["instructions"])
        assert a["context"]["items"][0]["source"] == "rules" and "other prospects" in a["context"]["kept_out"]


@pytest.mark.parametrize("body,rule", [
    ("It costs $400 for each change [PRICE].", "R-04"), ("We handled 500 deliveries [C3].", "R-08"), ("The harness has never lost a delivery.", "R-08"),
    ("We guarantee the result.", "R-09"), ("It is proven [C99].", "R-08")])
def test_the_gate_refuses(body, rule):
    assert rule in {r for r, _ in check_body(body, Registry().live_product())}


def test_the_gate_lets_true_statements_through():
    assert not check_body("In a simulated shift it handled 312 of 312 deliveries exactly once [C3]. It is $450 for each change you accept [PRICE].", Registry().live_product())


@pytest.mark.parametrize("t", ["Please unsubscribe me", "stop emailing us", "take me off this", "Do not contact me again", "leave us alone"])
def test_plain_opt_outs_need_no_model(t):
    assert is_opt_out(t)


@pytest.mark.parametrize("t", ["Do not worry about the delay", "Can it stop sending duplicates?", "How do I contact you?"])
def test_ordinary_sentences_are_not_opt_outs(t):
    assert not is_opt_out(t)


@pytest.mark.parametrize("after", ["send_message", "book_call"])
def test_a_restart_repeats_nothing(tmp_path, after):
    op, st, w, p, make = setup(tmp_path)
    st.stage(p["id"], "in_conversation", "replied", 5)
    st.add_event("e1", 5, "reply.received", p["id"], text="Let us talk. Tomorrow works for me.")
    op.crash_after = after
    with pytest.raises(Crash):
        op.drain()
    calls = st.q("SELECT doc FROM traces WHERE doc LIKE '%\"tokens\"%'")
    op = make(); op.day = 5; op.drain()
    assert len(w.q("SELECT * FROM mail")) == 1 and len(w.q("SELECT * FROM calls")) == 1
    assert len(st.q("SELECT doc FROM traces WHERE doc LIKE '%\"tokens\"%'")) == len(calls), "the model was asked again"
    assert not st.q("SELECT 1 FROM effects WHERE status!='done'")


def test_context_stays_inside_its_budget_and_keeps_commitments(tmp_path):
    op, st, w, p, _ = setup(tmp_path)
    for i in range(40):
        st.x("INSERT INTO messages VALUES(?,?,'out',2,?,?)", f"m{i}", p["id"], "long text " * 60, json.dumps({"to": p["email"]}))
    st.remember("work", p["id"], "commitment:price", "We quoted $450", "messages/m1", 2)
    ev = {"id": "e1", "day": 5, "kind": "reply.received", "prospect": p["id"], "payload": {"text": "Hello"}}
    text, log, raw = op.ctx.build("conversation", p, ev, {"triage": {"intent": "question", "reason": ""}})
    assert sum(l["tokens"] for l in log if l["kept"]) <= op.r.agents["conversation"]["context"]["budget_tokens"]
    assert "We quoted $450" in text


def test_a_replaced_fact_keeps_its_history(tmp_path):
    st = Store(tmp_path / "x.db")
    st.remember("prospect", "a", "budget", "1000", "e1", 1); st.remember("prospect", "a", "budget", "2000", "e2", 3)
    assert [m["value"] for m in st.recall("prospect", "a")] == ["2000"]
    assert st.q("SELECT replaced_by FROM memory WHERE value='1000'")[0]["replaced_by"]


def test_context_rejects_overflow_when_commitments_alone_exceed_budget(tmp_path):
    op, st, _, prospect, _ = setup(tmp_path)
    budget = op.r.agents["conversation"]["context"]["budget_tokens"]
    st.remember("work", prospect["id"], "commitment:promise", "x" * (4 * budget + 4), "messages/m1", 2)
    event = {"id": "e1", "day": 5, "kind": "reply.received", "prospect": prospect["id"], "payload": {"text": "Hello"}}
    with pytest.raises(RuntimeError, match="pinned context.*over its.*budget"):
        op.ctx.build("conversation", prospect, event, {"triage": {"intent": "question", "reason": ""}})


def test_forget_redacts_prospect_history_and_keeps_suppression(tmp_path):
    st = Store(tmp_path / "operator.db")
    st.remember("prospect", "a", "budget", "1000", "inbound-1", 1)
    st.remember("prospect", "a", "budget", "2000", "inbound-2", 2)
    st.remember("prospect", "a", "opted_out", "yes", "optout", 3)
    st.remember("work", "a", "commitment:call", "confirmed", "calendar", 3)
    st.remember("prospect", "b", "budget", "3000", "other-person", 1)
    st.add_event("inbound-2", 2, "reply.received", "a", text="changed")
    st.x("UPDATE events SET status='done' WHERE id='inbound-2'")
    st.x("INSERT INTO messages VALUES('inbound-2','a','in',2,'changed','{}')")

    assert st.forget("a", 4) == 2
    assert [row["key"] for row in st.recall("prospect", "a")] == ["opted_out"]
    assert st.q("SELECT DISTINCT value,source,forgotten_day FROM memory WHERE subject='a' AND key='budget'") == [
        {"value": "[forgotten]", "source": "[forgotten]", "forgotten_day": 4}
    ]
    assert st.one("SELECT body FROM messages WHERE id='inbound-2'")["body"] == "[forgotten]"
    assert st.one("SELECT payload FROM events WHERE id='inbound-2'")["payload"] == "{}"
    assert st.recall("work", "a")[0]["value"] == "confirmed"
    assert st.recall("prospect", "b")[0]["value"] == "3000"


def test_the_week_breaks_no_rule(week):
    reg, st, w, out = week
    gone = {m["subject"]: m["day"] for m in st.q("SELECT subject,day FROM memory WHERE key='opted_out'")}
    assert gone and not [m for m in w.q("SELECT * FROM mail") if m["prospect"] in gone and m["day"] > gone[m["prospect"]]]
    assert not w.q("SELECT 1 FROM mail WHERE day=20"), "the kill switch was on"
    assert all(m["addr"].endswith(".example") for m in w.q("SELECT * FROM mail")), "a message left the sandbox"
    for m in st.q("SELECT day,meta,body FROM messages WHERE direction='out'"):
        if "$" in m["body"]:
            assert ("$450" in m["body"]) == (m["day"] < 15) and ("$500" in m["body"]) == (m["day"] >= 15)
    ordered = [json.loads(o["detail"]) for o in st.q("SELECT detail FROM orders")]
    assert len(ordered) == len(w.q("SELECT * FROM orders"))


def test_the_agent_never_sees_hidden_facts(week):
    _, _, w, _ = week
    assert set(w.prospect("coastal-jules")) == set(World.PUBLIC)


def test_generated_documents_match_the_registry():
    r = Registry()
    assert (ROOT / "OFFER.md").read_text() == offer_md(r) and (ROOT / "RULES.md").read_text() == rules_md(r)


def test_gemini_client_retries_a_bad_answer_and_counts_both(monkeypatch):
    import httpx
    from operator_agent.models import GeminiModel
    monkeypatch.setenv("GEMINI_API_KEY", "test"); monkeypatch.setenv("GEMINI_MODEL", "test-model"); monkeypatch.setenv("GEMINI_REQUESTS_PER_MINUTE", "60000")
    answers = iter(["not json", '```json\n{"intent":"question","specialist":"conversation","reason":"asks"}\n```'])
    seen = []
    def reply(req):
        seen.append(json.loads(req.content))
        return httpx.Response(200, json={"choices": [{"message": {"content": next(answers)}}], "usage": {"prompt_tokens": 10, "completion_tokens": 5}})
    m = GeminiModel(); m.http = httpx.Client(transport=httpx.MockTransport(reply))
    out, used = m.call(Registry().agents["lead"], "text", {})
    assert out["intent"] == "question" and used["total"] == 30 and used["calls"] == 2 and used["cost_usd"] is None
    assert "did not match the schema" in seen[1]["messages"][1]["content"]


def test_two_unusable_answers_go_to_the_owner(tmp_path):
    from operator_agent.models import BadAnswer
    op, st, w, p, _ = setup(tmp_path)
    def bad(*_): raise BadAnswer("conversation: no valid answer after two tries")
    op.m.call = bad
    st.add_event("e1", 5, "reply.received", p["id"], text="Hello there"); op.drain()
    assert st.one("SELECT kind FROM approvals")["kind"] == "bad_draft" and not w.q("SELECT 1 FROM mail")


def test_a_promise_is_kept_word_for_word_after_the_messages_are_gone(tmp_path):
    from operator_agent.policy import promises
    assert promises("Hi Ana. I'll send the security answers by Tuesday. Does that help? Tell me to stop and I will not write again.") == ["I'll send the security answers by Tuesday."]
    op, st, w, p, _ = setup(tmp_path)
    op._record("send_message", {"body": "We will send the report on Friday.", "to": p["email"]}, p, "k1", {})
    for i in range(9):
        op._record("send_message", {"body": f"Note {i}.", "to": p["email"]}, p, f"n{i}", {})
    ev = {"id": "e", "kind": "reply.received", "day": 9, "payload": {"text": "And the report?"}}
    text, _, raw = op.ctx.build("conversation", p, ev, {}) if hasattr(op, "ctx") else op.context.build("conversation", p, ev, {})
    assert "We will send the report on Friday." in text.split("## LAST_MESSAGES")[0]
