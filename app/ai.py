import json
import logging
import os
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone

import anthropic
import httpx

from app import db

log = logging.getLogger(__name__)

API_URL = "https://openrouter.ai/api/v1/chat/completions"
MINIMAX_URL = "https://api.minimax.io/v1/chat/completions"
# Claude goes through Anthropic's own library rather than a URL; this marks a Claude provider.
CLAUDE = "claude"
CLAUDE_EFFORT = "medium"


class AIUnavailable(Exception):
    pass


class DailyLimitReached(AIUnavailable):
    pass


@dataclass
class Provider:
    """One model to send requests to. The second one is tried when the first is busy or fails."""

    url: str
    api_key: str
    model: str


def backup_from_env() -> Provider | None:
    key = os.environ.get("MINIMAX_API_KEY", "")
    return Provider(MINIMAX_URL, key, os.environ.get("MINIMAX_MODEL", "MiniMax-M3")) if key else None


def client_from_env(http: httpx.Client, conn: db.Database, claude=None) -> "AIClient":
    """OpenRouter's free model first and MiniMax as the backup, or the other way round with
    AI_PRIMARY=minimax (MiniMax's own API, with its own key). AI_PRIMARY=claude asks Claude first
    (CLAUDE_API_KEY, CLAUDE_MODEL), then MiniMax, then the free model."""
    free = Provider(API_URL, os.environ["OPENROUTER_API_KEY"], os.environ["OPENROUTER_MODEL"])
    minimax = backup_from_env()
    primary = os.environ.get("AI_PRIMARY", "").strip().lower()
    claude_key = os.environ.get("CLAUDE_API_KEY", "")
    if primary == "claude" and claude_key:
        order = [Provider(CLAUDE, claude_key, os.environ.get("CLAUDE_MODEL") or "claude-sonnet-5-5")]
        order += ([minimax] if minimax else []) + [free]
    elif primary == "minimax" and minimax:
        order = [minimax, free]
    else:
        order = [free] + ([minimax] if minimax else [])
    return AIClient(http, free.api_key, free.model, conn, providers=order, claude=claude)


class AIClient:
    def __init__(
        self,
        http: httpx.Client,
        api_key: str,
        model: str,
        conn: db.Database,
        daily_limit: int = 50,
        clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
        backup: Provider | None = None,
        providers: list[Provider] | None = None,
        claude=None,
    ):
        self.http = http
        # An anthropic.Anthropic client, made on first use unless a test passes one in.
        self.claude = claude
        self.conn = conn
        self.daily_limit = daily_limit
        self.clock = clock
        # In the order to try them; by default the free model, then the backup.
        self.providers = providers or [Provider(API_URL, api_key, model)] + ([backup] if backup else [])

    def complete_json(self, system: str, user: str) -> dict:
        for provider in self.providers:
            try:
                return self._json_from(provider, system, user)
            except DailyLimitReached:
                raise
            except AIUnavailable as exc:
                error = exc
                log.warning("AI model %s failed: %s", provider.model, exc)
        raise error

    def _json_from(self, provider: Provider, system: str, user: str) -> dict:
        for _ in range(2):
            parsed = _parse_json(self._request(provider, system, user))
            if parsed is not None:
                return parsed
        raise AIUnavailable("The model did not return valid JSON")

    def _request(self, provider: Provider, system: str, user: str) -> str:
        now = self.clock()
        if db.count_ai_requests_today(self.conn, now) >= self.daily_limit:
            raise DailyLimitReached("Daily AI request limit reached")
        db.record_ai_request(self.conn, now)
        if provider.url == CLAUDE:
            return self._claude_request(provider, system, user)
        try:
            response = self.http.post(
                provider.url,
                headers={"Authorization": f"Bearer {provider.api_key}"},
                json={
                    "model": provider.model,
                    "messages": [
                        {"role": "system", "content": system},
                        {"role": "user", "content": user},
                    ],
                },
                timeout=120,
            )
        except httpx.HTTPError as exc:
            raise AIUnavailable(type(exc).__name__) from exc
        if response.status_code != 200:
            raise AIUnavailable(f"HTTP {response.status_code}")
        try:
            return response.json()["choices"][0]["message"]["content"] or ""
        except (KeyError, IndexError, ValueError) as exc:
            raise AIUnavailable("Unexpected response from the model") from exc

    def _claude_request(self, provider: Provider, system: str, user: str) -> str:
        if self.claude is None:
            # No retries here: a failure moves on to the next provider instead.
            self.claude = anthropic.Anthropic(api_key=provider.api_key, timeout=120, max_retries=0)
        try:
            message = self.claude.beta.messages.create(
                model=provider.model,
                max_tokens=16000,
                system=system,
                messages=[{"role": "user", "content": user}],
                output_config={"effort": CLAUDE_EFFORT},
                # If Claude declines, Anthropic retries on a substitute model inside the same call.
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
            )
        except anthropic.AnthropicError as exc:
            raise AIUnavailable(type(exc).__name__) from exc
        if message.stop_reason == "refusal":
            raise AIUnavailable("The model declined")
        return "".join(block.text for block in message.content if block.type == "text")


def _parse_json(content: str) -> dict | None:
    # Some models, like MiniMax, write their reasoning first inside <think> tags.
    content = re.sub(r"<think>.*?</think>", "", content, flags=re.DOTALL)
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", content.strip())
    try:
        parsed = json.loads(cleaned)
    except ValueError:
        # Claude sometimes writes around the JSON: a sentence before a code block, or a stub and then
        # "Correction, here is the proper list". The last JSON object in the text is the answer.
        objects = _json_objects(cleaned)
        parsed = objects[-1] if objects else None
    return parsed if isinstance(parsed, dict) else None


def _json_objects(text: str) -> list[dict]:
    """Every top-level JSON object in the text, in order."""
    found, decoder, at = [], json.JSONDecoder(), text.find("{")
    while at >= 0:
        try:
            value, end = decoder.raw_decode(text, at)
        except ValueError:
            at = text.find("{", at + 1)
            continue
        if isinstance(value, dict):
            found.append(value)
        at = text.find("{", end)
    return found
