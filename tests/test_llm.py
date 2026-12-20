from types import SimpleNamespace

import pytest

from text2sql.llm import DEFAULT_MODEL, LLMError, ScriptedLLM


def test_scripted_llm_replays_in_order_and_records_calls():
    llm = ScriptedLLM(["one", "two"])
    assert llm.complete("sys", [{"role": "user", "content": "q"}]) == "one"
    assert llm.complete("sys", [{"role": "user", "content": "q"}]) == "two"
    assert len(llm.calls) == 2
    with pytest.raises(LLMError):
        llm.complete("sys", [])


def test_scripted_llm_accepts_a_function():
    llm = ScriptedLLM(lambda system, messages: messages[-1]["content"].upper())
    assert llm.complete("sys", [{"role": "user", "content": "hello"}]) == "HELLO"


class FakeMessages:
    """Stands in for ``client.messages`` / ``client.beta.messages``."""

    def __init__(self, response):
        self.response = response
        self.requests = []

    def create(self, **request):
        self.requests.append(request)
        return self.response


def _fake_client(stop_reason="end_turn", blocks=None):
    if blocks is None:
        blocks = [
            SimpleNamespace(type="thinking", thinking=""),
            SimpleNamespace(type="text", text="```sql\nSELECT 1\n```"),
        ]
    response = SimpleNamespace(stop_reason=stop_reason, content=blocks)
    plain, beta = FakeMessages(response), FakeMessages(response)
    client = SimpleNamespace(messages=plain, beta=SimpleNamespace(messages=beta))
    return client, plain, beta


@pytest.fixture
def anthropic_llm(monkeypatch):
    pytest.importorskip("anthropic")
    for name in ("TEXT2SQL_MODEL", "TEXT2SQL_EFFORT", "TEXT2SQL_REFUSAL_FALLBACK"):
        monkeypatch.delenv(name, raising=False)
    from text2sql.llm import AnthropicLLM

    return AnthropicLLM


def test_anthropic_request_shape_with_refusal_fallback(anthropic_llm):
    client, plain, beta = _fake_client()
    llm = anthropic_llm(client=client)
    messages = [{"role": "user", "content": "How many customers?"}]

    assert llm.complete("the system prompt", messages) == "```sql\nSELECT 1\n```"
    assert plain.requests == []
    (request,) = beta.requests
    assert request["model"] == DEFAULT_MODEL
    assert request["system"] == "the system prompt"
    assert request["messages"] == messages
    assert request["output_config"] == {"effort": "medium"}
    assert request["fallbacks"] == "default"
    assert request["betas"] == ["server-side-fallback-2026-07-01"]


def test_anthropic_plain_request_when_fallback_is_off(anthropic_llm, monkeypatch):
    monkeypatch.setenv("TEXT2SQL_REFUSAL_FALLBACK", "0")
    monkeypatch.setenv("TEXT2SQL_MODEL", "some-other-model")
    client, plain, beta = _fake_client()

    anthropic_llm(client=client).complete("sys", [{"role": "user", "content": "q"}])

    assert beta.requests == []
    (request,) = plain.requests
    assert request["model"] == "some-other-model"
    assert "fallbacks" not in request and "betas" not in request


@pytest.mark.parametrize(
    ("stop_reason", "blocks", "message"),
    [
        ("refusal", [], "declined"),
        ("max_tokens", [SimpleNamespace(type="text", text="SELECT")], "cut off"),
        ("end_turn", [SimpleNamespace(type="thinking", thinking="")], "no text"),
    ],
)
def test_anthropic_unusable_replies_raise(anthropic_llm, stop_reason, blocks, message):
    client, _, _ = _fake_client(stop_reason, blocks)
    with pytest.raises(LLMError, match=message):
        anthropic_llm(client=client).complete("sys", [{"role": "user", "content": "q"}])
