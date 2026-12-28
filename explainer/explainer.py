"""Шаг обоснования: модель объясняет покупателю выбор товара.

Вызывается только после решения recommend. Модуль содержит промпт и проверку
ответа; вызов модели и повторы делает pipeline.
"""

import re

from matcher import StepError

MAX_TOKENS = 700
MIN_LENGTH = 40

SYSTEM_PROMPT = """Ты — помощник покупателя интернет-магазина электроники. Объясни покупателю, почему ему подходит выбранный товар.

Напиши 2–4 предложения обычным текстом, без Markdown и списков:
- почему товар подходит под запрос и бюджет, со ссылкой на характеристики из карточки;
- назови товар так же, как он назван в карточке;
- если есть невыполненные требования, прямо скажи о них;
- если есть альтернативы, одной фразой назови их и чем они отличаются.

Используй только сведения из карточек. Не придумывай характеристики и цены. Пиши по-русски."""


def _card(item: dict) -> str:
    return f"[{item['id']}] {item['name']} — {item['price']} руб. {item.get('description', '')}"


def build_messages(
    query: str,
    constraints: dict,
    chosen: list[dict],
    alternatives: list[dict],
    unmet_requirements: list[str],
) -> list[dict]:
    budget = f"{constraints['max_price']} руб." if constraints["max_price"] else "не указан"
    user = (
        f"Запрос покупателя: {query}\n"
        f"Бюджет: {budget}\n\n"
        "Выбранный товар:\n" + "\n".join(_card(it) for it in chosen) + "\n\n"
        "Альтернативы:\n" + ("\n".join(_card(it) for it in alternatives) or "нет") + "\n\n"
        "Невыполненные требования: " + ("; ".join(unmet_requirements) or "нет")
    )
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": user},
    ]


def parse_explanation(text: str, chosen: list[dict]) -> str:
    """Проверяет, что обоснование непустое и называет каждый выбранный товар."""
    explanation = (text or "").strip()
    if len(explanation) < MIN_LENGTH:
        raise StepError("обоснование пустое или слишком короткое")
    lowered = explanation.lower()
    for item in chosen:
        short_name = re.sub(r"\s*#\d+$", "", item["name"]).lower()
        if item["id"].lower() not in lowered and short_name not in lowered:
            raise StepError(f"в обосновании не назван товар {item['name']}")
    return explanation
