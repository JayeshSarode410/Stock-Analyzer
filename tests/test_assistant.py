"""The "Ask Claude" chat loop, driven by a fake Claude client (no network, no API key)."""
import json
from types import SimpleNamespace as NS

from app import assistant
from app.agents import llm
from app.db import store


class FakeStream:
    def __init__(self, events, final):
        self.events, self.final = events, final

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def __iter__(self):
        return iter(self.events)

    def get_final_message(self):
        return self.final


class FakeClient:
    def __init__(self, turns):
        self.turns, self.calls = list(turns), []
        self.messages = NS(stream=self._stream)

    def _stream(self, **kwargs):
        self.calls.append(kwargs)
        return self.turns.pop(0)


def usage():
    return NS(input_tokens=100, output_tokens=20, cache_read_input_tokens=50)


def test_tool_round_then_answer(monkeypatch):
    tool_use = NS(type="tool_use", id="tu_1", name="search_companies", input={"query": "tata consultancy"})
    turn1 = FakeStream([NS(type="text", text="Let me check."), NS(type="content_block_start", content_block=tool_use)],
                       NS(content=[NS(type="text", text="Let me check.", citations=None), tool_use], stop_reason="tool_use", usage=usage()))
    cite = NS(url="https://example.com/tcs", title="TCS results")
    turn2 = FakeStream([NS(type="text", text="**TCS** is NSE:TCS.")],
                       NS(content=[NS(type="text", text="**TCS** is NSE:TCS.", citations=[cite])], stop_reason="end_turn", usage=usage()))
    fake = FakeClient([turn1, turn2])
    monkeypatch.setattr(llm, "provider", lambda: "anthropic")
    monkeypatch.setattr(llm, "available", lambda: True)
    monkeypatch.setattr(llm, "_get_client", lambda: fake)
    monkeypatch.setattr(assistant.ident, "search", lambda q, m="ALL", limit=8: [{"company_id": "NSE:TCS", "name": "Tata Consultancy"}])

    events = [json.loads(chunk[6:]) for chunk in assistant.stream_chat("u1", "What is TCS's ticker?",
                                                                       context={"page": "home"}) if chunk.startswith("data: ")]
    types = [e["type"] for e in events]
    assert types[0] == "conversation" and types[-1] == "done"
    assert any(e["type"] == "status" and "Looking up" in e["message"] for e in events)
    text = "".join(e["text"] for e in events if e["type"] == "text")
    assert "Let me check." in text and "NSE:TCS" in text
    assert next(e for e in events if e["type"] == "sources")["items"][0]["url"] == "https://example.com/tcs"
    assert events[-1]["usage"]["input_tokens"] == 200

    # second request carried the tool result, and only the last block has a cache breakpoint
    second = fake.calls[1]["messages"]
    assert second[-1]["role"] == "user" and second[-1]["content"][0]["type"] == "tool_result"
    assert "NSE:TCS" in second[-1]["content"][0]["content"]
    marked = [b for m in second if isinstance(m["content"], list) for b in m["content"]
              if isinstance(b, dict) and "cache_control" in b]
    assert len(marked) == 1
    assert fake.calls[0]["system"][0]["cache_control"] == {"type": "ephemeral"}

    conv = store["assistant_conversations"].find_one({"_id": events[0]["conversation_id"]})
    assert [m["role"] for m in conv["messages"]] == ["user", "assistant"]
    assert conv["messages"][1]["content"].startswith("Let me check.")

    # a follow-up in the same conversation sends earlier turns as plain-text history
    fake2 = FakeClient([FakeStream([NS(type="text", text="Yes.")],
                                   NS(content=[NS(type="text", text="Yes.", citations=None)], stop_reason="end_turn", usage=usage()))])
    monkeypatch.setattr(llm, "_get_client", lambda: fake2)
    list(assistant.stream_chat("u1", "Sure?", conversation_id=conv["_id"]))
    sent = fake2.calls[0]["messages"]
    assert [m["role"] for m in sent] == ["user", "assistant", "user"]
    assert assistant.conversation(conv["_id"], "other-user") is None


def test_not_configured(monkeypatch):
    monkeypatch.setattr(llm, "available", lambda: False)
    out = list(assistant.stream_chat("u1", "hi"))
    assert len(out) == 1 and '"not_configured"' in out[0]


def test_bad_tool_input_is_reported_not_raised():
    content, is_err = assistant._run_tool("get_company_analysis", {"company": 7}, "u1")
    assert is_err and "invalid input" in content
    content, is_err = assistant._run_tool("nope", {}, "u1")
    assert is_err


def _ollama_setup(monkeypatch, chunks_per_round, tools=True):
    from app.agents import ollama_client

    rounds = list(chunks_per_round)
    sent = []

    def fake_stream(messages, tools_=None, think=None):
        sent.append({"messages": [dict(m) for m in messages], "tools": tools_})
        yield from rounds.pop(0)

    monkeypatch.setattr(llm, "provider", lambda: "ollama")
    monkeypatch.setattr(llm, "available", lambda: True)
    monkeypatch.setattr(llm, "model_name", lambda: "qwen3:8b" if tools else "gemma3:4b")
    monkeypatch.setattr(ollama_client, "supports_tools", lambda m: tools)
    monkeypatch.setattr(ollama_client, "chat_stream", fake_stream)
    return sent


def test_ollama_tool_calling(monkeypatch):
    sent = _ollama_setup(monkeypatch, [
        [{"message": {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": "search_companies", "arguments": {"query": "tcs"}}}]}},
         {"message": {"content": ""}, "done": True, "prompt_eval_count": 300, "eval_count": 10}],
        [{"message": {"content": "TCS is "}}, {"message": {"content": "NSE:TCS."}, "done": True, "prompt_eval_count": 400, "eval_count": 8}],
    ])
    monkeypatch.setattr(assistant.ident, "search", lambda q, m="ALL", limit=8: [{"company_id": "NSE:TCS", "ticker": "TCS", "name": "Tata Consultancy"}])
    events = [json.loads(c[6:]) for c in assistant.stream_chat("u2", "Ticker for TCS?") if c.startswith("data: ")]
    assert "".join(e["text"] for e in events if e["type"] == "text").strip() == "TCS is NSE:TCS."
    assert events[-1]["provider"] == "ollama" and events[-1]["usage"]["input_tokens"] == 700
    assert sent[0]["tools"][0]["type"] == "function"
    assert sent[1]["messages"][-1]["role"] == "tool" and "NSE:TCS" in sent[1]["messages"][-1]["content"]
    assert "running locally" in sent[0]["messages"][0]["content"] and "web search" not in sent[0]["messages"][0]["content"].lower()


def test_ollama_without_tools_gets_app_data(monkeypatch):
    sent = _ollama_setup(monkeypatch, [[{"message": {"content": "Answer."}, "done": True, "eval_count": 3}]], tools=False)
    monkeypatch.setattr(assistant, "_prefetch", lambda user, msg, ctx: ("<app_data>\nX data\n</app_data>\n\n", []))
    events = [json.loads(c[6:]) for c in assistant.stream_chat("u3", "How is X?", context={"company_id": "NSE:X"}) if c.startswith("data: ")]
    assert sent[0]["tools"] is None
    user_msg = sent[0]["messages"][-1]["content"]
    assert user_msg.startswith("<app_data>") and "How is X?" in user_msg
    assert "<app_data>" in sent[0]["messages"][0]["content"] and "Tools:" not in sent[0]["messages"][0]["content"]
    assert events[-1]["type"] == "done"
