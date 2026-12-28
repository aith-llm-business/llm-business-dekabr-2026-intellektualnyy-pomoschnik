import re

CATEGORY_KEYWORDS = {
    "ноутбук": ["ноутбук", "лэптоп", "ноут"],
    "смартфон": ["смартфон", "телефон", "мобильник"],
    "наушники": ["наушники", "гарнитура"],
    "монитор": ["монитор", "экран"],
    "клавиатура": ["клавиатура"],
    "мышь": ["мышь", "мышка"],
}

PRICE_RE = re.compile(r"(?:до|не дороже|бюджет|максимум|max)\s*(\d[\d\s]*)\s*(?:руб|₽|тыс)?", re.I)
THOUSANDS_RE = re.compile(r"(\d+)\s*тыс", re.I)


def parse_constraints(query: str) -> dict:
    q = query.lower()
    result = {"category": None, "max_price": None, "in_stock": True}

    for cat, keys in CATEGORY_KEYWORDS.items():
        if any(k in q for k in keys):
            result["category"] = cat
            break

    m = PRICE_RE.search(q)
    if m:
        value = int(m.group(1).replace(" ", ""))
        if "тыс" in q[m.start():m.end() + 6]:
            value *= 1000
        result["max_price"] = value
    else:
        t = THOUSANDS_RE.search(q)
        if t:
            result["max_price"] = int(t.group(1)) * 1000

    if "не важно наличие" in q:
        result["in_stock"] = False

    return result