import json
from datetime import datetime, timezone

from types import SimpleNamespace

import anthropic
import httpx
import pytest

from app import db
from app.ai import MINIMAX_URL, AIClient, AIUnavailable, Provider

NOW = datetime(2026, 11, 2, 12, tzinfo=timezone.utc)


def client_for(conn, handler, limit=50):
    http = httpx.Client(transport=httpx.MockTransport(handler))
    return AIClient(http, "key", "model:free", conn, daily_limit=limit, clock=lambda: NOW)


def completion(content):
    return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})


def test_returns_parsed_json(conn):
    ai = client_for(conn, lambda r: completion('{"ok": true}'))
    assert ai.complete_json("s", "u") == {"ok": True}


def test_json_inside_code_fence_is_parsed(conn):
    ai = client_for(conn, lambda r: completion('```json\n{"ok": true}\n```'))
    assert ai.complete_json("s", "u") == {"ok": True}


def test_429_raises_ai_unavailable(conn):
    ai = client_for(conn, lambda r: httpx.Response(429))
    with pytest.raises(AIUnavailable):
        ai.complete_json("s", "u")


def test_missing_model_raises_ai_unavailable(conn):
    ai = client_for(conn, lambda r: httpx.Response(404, json={"error": {"message": "No endpoints"}}))
    with pytest.raises(AIUnavailable):
        ai.complete_json("s", "u")


def test_network_failure_raises_ai_unavailable(conn):
    def fail(request):
        raise httpx.ConnectError("down")

    with pytest.raises(AIUnavailable):
        client_for(conn, fail).complete_json("s", "u")


def test_empty_choices_raises_ai_unavailable(conn):
    ai = client_for(conn, lambda r: httpx.Response(200, json={"error": {"message": "busy"}}))
    with pytest.raises(AIUnavailable):
        ai.complete_json("s", "u")


def test_invalid_json_retried_once_then_raises(conn):
    calls = []

    def handler(request):
        calls.append(request)
        return completion("not json")

    with pytest.raises(AIUnavailable):
        client_for(conn, handler).complete_json("s", "u")
    assert len(calls) == 2


def test_daily_limit_blocks_without_http_call(conn):
    calls = []

    def handler(request):
        calls.append(request)
        return completion("{}")

    db.record_ai_request(conn, NOW)
    with pytest.raises(AIUnavailable):
        client_for(conn, handler, limit=1).complete_json("s", "u")
    assert calls == []


def test_every_request_counts_toward_the_limit(conn):
    ai = client_for(conn, lambda r: completion("not json"))
    with pytest.raises(AIUnavailable):
        ai.complete_json("s", "u")
    assert db.count_ai_requests_today(conn, NOW) == 2


def with_backup(conn, handler, limit=50):
    http = httpx.Client(transport=httpx.MockTransport(handler))
    backup = Provider(MINIMAX_URL, "paid-key", "MiniMax-M3")
    return AIClient(http, "key", "model:free", conn, daily_limit=limit, clock=lambda: NOW, backup=backup)


def test_busy_free_model_falls_back_to_backup(conn):
    models = []

    def handler(request):
        model = json.loads(request.content)["model"]
        models.append(model)
        return httpx.Response(429) if model == "model:free" else completion('{"ok": true}')

    assert with_backup(conn, handler).complete_json("s", "u") == {"ok": True}
    assert models == ["model:free", "MiniMax-M3"]


def test_backup_gets_its_own_key_and_address(conn):
    seen = []

    def handler(request):
        seen.append((str(request.url), request.headers["authorization"]))
        return httpx.Response(503) if "openrouter" in str(request.url) else completion('{"ok": true}')

    with_backup(conn, handler).complete_json("s", "u")
    assert seen[-1] == (MINIMAX_URL, "Bearer paid-key")


def test_backup_not_used_when_free_model_works(conn):
    urls = []

    def handler(request):
        urls.append(str(request.url))
        return completion('{"ok": true}')

    with_backup(conn, handler).complete_json("s", "u")
    assert all("openrouter" in url for url in urls)


def test_both_models_failing_raises_ai_unavailable(conn):
    with pytest.raises(AIUnavailable):
        with_backup(conn, lambda r: httpx.Response(429)).complete_json("s", "u")


def test_daily_limit_stops_before_trying_backup(conn):
    urls = []

    def handler(request):
        urls.append(str(request.url))
        return completion("not json")

    with pytest.raises(AIUnavailable):
        with_backup(conn, handler, limit=2).complete_json("s", "u")
    assert len(urls) == 2


def test_reasoning_in_think_tags_is_ignored(conn):
    ai = client_for(conn, lambda r: completion('<think>Need JSON. {"no": 1}</think>\n\n{"ok": true}'))
    assert ai.complete_json("s", "u") == {"ok": True}


@pytest.mark.parametrize("content", [
    # Claude, eval reader 10 (Dec 4): a sentence first, then the JSON in a code block.
    'The reader asks for a poem, so I picked well-known events.\n\n```json\n{"ok": true}\n```',
    'Here are the picks:\n{"ok": true}\nHope these help.',
    # Claude, eval reader 8 (Dec 4): a stub first, then a correction. The last object is the answer.
    '{"picks": [{"id": 1, "reason": "placeholder"}]}\n\nCorrection, here is the proper list:\n\n{"ok": true}',
])
def test_json_with_writing_around_it_is_still_read(conn, content):
    ai = client_for(conn, lambda r: completion(content))
    assert ai.complete_json("s", "u") == {"ok": True}


