"""Прогон набора запросов через несколько моделей с записью журнала.

Запуск из корня репозитория:
    python -m evaluation.economics.run_benchmark
    python -m evaluation.economics.run_benchmark --models gpt-oss-20b --limit 2 --repeats 1

Журнал дописывается: уже выполненные запуски пропускаются, поэтому прерванный
прогон можно продолжить той же командой. Флаг --fresh начинает журнал заново.
"""

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

from context_builder.builder import ContextBuilder
from pipeline import OpenRouterClient, run_pipeline

from .judge import judge

HERE = Path(__file__).resolve().parent
RUNS_LOG = HERE / "logs" / "runs.jsonl"
CALLS_LOG = HERE / "logs" / "calls.jsonl"


def call_cost_usd(call, model_cfg: dict) -> float | None:
    """Стоимость вызова по тарифу закреплённого провайдера. Кэш считается по своему тарифу один раз."""
    if call.prompt_tokens is None or call.completion_tokens is None:
        return None
    cached = call.cached_tokens or 0
    cache_price = model_cfg.get("price_cache_read_usd_per_mtok")
    if cache_price is None:
        cache_price = model_cfg["price_in_usd_per_mtok"]
    cost = (
        (call.prompt_tokens - cached) * model_cfg["price_in_usd_per_mtok"]
        + cached * cache_price
        + call.completion_tokens * model_cfg["price_out_usd_per_mtok"]
    ) / 1_000_000
    return round(cost, 10)


def _append(path: Path, record: dict) -> None:
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, ensure_ascii=False) + "\n")


def _done_run_ids() -> set[str]:
    if not RUNS_LOG.exists():
        return set()
    return {json.loads(line)["run_id"] for line in RUNS_LOG.read_text(encoding="utf-8").splitlines() if line.strip()}


def main() -> None:
    parser = argparse.ArgumentParser(description="Прогон запросов через модели с журналом времени, токенов и стоимости")
    parser.add_argument("--models", help="ключи моделей из models.json через запятую (по умолчанию все)")
    parser.add_argument("--repeats", type=int, default=3, help="число повторов каждого запроса")
    parser.add_argument("--limit", type=int, help="взять только первые N запросов")
    parser.add_argument("--fresh", action="store_true", help="удалить старый журнал перед прогоном")
    args = parser.parse_args()

    config = json.loads((HERE / "models.json").read_text(encoding="utf-8"))
    cases = json.loads((HERE / "cases.json").read_text(encoding="utf-8"))
    if args.limit:
        cases = cases[: args.limit]
    model_keys = args.models.split(",") if args.models else list(config["models"])
    unknown = [k for k in model_keys if k not in config["models"]]
    if unknown:
        parser.error(f"нет в models.json: {', '.join(unknown)}")

    RUNS_LOG.parent.mkdir(parents=True, exist_ok=True)
    if args.fresh:
        RUNS_LOG.unlink(missing_ok=True)
        CALLS_LOG.unlink(missing_ok=True)
    done = _done_run_ids()

    builder = ContextBuilder()
    client = OpenRouterClient(timeout_s=config["settings"]["timeout_s"])
    total = args.repeats * len(cases) * len(model_keys)
    counter = 0
    try:
        # Порядок «повтор → запрос → модель»: время суток одинаково влияет на все модели.
        for repeat in range(1, args.repeats + 1):
            for case in cases:
                for key in model_keys:
                    counter += 1
                    run_id = f"{key}|{case['id']}|r{repeat}"
                    if run_id in done:
                        continue
                    model_cfg = config["models"][key]
                    started_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
                    run = run_pipeline(case["query"], model_cfg, client, builder)
                    status, reason = judge(case, run)

                    costs = [call_cost_usd(c, model_cfg) for c in run.calls]
                    for index, (call, cost) in enumerate(zip(run.calls, costs), start=1):
                        _append(CALLS_LOG, {"run_id": run_id, "call_index": index, **call.to_dict(), "cost_usd": cost})

                    input_tokens = sum(c.prompt_tokens or 0 for c in run.calls)
                    output_tokens = sum(c.completion_tokens or 0 for c in run.calls)
                    reported = [c.cost_usd_reported for c in run.calls if c.cost_usd_reported is not None]
                    _append(RUNS_LOG, {
                        "run_id": run_id,
                        "started_at": started_at,
                        "case_id": case["id"],
                        "case_type": case["type"],
                        "repeat": repeat,
                        "model_key": key,
                        "model": model_cfg["id"],
                        "provider": model_cfg["provider_tag"],
                        "status": status,
                        "reason": reason,
                        "action": run.action,
                        "duration_s": run.duration_s,
                        "n_calls": len(run.calls),
                        "input_tokens": input_tokens,
                        "output_tokens": output_tokens,
                        "total_tokens": input_tokens + output_tokens,
                        "failed_calls": sum(1 for c in run.calls if not c.ok),
                        "calls_without_usage": sum(1 for c in run.calls if c.ok and c.prompt_tokens is None),
                        "cost_usd": round(sum(c for c in costs if c is not None), 10),
                        "cost_usd_reported": round(sum(reported), 10) if reported else None,
                        "error": run.error,
                        "result": run.result,
                    })
                    print(f"[{counter}/{total}] {run_id:38} {status:8} {run.action or '-':9} "
                          f"{run.duration_s:6.2f} с  вызовов {len(run.calls)}  токенов {input_tokens}+{output_tokens}"
                          + (f"  — {reason}" if reason else ""))
    finally:
        client.close()


if __name__ == "__main__":
    main()
