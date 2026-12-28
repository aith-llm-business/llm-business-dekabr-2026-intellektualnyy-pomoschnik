"""Запуск пайплайна на одном запросе.

    python -m pipeline.cli "ноутбук до 60 тысяч для учёбы" --model gpt-oss-20b
"""

import argparse
import json
from pathlib import Path

from context_builder.builder import ContextBuilder

from .llm_client import OpenRouterClient
from .runner import run_pipeline

MODELS_PATH = Path("evaluation/economics/models.json")


def main() -> None:
    config = json.loads(MODELS_PATH.read_text(encoding="utf-8"))
    parser = argparse.ArgumentParser(description="Подбор товара по одному запросу")
    parser.add_argument("query", nargs="?", default="ноутбук до 60 тысяч для учёбы")
    parser.add_argument("--model", default="gpt-oss-20b", choices=list(config["models"]))
    args = parser.parse_args()

    client = OpenRouterClient(timeout_s=config["settings"]["timeout_s"])
    try:
        run = run_pipeline(args.query, config["models"][args.model], client, ContextBuilder())
    finally:
        client.close()

    print(json.dumps({
        "query": run.query,
        "model": run.model,
        "status": run.status,
        "result": run.result,
        "error": run.error,
        "duration_s": run.duration_s,
        "calls": len(run.calls),
        "input_tokens": sum(c.prompt_tokens or 0 for c in run.calls),
        "output_tokens": sum(c.completion_tokens or 0 for c in run.calls),
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
