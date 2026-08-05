from __future__ import annotations

import json
import math
import os
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, Callable
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from .storage import daily_llm_tokens, record_llm_usage


PLACEHOLDER_KEY = "YOUR_OPENAI_API_KEY"
DEFAULT_MODEL = "gpt-5-mini"
DEFAULT_DAILY_LIMIT = 50_000
MAX_OUTPUT_TOKENS = 700
MAX_SOURCE_CHARS = 12_000

EVENT_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "properties": {
        "title": {"type": ["string", "null"]},
        "starts_at": {"type": ["string", "null"], "description": "ISO 8601 em America/Sao_Paulo."},
        "ends_at": {"type": ["string", "null"], "description": "ISO 8601 em America/Sao_Paulo; null sem evidência."},
        "venue": {"type": ["string", "null"]}, "address": {"type": ["string", "null"]},
        "city": {"type": ["string", "null"]}, "short_description": {"type": ["string", "null"]},
        "evidence": {"type": "object", "additionalProperties": False, "properties": {
            "starts_at": {"type": ["string", "null"]}, "ends_at": {"type": ["string", "null"]},
            "venue": {"type": ["string", "null"]},
        }, "required": ["starts_at", "ends_at", "venue"]},
    },
    "required": ["title", "starts_at", "ends_at", "venue", "address", "city", "short_description", "evidence"],
}


@dataclass(frozen=True)
class OpenAIConfig:
    api_key: str | None
    model: str = DEFAULT_MODEL
    daily_token_limit: int = DEFAULT_DAILY_LIMIT

    @classmethod
    def from_environment(cls) -> "OpenAIConfig":
        values = _dotenv_values()
        try:
            limit = max(0, int(os.getenv("OPENAI_DAILY_TOKEN_LIMIT") or values.get("OPENAI_DAILY_TOKEN_LIMIT", DEFAULT_DAILY_LIMIT)))
        except ValueError:
            limit = DEFAULT_DAILY_LIMIT
        return cls(os.getenv("OPENAI_API_KEY") or values.get("OPENAI_API_KEY"), os.getenv("OPENAI_MODEL") or values.get("OPENAI_MODEL", DEFAULT_MODEL), limit)

    @property
    def configured(self) -> bool:
        return bool(self.api_key and self.api_key != PLACEHOLDER_KEY)


def _dotenv_values(path: Path = Path(".env")) -> dict[str, str]:
    """Leitor pequeno para a configuração local, sem adicionar uma dependência ao projeto."""
    if not path.is_file():
        return {}
    values: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        key, separator, value = line.strip().partition("=")
        if separator and key and not key.startswith("#"):
            values[key] = value.strip().strip("\"'")
    return values


def llm_is_needed(event: dict[str, Any]) -> bool:
    """Só chama a LLM se a extração local não encontrou data de início ou local."""
    return not (event.get("starts_at") and event.get("venue"))


def _status(event: dict[str, Any], status: str, **details: Any) -> dict[str, Any]:
    event["llm"] = {"status": status, "used": status == "success", **details}
    return event


def _prompt(event: dict[str, Any]) -> str:
    source = (event.get("raw_text") or "")[:MAX_SOURCE_CHARS]
    known = {key: event.get(key) for key in ("title", "starts_at", "venue", "address", "city")}
    return (
        "Extraia metadados de UM evento cultural brasileiro. Data de referência: "
        f"{date.today().isoformat()}; fuso: America/Sao_Paulo. Use somente informação explícita "
        "ou inferência temporal inevitável. Não invente local, data, horário ou término. Quando houver "
        "apenas data sem horário, use 00:00. `ends_at` só pode ser preenchido com evidência de término. "
        "Inclua em evidence o trecho literal que sustenta cada campo.\n\n"
        f"Valores já inferidos: {json.dumps(known, ensure_ascii=False)}\n\nTexto da divulgação:\n{source}"
    )


def _estimate_tokens(prompt: str) -> int:
    return math.ceil(len(prompt) / 4) + MAX_OUTPUT_TOKENS


def _post_openai(payload: dict[str, Any], api_key: str) -> dict[str, Any]:
    request = Request("https://api.openai.com/v1/responses", data=json.dumps(payload).encode("utf-8"), headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}, method="POST")
    with urlopen(request, timeout=30) as response:
        return json.loads(response.read().decode("utf-8"))


def _output_text(response: dict[str, Any]) -> str:
    if isinstance(response.get("output_text"), str):
        return response["output_text"]
    for item in response.get("output", []):
        for content in item.get("content", []):
            if content.get("type") == "output_text":
                return content.get("text", "")
    raise ValueError("A resposta não contém texto estruturado.")


def _usage(response: dict[str, Any]) -> tuple[int, int, int]:
    usage = response.get("usage") or {}
    input_tokens = int(usage.get("input_tokens", 0))
    output_tokens = int(usage.get("output_tokens", 0))
    return input_tokens, output_tokens, int(usage.get("total_tokens", input_tokens + output_tokens))


def enrich_event(event: dict[str, Any], connection: Any, config: OpenAIConfig | None = None, post: Callable[[dict[str, Any], str], dict[str, Any]] = _post_openai) -> dict[str, Any]:
    """Completa lacunas sem deixar falhas da API interromperem a indexação."""
    if not llm_is_needed(event):
        return _status(event, "skipped_complete")
    config = config or OpenAIConfig.from_environment()
    if not config.configured:
        return _status(event, "not_configured")
    prompt = _prompt(event)
    estimated_tokens = _estimate_tokens(prompt)
    used_today = daily_llm_tokens(connection, date.today().isoformat())
    if used_today + estimated_tokens > config.daily_token_limit:
        return _status(event, "daily_limit_exceeded", model=config.model, daily_token_limit=config.daily_token_limit, daily_tokens_used=used_today, estimated_tokens=estimated_tokens)

    payload = {
        "model": config.model,
        "input": [{"role": "user", "content": [{"type": "input_text", "text": prompt}]}],
        "text": {"format": {"type": "json_schema", "name": "cultural_event", "strict": True, "schema": EVENT_SCHEMA}},
        "max_output_tokens": MAX_OUTPUT_TOKENS,
    }
    request_id: str | None = None
    try:
        response = post(payload, config.api_key or "")
        request_id = response.get("id")
        result = json.loads(_output_text(response))
        input_tokens, output_tokens, total_tokens = _usage(response)
        record_llm_usage(connection, date.today().isoformat(), config.model, "success", input_tokens, output_tokens, total_tokens, request_id, estimated_tokens=estimated_tokens)
        for field in ("title", "starts_at", "ends_at", "venue", "address", "city", "short_description"):
            if result.get(field) is not None:
                event[field] = result[field]
        return _status(event, "success", model=config.model, request_id=request_id, input_tokens=input_tokens, output_tokens=output_tokens, total_tokens=total_tokens, evidence=result.get("evidence"))
    except HTTPError as exc:
        error = f"HTTP {exc.code}"
    except URLError as exc:
        error = f"network_error: {exc.reason}"
    except (ValueError, json.JSONDecodeError, KeyError, TypeError) as exc:
        error = f"response_error: {exc}"
    except Exception as exc:
        error = f"unexpected_error: {exc}"
    record_llm_usage(connection, date.today().isoformat(), config.model, "error", 0, 0, 0, request_id, error, estimated_tokens)
    return _status(event, "error", model=config.model, request_id=request_id, error=error, estimated_tokens=estimated_tokens)
