"""Шаг подбора: по запросу и карточкам модель решает, что делать дальше.

Модуль содержит только промпт, разбор ответа и проверку правил. Вызов модели,
повторы и замеры делает pipeline.
"""

import json
import re

ACTIONS = ("clarify", "recommend", "no_match")
MAX_TOKENS = 700

SYSTEM_PROMPT = """Ты — помощник покупателя интернет-магазина электроники. По запросу покупателя и карточкам товаров из каталога реши, что делать дальше.

Верни только один JSON-объект без пояснений и без Markdown:
{"action": "clarify" | "recommend" | "no_match",
 "cart_ids": ["..."],
 "alternative_ids": ["..."],
 "unmet_requirements": ["..."],
 "question": "...",
 "message": "..."}

Правила:
1. Используй только товары из блока «Карточки товаров». Не придумывай товары, цены и характеристики.
2. clarify — из запроса непонятно, какой товар нужен: категория не определена или запрос слишком общий. Задай один короткий уточняющий вопрос в поле question. cart_ids и alternative_ids пустые. Это правило проверяй первым: если категория не определена, выбирай clarify, даже когда блок карточек пуст или в нём есть карточки.
3. no_match — категория определена, но подходящих карточек нет: блок карточек пуст или ни одна карточка не подходит. В поле message коротко объясни, чего нет. cart_ids и alternative_ids пустые.
4. recommend — есть подходящий товар. В cart_ids положи ровно один лучший товар на каждую запрошенную позицию, остальные подходящие — в alternative_ids. Сумма товаров в cart_ids не должна превышать бюджет.
5. Если товар подходит по категории и бюджету, но не выполняет явное требование из запроса (например, диагональ, тип или функцию), выбери одно из двух: no_match либо recommend с перечислением невыполненных требований в unmet_requirements. Если все требования выполнены, unmet_requirements — пустой список.
6. Пиши по-русски."""


class StepError(ValueError):
    """Ответ модели не прошёл разбор или проверку правил."""


def build_messages(query: str, context: dict) -> list[dict]:
    constraints = context["parsed_constraints"]
    budget = f"{constraints['max_price']} руб." if constraints["max_price"] else "не указан"
    user = (
        f"Запрос покупателя: {query}\n\n"
        "Распознанные ограничения:\n"
        f"- категория: {constraints['category'] or 'не определена'}\n"
        f"- бюджет: {budget}\n"
        f"- только товары в наличии: {'да' if constraints['in_stock'] else 'нет'}\n\n"
        "Карточки товаров:\n"
        f"{context['context_text'] or '(подходящих карточек нет)'}"
    )
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": user},
    ]


def extract_json(text: str) -> dict:
    """Достаёт JSON-объект из ответа, даже если модель обернула его в ```json."""
    cleaned = re.sub(r"```(?:json)?", "", text or "").strip()
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start == -1 or end <= start:
        raise StepError("в ответе нет JSON-объекта")
    try:
        data = json.loads(cleaned[start : end + 1])
    except json.JSONDecodeError as exc:
        raise StepError(f"невалидный JSON: {exc.msg}") from exc
    if not isinstance(data, dict):
        raise StepError("JSON должен быть объектом")
    return data


def _id_list(data: dict, key: str) -> list[str]:
    value = data.get(key) or []
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise StepError(f"{key} должен быть списком строк")
    return value


def parse_decision(text: str, context: dict) -> dict:
    """Разбирает ответ и проверяет правила, не зависящие от эталона."""
    data = extract_json(text)
    action = data.get("action")
    if action not in ACTIONS:
        raise StepError(f"action должен быть одним из {', '.join(ACTIONS)}")

    cart_ids = _id_list(data, "cart_ids")
    alternative_ids = _id_list(data, "alternative_ids")
    unmet = _id_list(data, "unmet_requirements")
    question = str(data.get("question") or "").strip()
    message = str(data.get("message") or "").strip()

    by_id = {it["id"]: it for it in context["retrieved_items"]}

    if action == "recommend":
        if not cart_ids:
            raise StepError("при recommend список cart_ids не может быть пустым")
        unknown = [i for i in cart_ids + alternative_ids if i not in by_id]
        if unknown:
            raise StepError(f"товаров нет в карточках: {', '.join(unknown)}")
        if len(set(cart_ids)) != len(cart_ids):
            raise StepError("в cart_ids есть повторы")
        max_price = context["parsed_constraints"]["max_price"]
        total = sum(by_id[i]["price"] for i in cart_ids)
        if max_price and total > max_price:
            raise StepError(f"сумма корзины {total} руб. превышает бюджет {max_price} руб.")
        alternative_ids = [i for i in dict.fromkeys(alternative_ids) if i not in cart_ids]
    else:
        if cart_ids or alternative_ids:
            raise StepError(f"при {action} списки cart_ids и alternative_ids должны быть пустыми")
        if action == "clarify" and not question:
            raise StepError("при clarify нужен вопрос в поле question")
        if action == "no_match" and not message:
            raise StepError("при no_match нужно объяснение в поле message")

    return {
        "action": action,
        "cart_ids": cart_ids,
        "alternative_ids": alternative_ids,
        "unmet_requirements": unmet,
        "question": question,
        "message": message,
    }
