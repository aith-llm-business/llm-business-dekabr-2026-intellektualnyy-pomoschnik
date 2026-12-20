import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from context_builder.builder import ContextBuilder


def run():
    golden = json.loads(Path("evaluation/golden_set.json").read_text(encoding="utf-8"))
    builder = ContextBuilder()
    hits, constraint_ok = 0, 0
    details = []

    for case in golden:
        res = builder.build(case["query"])
        got_ids = [it["id"] for it in res["retrieved_items"]]
        expected = set(case.get("expected_ids", []))

        if expected:
            hit = bool(expected & set(got_ids))
        else:
            hit = len(got_ids) == 0
        hits += hit

        exp_c = case.get("expected_constraints")
        c_ok = True
        if exp_c:
            for k, v in exp_c.items():
                if res["parsed_constraints"].get(k) != v:
                    c_ok = False
        constraint_ok += c_ok

        details.append({
            "id": case["id"],
            "query": case["query"],
            "hit": hit,
            "constraint_ok": c_ok,
            "got_ids": got_ids,
            "expected_ids": list(expected),
        })

    n = len(golden)
    hit_rate = hits / n
    c_acc = constraint_ok / n

    print(f"Hit Rate@5: {hits}/{n} = {hit_rate:.2%}")
    print(f"Constraint Accuracy: {constraint_ok}/{n} = {c_acc:.2%}")

    lines = [
        "# Результаты оценки сборки контекста",
        "",
        f"- **Hit Rate@5:** {hits}/{n} = {hit_rate:.2%}",
        f"- **Constraint Accuracy:** {constraint_ok}/{n} = {c_acc:.2%}",
        "",
        "## Детали по кейсам",
        "",
        "| ID | Запрос | Hit | Constraints | Полученные ID | Эталонные ID |",
        "|----|--------|-----|-------------|---------------|--------------|",
    ]
    for d in details:
        lines.append(
            f"| {d['id']} | {d['query']} | {'✅' if d['hit'] else '❌'} | "
            f"{'✅' if d['constraint_ok'] else '❌'} | {', '.join(d['got_ids']) or '—'} | "
            f"{', '.join(d['expected_ids']) or '—'} |"
        )

    Path("evaluation/results.md").write_text("\n".join(lines), encoding="utf-8")
    print("Результаты сохранены в evaluation/results.md")


if __name__ == "__main__":
    run()
