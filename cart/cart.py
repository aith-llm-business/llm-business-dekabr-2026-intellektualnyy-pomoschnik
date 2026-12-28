"""Сборка корзины. Состав и сумму считает код, а не модель."""


def build_cart(items: list[dict], max_price: int | None = None) -> dict:
    lines = [
        {"id": it["id"], "name": it["name"], "price": it["price"], "quantity": 1}
        for it in items
    ]
    total = sum(line["price"] * line["quantity"] for line in lines)
    return {
        "items": lines,
        "total": total,
        "budget": max_price,
        "within_budget": max_price is None or total <= max_price,
    }
