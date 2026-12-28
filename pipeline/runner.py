"""Один запуск пайплайна: запрос → контекст → matcher → explainer → корзина.

Время запуска измеряется по часам от получения запроса до результата или ошибки
и включает сборку контекста, ожидание API, паузы и все повторы.
"""

import time
from dataclasses import dataclass, field

import explainer
import matcher
from cart import build_cart
from context_builder.builder import ContextBuilder
from matcher import StepError

from .llm_client import LLMCall, OpenRouterClient

MAX_VALIDATION_ATTEMPTS = 3  # первая попытка шага + до 2 повторов при непринятом ответе
MAX_TRANSPORT_TRIES = 3  # первая отправка + до 2 повторов при 429/5xx/таймауте
BACKOFF_S = (2.0, 5.0)


@dataclass
class RunResult:
    query: str
    model: str
    status: str = "ok"  # ok | error
    action: str | None = None
    result: dict = field(default_factory=dict)
    error: str | None = None
    duration_s: float = 0.0
    calls: list[LLMCall] = field(default_factory=list)
    parsed_constraints: dict = field(default_factory=dict)
    retrieved_ids: list[str] = field(default_factory=list)


class PipelineError(RuntimeError):
    pass


def _send(client: OpenRouterClient, model_cfg: dict, messages: list[dict], max_tokens: int,
          step: str, attempt: int, calls: list[LLMCall]) -> LLMCall:
    """Отправляет запрос и повторяет его при временных сбоях. Каждая отправка попадает в журнал."""
    for transport_try in range(1, MAX_TRANSPORT_TRIES + 1):
        call = client.chat(model_cfg, messages, max_tokens, step, attempt, transport_try)
        calls.append(call)
        if call.ok:
            return call
        if not call.retryable or transport_try == MAX_TRANSPORT_TRIES:
            raise PipelineError(f"{step}: {call.status} {call.http_status or ''} {call.error or ''}".strip())
        time.sleep(BACKOFF_S[transport_try - 1])
    raise PipelineError(f"{step}: исчерпаны повторы")


def _run_step(client: OpenRouterClient, model_cfg: dict, step: str, messages: list[dict],
              max_tokens: int, parse, calls: list[LLMCall]):
    """Выполняет шаг и повторяет его, если ответ не прошёл проверку."""
    messages = list(messages)
    last_error = ""
    for attempt in range(1, MAX_VALIDATION_ATTEMPTS + 1):
        call = _send(client, model_cfg, messages, max_tokens, step, attempt, calls)
        try:
            return parse(call.content)
        except StepError as exc:
            last_error = str(exc)
            messages += [
                {"role": "assistant", "content": call.content or "(пустой ответ)"},
                {"role": "user", "content": f"Ответ не принят: {last_error}. Исправь ошибку и ответь заново в требуемом формате."},
            ]
    raise PipelineError(f"{step}: ответ не прошёл проверку после {MAX_VALIDATION_ATTEMPTS} попыток ({last_error})")


def run_pipeline(query: str, model_cfg: dict, client: OpenRouterClient, builder: ContextBuilder) -> RunResult:
    run = RunResult(query=query, model=model_cfg["id"])
    started = time.perf_counter()
    try:
        context = builder.build(query)
        constraints = context["parsed_constraints"]
        by_id = {it["id"]: it for it in context["retrieved_items"]}
        run.parsed_constraints = constraints
        run.retrieved_ids = list(by_id)

        decision = _run_step(
            client, model_cfg, "matcher", matcher.build_messages(query, context),
            matcher.MAX_TOKENS, lambda text: matcher.parse_decision(text, context), run.calls,
        )
        run.action = decision["action"]

        if decision["action"] == "clarify":
            run.result = {"action": "clarify", "question": decision["question"]}
        elif decision["action"] == "no_match":
            run.result = {"action": "no_match", "message": decision["message"]}
        else:
            chosen = [by_id[i] for i in decision["cart_ids"]]
            alternatives = [by_id[i] for i in decision["alternative_ids"]]
            explanation = _run_step(
                client, model_cfg, "explainer",
                explainer.build_messages(query, constraints, chosen, alternatives, decision["unmet_requirements"]),
                explainer.MAX_TOKENS, lambda text: explainer.parse_explanation(text, chosen), run.calls,
            )
            run.result = {
                "action": "recommend",
                "cart": build_cart(chosen, constraints["max_price"]),
                "alternatives": [{"id": it["id"], "name": it["name"], "price": it["price"]} for it in alternatives],
                "unmet_requirements": decision["unmet_requirements"],
                "explanation": explanation,
            }
    except PipelineError as exc:
        run.status, run.error = "error", str(exc)
    except Exception as exc:  # сбой вне API тоже должен попасть в журнал с замером времени
        run.status, run.error = "error", f"{type(exc).__name__}: {exc}"
    run.duration_s = round(time.perf_counter() - started, 4)
    return run
