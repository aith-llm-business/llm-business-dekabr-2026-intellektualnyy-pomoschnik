"""Пересчёт показателей по журналу: квантили, стоимость, месячный бюджет.

Запуск из корня репозитория (к API не обращается):
    python -m evaluation.economics.analyze

Читает logs/runs.jsonl, logs/calls.jsonl, models.json, assumptions.json.
Пишет tables.md (таблицы для отчёта) и summary.json (числа для breakeven.py).
"""

import json
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
QUANTILES = (50, 90, 95)
BOOTSTRAP_SAMPLES = 10_000


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def quantiles(values: list[float]) -> list[float]:
    """Квантили по numpy.percentile с линейной интерполяцией (метод по умолчанию, тип 7)."""
    return [float(np.percentile(values, q)) for q in QUANTILES]


def bootstrap_p95(values: list[float], seed: int = 0) -> tuple[float, float]:
    """95%-й доверительный интервал для p95: бутстреп с возвращением."""
    rng = np.random.default_rng(seed)
    data = np.asarray(values, dtype=float)
    samples = rng.choice(data, size=(BOOTSTRAP_SAMPLES, len(data)), replace=True)
    p95 = np.percentile(samples, 95, axis=1)
    return float(np.percentile(p95, 2.5)), float(np.percentile(p95, 97.5))


def cost_per_solved(total_cost: float, solved: int) -> float | None:
    """Затраты на решённую задачу = расходы на все запуски набора / число решённых задач."""
    return total_cost / solved if solved else None


def fmt(value, digits: int = 2) -> str:
    if value is None:
        return "нельзя оценить"
    return f"{value:,.{digits}f}".replace(",", " ").replace(".", ",")


