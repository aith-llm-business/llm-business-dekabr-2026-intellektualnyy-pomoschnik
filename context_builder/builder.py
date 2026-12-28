from .constraints import parse_constraints
from .retriever import CatalogRetriever


class ContextBuilder:
    def __init__(self, catalog_path: str = "data/catalog.json"):
        self.retriever = CatalogRetriever(catalog_path)

    def build(self, query: str, top_k: int = 5) -> dict:
        constraints = parse_constraints(query)
        candidates = self.retriever.search(query, top_k=top_k * 3)

        filtered = []
        for it in candidates:
            if constraints["category"] and it["category"] != constraints["category"]:
                continue
            if constraints["max_price"] and it["price"] > constraints["max_price"]:
                continue
            if constraints["in_stock"] and not it.get("in_stock", True):
                continue
            filtered.append(it)
            if len(filtered) >= top_k:
                break

        context_text = "\n\n".join(
            f"[{it['id']}] {it['name']} — {it['price']} руб.\n"
            f"Категория: {it['category']}. Наличие: {'да' if it.get('in_stock') else 'нет'}.\n"
            f"{it.get('description', '')}"
            for it in filtered
        )

        return {
            "query": query,
            "parsed_constraints": constraints,
            "retrieved_items": filtered,
            "context_text": context_text,
        }