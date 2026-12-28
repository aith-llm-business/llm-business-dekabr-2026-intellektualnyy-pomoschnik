"""Отметка исхода запуска: решена задача или нет.

Правила заданы в cases.json до прогона. Качество текста отдельно не оценивается:
проверяется только, что пайплайн выбрал допустимое действие и не нарушил ограничения.
"""


def judge(case: dict, run) -> tuple[str, str]:
    """Возвращает (статус, пояснение). Статус: solved | unsolved | error."""
    if run.status != "ok":
        return "error", run.error or "ошибка пайплайна"

    rule = case["accept"].get(run.action)
    if rule is None:
        expected = " или ".join(case["accept"])
        return "unsolved", f"получено {run.action}, ожидалось {expected}"

    if run.action == "clarify":
        return ("solved", "") if run.result.get("question") else ("unsolved", "пустой вопрос")
    if run.action == "no_match":
        return "solved", ""

    cart = run.result.get("cart") or {}
    cart_ids = [line["id"] for line in cart.get("items", [])]
    if not cart_ids:
        return "unsolved", "пустая корзина"
    if not set(cart_ids) <= set(run.retrieved_ids):
        return "unsolved", "в корзине товар не из контекста"
    if not cart.get("within_budget", False):
        return "unsolved", "корзина превышает бюджет"
    if not run.result.get("explanation"):
        return "unsolved", "нет обоснования"
    if rule.get("cart_any_of") and not set(cart_ids) & set(rule["cart_any_of"]):
        return "unsolved", f"в корзине {', '.join(cart_ids)}, ожидался один из {', '.join(rule['cart_any_of'])}"
    if rule.get("require_unmet") and not run.result.get("unmet_requirements"):
        return "unsolved", "товар рекомендован без пометки о невыполненном требовании"
    return "solved", ""