def main() -> None:
    runs = read_jsonl(HERE / "logs" / "runs.jsonl")
    calls = read_jsonl(HERE / "logs" / "calls.jsonl")
    models = json.loads((HERE / "models.json").read_text(encoding="utf-8"))["models"]
    assumptions = json.loads((HERE / "assumptions.json").read_text(encoding="utf-8"))

    usd_rub = assumptions["usd_rub"]["value"]
    fee = assumptions["openrouter_fee"]["share"]
    tasks_per_month = assumptions["tasks_per_month"]["value"]
    api_fixed = sum(item["value"] for item in assumptions["api_fixed_rub_per_month"].values())

    def to_rub(usd: float) -> float:
        """Доллары по тарифу → рубли с комиссией OpenRouter за пополнение."""
        return usd * usd_rub * (1 + fee)

    # Тест формулы на примере из задания: 10 запусков на 90 ₽ и 9 решённых задач дают 10 ₽.
    assert cost_per_solved(90, 9) == 10

    runs_by_model: dict[str, list[dict]] = defaultdict(list)
    for run in runs:
        runs_by_model[run["model_key"]].append(run)
    calls_by_run: dict[str, list[dict]] = defaultdict(list)
    for call in calls:
        calls_by_run[call["run_id"]].append(call)

    out: list[str] = ["# Таблицы по журналу запусков", ""]
    out += [
        f"Сформировано скриптом `evaluation/economics/analyze.py` по {len(runs)} запускам и {len(calls)} вызовам.",
        f"Курс: {fmt(usd_rub, 4)} ₽ за доллар. Комиссия OpenRouter: {fmt(fee * 100, 1)}%.",
        "",
    ]
    summary: dict = {"usd_rub": usd_rub, "fee": fee, "tasks_per_month": tasks_per_month,
                     "api_fixed_rub": api_fixed, "models": {}}

    # 1. Исходы запусков
    out += ["## 1. Исходы запусков", "",
            "| Модель | Запусков | Решено | Не решено | Ошибок | Вызовов | Повторов из-за проверки | Повторов из-за сбоя API | Неуспешных вызовов | Успешных вызовов без данных о токенах |",
            "|---|---|---|---|---|---|---|---|---|---|"]
    for key, model_runs in runs_by_model.items():
        status = Counter(r["status"] for r in model_runs)
        model_calls = [c for r in model_runs for c in calls_by_run[r["run_id"]]]
        out.append(
            f"| {key} | {len(model_runs)} | {status['solved']} | {status['unsolved']} | {status['error']} | "
            f"{len(model_calls)} | {sum(1 for c in model_calls if c['attempt'] > 1 and c['transport_try'] == 1)} | "
            f"{sum(1 for c in model_calls if c['transport_try'] > 1)} | "
            f"{sum(1 for c in model_calls if c['status'] != 'ok')} | "
            f"{sum(1 for c in model_calls if c['status'] == 'ok' and c['prompt_tokens'] is None)} |")
    out.append("")

    # 2. Квантили
    out += ["## 2. Квантили времени и токенов за полный запуск", ""]
    for key, model_runs in runs_by_model.items():
        with_usage = [r for r in model_runs if r["calls_without_usage"] == 0 and r["n_calls"] > r["failed_calls"]]
        duration = [r["duration_s"] for r in model_runs]
        low, high = bootstrap_p95(duration)
        rows = [
            ("Время, с", quantiles(duration), 2),
            ("Входные токены", quantiles([r["input_tokens"] for r in with_usage]), 0),
            ("Выходные токены", quantiles([r["output_tokens"] for r in with_usage]), 0),
            ("Всего токенов", quantiles([r["total_tokens"] for r in with_usage]), 0),
        ]
        out += [f"### {key} — {len(model_runs)} запусков", "",
                "| Показатель за запуск | p50 | p90 | p95 |", "|---|---|---|---|"]
        out += [f"| {name} | {fmt(q[0], d)} | {fmt(q[1], d)} | {fmt(q[2], d)} |" for name, q, d in rows]
        out += ["", f"Время считается по всем {len(model_runs)} запускам, токены — по {len(with_usage)} запускам, где есть хотя бы один успешный вызов и нет пропусков в данных о расходе. "
                    f"Доверительный интервал 95% для p95 времени (бутстреп, {BOOTSTRAP_SAMPLES} выборок): {fmt(low)}–{fmt(high)} с.", ""]
        summary["models"][key] = {"n_runs": len(model_runs), "time_q": rows[0][1], "time_p95_ci": [low, high],
                                  "input_q": rows[1][1], "output_q": rows[2][1], "total_q": rows[3][1]}

    # 3. Ошибки и нерешённые задачи
    out += ["## 3. Ошибки, нерешённые задачи и пропуски в данных", "",
            "| Модель | Запрос | Статус | Действие | Причина | Повторов |", "|---|---|---|---|---|---|"]
    problems = Counter(
        (r["model_key"], r["case_id"], r["status"], r["action"] or "—", (r["error"] or r["reason"] or "").replace("|", "/"))
        for r in runs if r["status"] != "solved")
    out += [f"| {model} | {case} | {status} | {action} | {reason} | {count} из 3 |"
            for (model, case, status, action, reason), count in sorted(problems.items())] or ["| — | — | — | — | все запуски решены | — |"]
    failed_calls = Counter(
        (c["run_id"].split("|")[0], c["step"], c["status"], c["http_status"] or "—", (c["error"] or "").replace("|", "/"))
        for c in calls if c["status"] != "ok")
    gaps = sum(1 for c in calls if c["status"] == "ok" and c["prompt_tokens"] is None)
    out += ["", f"Неуспешных вызовов (ошибка API или сети): {sum(failed_calls.values())}. Они не оплачиваются и не расходуют токены, "
                "но их время и паузы перед повтором входят в длительность запуска. "
                f"Успешных вызовов без данных о токенах (пропуски): {gaps}.", ""]
    if failed_calls:
        out += ["| Модель | Шаг | Статус | HTTP | Ошибка | Вызовов |", "|---|---|---|---|---|---|"]
        out += [f"| {model} | {step} | {status} | {http} | {error} | {count} |"
                for (model, step, status, http, error), count in sorted(failed_calls.items())]
        out.append("")

    # 4. Исходы по запросам
    case_ids = sorted({r["case_id"] for r in runs})
    out += ["## 4. Решено запусков по каждому запросу", "",
            "| Запрос | " + " | ".join(runs_by_model) + " |", "|---|" + "---|" * len(runs_by_model)]
    for case_id in case_ids:
        cells = []
        for model_runs in runs_by_model.values():
            case_runs = [r for r in model_runs if r["case_id"] == case_id]
            cells.append(f"{sum(r['status'] == 'solved' for r in case_runs)} из {len(case_runs)}")
        out.append(f"| {case_id} | " + " | ".join(cells) + " |")
    out.append("")

    # 5. Стоимость
    out += ["## 5. Полная стоимость решения задачи", "",
            "| Модель | Запусков | Решено задач | Расходы на набор, $ | Расходы на набор, ₽ | Затраты на решённую задачу, ₽ | Сверка с отчётом OpenRouter, $ |",
            "|---|---|---|---|---|---|---|"]
    for key, model_runs in runs_by_model.items():
        cost_usd = sum(r["cost_usd"] for r in model_runs)
        reported = sum(r["cost_usd_reported"] or 0 for r in model_runs)
        solved = sum(r["status"] == "solved" for r in model_runs)
        cost_rub = to_rub(cost_usd)
        per_solved = cost_per_solved(cost_rub, solved)
        out.append(f"| {key} | {len(model_runs)} | {solved} | {fmt(cost_usd, 6)} | {fmt(cost_rub, 4)} | "
                   f"{fmt(per_solved, 5)} | {fmt(reported, 6)} |")
        solved_runs = max(solved, 1)
        summary["models"][key].update({
            "model_id": models[key]["id"], "solved": solved, "cost_usd": cost_usd, "cost_usd_reported": reported,
            "cost_rub": cost_rub, "cost_per_solved_rub": per_solved,
            "input_tokens_per_solved": sum(r["input_tokens"] for r in model_runs) / solved_runs,
            "output_tokens_per_solved": sum(r["output_tokens"] for r in model_runs) / solved_runs,
            "calls_per_solved": sum(r["n_calls"] for r in model_runs) / solved_runs,
        })
    out += ["", "Расходы в рублях = расходы в долларах × курс × (1 + комиссия OpenRouter). "
                "В расходы входят все вызовы, включая повторы и запуски, которые не решили задачу.", ""]

    # 6. Расчёт одного примера
    example = next((r for r in runs if r["n_calls"] >= 2 and r["status"] == "solved"), runs[0])
    cfg = models[example["model_key"]]
    out += ["## 6. Расчёт одного примера по журналу", "",
            f"Запуск `{example['run_id']}`: запрос «{next(c for c in json.loads((HERE / 'cases.json').read_text(encoding='utf-8')) if c['id'] == example['case_id'])['query']}», "
            f"модель `{cfg['id']}`, провайдер {cfg['provider_name']}. "
            f"Тариф: ${cfg['price_in_usd_per_mtok']} за 1 млн входных токенов, ${cfg['price_out_usd_per_mtok']} за 1 млн выходных"
            + (f", ${cfg['price_cache_read_usd_per_mtok']} за 1 млн входных из кэша." if cfg.get("price_cache_read_usd_per_mtok") is not None else "; кэша у провайдера нет."),
            "",
            "| Вызов | Шаг | Попытка | Время, с | Вход | из них кэш | Выход | из них рассуждения | Стоимость по тарифу, $ | По отчёту OpenRouter, $ |",
            "|---|---|---|---|---|---|---|---|---|---|"]
    for call in calls_by_run[example["run_id"]]:
        out.append(f"| {call['call_index']} | {call['step']} | {call['attempt']} | {fmt(call['latency_s'])} | {call['prompt_tokens']} | "
                   f"{call['cached_tokens']} | {call['completion_tokens']} | {call['reasoning_tokens']} | "
                   f"{fmt(call['cost_usd'], 8)} | {fmt(call['cost_usd_reported'], 8)} |")
    out += ["",
            f"Итог запуска: {example['n_calls']} вызова, {example['input_tokens']} входных и {example['output_tokens']} выходных токенов, "
            f"{fmt(example['duration_s'])} с, ${fmt(example['cost_usd'], 8)}. "
            f"В рублях: {fmt(example['cost_usd'], 8)} × {fmt(usd_rub, 4)} × {fmt(1 + fee, 3)} = {fmt(to_rub(example['cost_usd']), 5)} ₽.",
            "", "Формула вызова: (вход − кэш) × тариф входа + кэш × тариф кэша + выход × тариф выхода. "
                "Токены рассуждений уже входят в выходные токены и отдельно не оплачиваются.", ""]

    # 7. Месячный бюджет
    out += [f"## 7. Месячный бюджет при {fmt(tasks_per_month, 0)} решённых задач", "",
            "| Модель | Переменные затраты на задачу, ₽ | Переменные за месяц, ₽ | Фиксированные за месяц, ₽ | Бюджет за месяц, ₽ | Полная стоимость задачи, ₽ |",
            "|---|---|---|---|---|---|"]
    for key in runs_by_model:
        per_solved = summary["models"][key]["cost_per_solved_rub"]
        if per_solved is None:
            out.append(f"| {key} | нельзя оценить | — | {fmt(api_fixed, 0)} | — | — |")
            continue
        variable = per_solved * tasks_per_month
        budget = variable + api_fixed
        summary["models"][key].update({"monthly_variable_rub": variable, "monthly_budget_rub": budget,
                                       "full_cost_per_task_rub": budget / tasks_per_month})
        out.append(f"| {key} | {fmt(per_solved, 5)} | {fmt(variable)} | {fmt(api_fixed, 0)} | {fmt(budget)} | "
                   f"{fmt(budget / tasks_per_month, 4)} |")
    out += ["", "Бюджет = объём × переменные затраты на решённую задачу + фиксированные платежи. "
                "Фиксированный платёж — облачный сервер для приложения; абонентской платы за API нет.", ""]

    (HERE / "tables.md").write_text("\n".join(out), encoding="utf-8")
    (HERE / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Запусков: {len(runs)}, вызовов: {len(calls)}")
    print("Таблицы: evaluation/economics/tables.md")
    print("Числа для графика: evaluation/economics/summary.json")


if __name__ == "__main__":
    main()