# AI_PRIMARY=minimax: MiniMax's own API first, OpenRouter's free model as the backup.
def env_client(conn, monkeypatch, handler, **env):
    for name in ("AI_PRIMARY", "MINIMAX_API_KEY", "MINIMAX_MODEL", "CLAUDE_API_KEY", "CLAUDE_MODEL"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("OPENROUTER_API_KEY", "free-key")
    monkeypatch.setenv("OPENROUTER_MODEL", "model:free")
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    from app.ai import client_from_env
    return client_from_env(httpx.Client(transport=httpx.MockTransport(handler)), conn, claude=FakeClaude())


def answering(seen, failing=()):
    def handler(request):
        seen.append((str(request.url), request.headers["authorization"], json.loads(request.content)["model"]))
        return httpx.Response(503) if any(f in str(request.url) for f in failing) else completion('{"ok": true}')
    return handler


def test_minimax_first_uses_minimax_api_and_its_own_key(conn, monkeypatch):
    seen = []
    ai = env_client(conn, monkeypatch, answering(seen), AI_PRIMARY="minimax", MINIMAX_API_KEY="paid-key",
                    MINIMAX_MODEL="MiniMax-M3.1-Flash-Preview")
    assert ai.complete_json("s", "u") == {"ok": True}
    assert seen == [(MINIMAX_URL, "Bearer paid-key", "MiniMax-M3.1-Flash-Preview")]


def test_minimax_first_falls_back_to_the_free_openrouter_model(conn, monkeypatch):
    seen = []
    ai = env_client(conn, monkeypatch, answering(seen, failing=["minimax"]), AI_PRIMARY="minimax",
                    MINIMAX_API_KEY="paid-key")
    assert ai.complete_json("s", "u") == {"ok": True}
    assert seen[-1] == ("https://openrouter.ai/api/v1/chat/completions", "Bearer free-key", "model:free")


def test_without_ai_primary_openrouter_stays_first(conn, monkeypatch):
    seen = []
    ai = env_client(conn, monkeypatch, answering(seen), MINIMAX_API_KEY="paid-key")
    ai.complete_json("s", "u")
    assert [url for url, _, _ in seen] == ["https://openrouter.ai/api/v1/chat/completions"]


def test_minimax_first_without_a_minimax_key_uses_openrouter(conn, monkeypatch):
    seen = []
    ai = env_client(conn, monkeypatch, answering(seen), AI_PRIMARY="minimax")
    ai.complete_json("s", "u")
    assert [url for url, _, _ in seen] == ["https://openrouter.ai/api/v1/chat/completions"]


# AI_PRIMARY=claude: Claude Sonnet through Anthropic's own library, then MiniMax, then OpenRouter's free model.
class FakeClaude:
    """Stands in for anthropic.Anthropic: records each request and returns a set answer or error."""

    def __init__(self, text='{"ok": true}', error=None, stop_reason="end_turn"):
        self.calls, self.text, self.error, self.stop_reason = [], text, error, stop_reason
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self.create))

    def create(self, **request):
        self.calls.append(request)
        if self.error:
            raise self.error
        return SimpleNamespace(stop_reason=self.stop_reason,
                               content=[SimpleNamespace(type="thinking", thinking=""),
                                        SimpleNamespace(type="text", text=self.text)])


def claude_client(conn, fake, limit=50):
    from app.ai import CLAUDE, Provider
    http = httpx.Client(transport=httpx.MockTransport(lambda r: completion('{"backup": true}')))
    return AIClient(http, "key", "model:free", conn, daily_limit=limit, clock=lambda: NOW, claude=fake,
                    providers=[Provider(CLAUDE, "claude-key", "claude-sonnet-5-5"),
                               Provider(MINIMAX_URL, "paid-key", "MiniMax-M3")])


def test_claude_first_sends_the_system_prompt_and_reader_text(conn):
    fake = FakeClaude()
    assert claude_client(conn, fake).complete_json("the rules", "the reader") == {"ok": True}
    [request] = fake.calls
    assert request["model"] == "claude-sonnet-5-5"
    assert request["system"] == "the rules"
    assert request["messages"] == [{"role": "user", "content": "the reader"}]
    assert request["output_config"] == {"effort": "medium"}


def test_claude_failing_falls_back_to_minimax(conn):
    fake = FakeClaude(error=anthropic.AnthropicError("down"))
    assert claude_client(conn, fake).complete_json("s", "u") == {"backup": True}


def test_claude_refusing_falls_back_to_minimax(conn):
    fake = FakeClaude(text="", stop_reason="refusal")
    assert claude_client(conn, fake).complete_json("s", "u") == {"backup": True}


def test_claude_requests_count_toward_the_daily_limit(conn):
    fake = FakeClaude()
    claude_client(conn, fake).complete_json("s", "u")
    assert db.count_ai_requests_today(conn, NOW) == 1
    with pytest.raises(AIUnavailable):
        claude_client(conn, fake, limit=1).complete_json("s", "u")
    assert len(fake.calls) == 1


def test_claude_first_from_env_with_minimax_as_backup(conn, monkeypatch):
    seen = []
    ai = env_client(conn, monkeypatch, answering(seen), AI_PRIMARY="claude", CLAUDE_API_KEY="claude-key",
                    MINIMAX_API_KEY="paid-key")
    assert [(p.url, p.api_key, p.model) for p in ai.providers] == [
        ("claude", "claude-key", "claude-sonnet-5-5"),
        (MINIMAX_URL, "paid-key", "MiniMax-M3"),
        ("https://openrouter.ai/api/v1/chat/completions", "free-key", "model:free"),
    ]


def test_claude_first_without_a_claude_key_keeps_the_old_order(conn, monkeypatch):
    seen = []
    ai = env_client(conn, monkeypatch, answering(seen), AI_PRIMARY="claude", MINIMAX_API_KEY="paid-key")
    assert [p.url for p in ai.providers] == ["https://openrouter.ai/api/v1/chat/completions", MINIMAX_URL]
