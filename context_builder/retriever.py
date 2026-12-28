import json
from pathlib import Path
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity


class CatalogRetriever:
    def __init__(self, catalog_path: str = "data/catalog.json"):
        self.items = json.loads(Path(catalog_path).read_text(encoding="utf-8"))
        self.docs = [
            f"{it['name']} {it['category']} {it.get('description', '')} "
            f"{' '.join(it.get('features', []))}"
            for it in self.items
        ]
        self.vectorizer = TfidfVectorizer()
        self.matrix = self.vectorizer.fit_transform(self.docs)

    def search(self, query: str, top_k: int = 5) -> list[dict]:
        q_vec = self.vectorizer.transform([query])
        scores = cosine_similarity(q_vec, self.matrix).ravel()
        order = scores.argsort()[::-1]
        results = []
        for idx in order:
            if scores[idx] <= 0:
                continue
            item = dict(self.items[idx])
            item["score"] = round(float(scores[idx]), 4)
            results.append(item)
            if len(results) >= top_k:
                break
        return results