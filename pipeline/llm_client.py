"""Клиент OpenRouter. Один HTTP-запрос к chat/completions = одна запись LLMCall.

Клиент ничего не знает о шагах пайплайна: он отправляет сообщения, замеряет время
и возвращает расход токенов и стоимость так, как их сообщил OpenRouter.
"""

import os
import time
from dataclasses import asdict, dataclass
from pathlib import Path

import httpx

API_URL = "https://openrouter.ai/api/v1/chat/completions"

# Статусы, при которых запрос имеет смысл повторить.
RETRYABLE_HTTP = {408, 429, 500, 502, 503, 504, 529}


def load_api_key(env_path: str = ".env") -> str:
    """Берёт ключ из окружения или из локального .env (файл не коммитится)."""
    key = os.environ.get("OPENROUTER_API_KEY")
    if key:
        return key
    path = Path(env_path)
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line.startswith("OPENROUTER_API_KEY="):
                value = line.split("=", 1)[1].strip().strip('"').strip("'")
                if value:
                    return value
    raise RuntimeError(
        "Не найден OPENROUTER_API_KEY: скопируйте .env.example в .env и укажите ключ."
    )


@dataclass
class LLMCall:
    step: str
    attempt: int
    transport_try: int
    model: str
    provider_requested: str
    provider_actual: str | None = None
    service_tier: str | None = None
    status: str = "ok"  # ok | http_error | api_error | timeout | network_error
    http_status: int | None = None
    latency_s: float = 0.0
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    reasoning_tokens: int | None = None
    cached_tokens: int | None = None
    cost_usd_reported: float | None = None
    generation_id: str | None = None
    finish_reason: str | None = None
    error: str | None = None
    content: str = ""

    @property
    def ok(self) -> bool:
        return self.status == "ok"

    @property
    def retryable(self) -> bool:
        if self.status in ("timeout", "network_error"):
            return True
        return self.status in ("http_error", "api_error") and self.http_status in RETRYABLE_HTTP

    def to_dict(self) -> dict:
        return asdict(self)


class OpenRouterClient:
    def __init__(self, api_key: str | None = None, timeout_s: float = 60.0):
        self._http = httpx.Client(
            timeout=timeout_s,
            headers={"Authorization": f"Bearer {api_key or load_api_key()}"},
        )

    def close(self) -> None:
        self._http.close()

    def chat(
        self,
        model_cfg: dict,
        messages: list[dict],
        max_tokens: int,
        step: str,
        attempt: int = 1,
        transport_try: int = 1,
    ) -> LLMCall:
        payload = {
            "model": model_cfg["id"],
            "messages": messages,
            "temperature": model_cfg.get("temperature", 0),
            "max_tokens": max_tokens,
            # Закрепляем одного провайдера, чтобы тариф и квантизация были известны.
            "provider": {"only": [model_cfg["provider_tag"]], "allow_fallbacks": False},
            # Без явного уровня открытые модели могут уйти на более дешёвый и медленный flex-эндпоинт.
            "service_tier": model_cfg.get("service_tier", "default"),
            "usage": {"include": True},
        }
        if model_cfg.get("reasoning"):
            payload["reasoning"] = model_cfg["reasoning"]

        call = LLMCall(
            step=step,
            attempt=attempt,
            transport_try=transport_try,
            model=model_cfg["id"],
            provider_requested=model_cfg["provider_tag"],
        )
        started = time.perf_counter()
        try:
            response = self._http.post(API_URL, json=payload)
        except httpx.TimeoutException as exc:
            call.status, call.error = "timeout", type(exc).__name__
            call.latency_s = round(time.perf_counter() - started, 4)
            return call
        except httpx.HTTPError as exc:
            call.status, call.error = "network_error", f"{type(exc).__name__}: {exc}"[:300]
            call.latency_s = round(time.perf_counter() - started, 4)
            return call
        call.latency_s = round(time.perf_counter() - started, 4)
        call.http_status = response.status_code

        try:
            body = response.json()
        except ValueError:
            call.status, call.error = "http_error", response.text[:300]
            return call

        self._read_usage(call, body)

        choice = (body.get("choices") or [{}])[0]
        error = body.get("error") or choice.get("error")
        if response.status_code != 200 or error:
            self._read_error(call, response.status_code, error or {})
            return call
        call.finish_reason = choice.get("finish_reason")
        call.content = (choice.get("message") or {}).get("content") or ""
        return call

    @staticmethod
    def _read_error(call: LLMCall, http_status: int, error) -> None:
        call.status = "http_error" if http_status != 200 else "api_error"
        if isinstance(error, dict):
            if isinstance(error.get("code"), int):
                call.http_status = error["code"]
            call.error = str(error.get("message", error))[:300]
        else:
            call.error = str(error)[:300]

    @staticmethod
    def _read_usage(call: LLMCall, body: dict) -> None:
        call.generation_id = body.get("id")
        call.provider_actual = body.get("provider")
        call.service_tier = body.get("service_tier")
        usage = body.get("usage") or {}
        if not usage:
            return
        call.prompt_tokens = usage.get("prompt_tokens")
        call.completion_tokens = usage.get("completion_tokens")
        call.cost_usd_reported = usage.get("cost")
        call.cached_tokens = (usage.get("prompt_tokens_details") or {}).get("cached_tokens") or 0
        call.reasoning_tokens = (usage.get("completion_tokens_details") or {}).get("reasoning_tokens") or 0
