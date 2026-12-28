"""Сравнение API с собственным сервером: затраты, предел мощности, график.

Запуск из корня репозитория после analyze.py (к API не обращается):
    python -m evaluation.economics.breakeven

Читает summary.json и assumptions.json. Пишет server.md и breakeven.png.
"""

import json
import math
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from matplotlib.ticker import FixedLocator, FuncFormatter, NullLocator  # noqa: E402

HERE = Path(__file__).resolve().parent

# Цвета линий — фиксированный порядок, проверен scripts/validate_palette.js (светлая тема).
SERIES_COLORS = ["#257de0", "#f47230", "#00b894", "#f2a600"]
SERVER_COLOR = "#6a4ce2"
TEXT, TEXT_SECONDARY, GRID, SURFACE = "#191919", "#666666", "#e6e6e6", "#ffffff"

X_MIN, X_MAX = 1_000, 100_000_000
OFFSET = "offset points"


def fmt(value: float, digits: int = 0) -> str:
    return f"{value:,.{digits}f}".replace(",", " ").replace(".", ",")


def short(value: float, _pos=None) -> str:
    if value >= 1_000_000:
        return f"{value / 1_000_000:g}".replace(".", ",") + " млн"
    if value >= 1_000:
        return f"{value / 1_000:g}".replace(".", ",") + " тыс."
    return f"{value:g}"


def server_model(server: dict, usd_rub: float, input_tokens: float, output_tokens: float,
                 hardware_rub: float | None = None, output_tps: float | None = None,
                 maintenance_rub: float | None = None) -> dict:
    """Постоянные и переменные затраты сервера и число задач, которое он решает за месяц."""
    power, profile = server["electricity"], server["load_profile"]
    hardware_rub = hardware_rub if hardware_rub is not None else server["hardware"]["price_usd"] * usd_rub
    output_tps = output_tps or server["throughput"]["output_tokens_per_s"]
    input_tps = output_tps * server["throughput"]["input_tokens_per_s"] / server["throughput"]["output_tokens_per_s"]
    maintenance = maintenance_rub if maintenance_rub is not None else server["maintenance"]["rub_per_month"]

    fixed = {
        "Амортизация сервера": hardware_rub / server["lifetime_months"],
        "Размещение в дата-центре": server["colocation"]["rub_per_month"],
        "Подключение (разовый платёж на срок службы)": server["colocation"]["setup_rub"] / server["lifetime_months"],
        "Обслуживание": maintenance,
        "Электричество в простое": power["idle_kw"] * profile["hours_per_month"] * power["rub_per_kwh"],
        "Внешние сервисы": server["external_services_rub_per_month"]["value"],
    }
    # Время видеокарты на одну решённую задачу: все вызовы и повторы, включая неудачные запуски.
    gpu_seconds = output_tokens / output_tps + input_tokens / input_tps
    variable = gpu_seconds / 3600 * (power["load_kw"] - power["idle_kw"]) * power["rub_per_kwh"]
    tasks_per_peak_hour = 3600 / gpu_seconds * profile["target_utilization_at_peak"]
    capacity = tasks_per_peak_hour / profile["peak_hour_share_of_day"] * profile["days_per_month"]
    return {"hardware_rub": hardware_rub, "output_tps": output_tps, "fixed": fixed,
            "fixed_total": sum(fixed.values()), "variable_per_task": variable,
            "gpu_seconds_per_task": gpu_seconds, "tasks_per_peak_hour": tasks_per_peak_hour,
            "capacity": capacity}


def server_cost(tasks: float, model: dict) -> float:
    """Расходы за месяц: за пределом мощности покупаем ещё один сервер."""
    servers = max(1, math.ceil(tasks / model["capacity"]))
    return servers * model["fixed_total"] + model["variable_per_task"] * tasks


def cheaper_ranges(api_fixed: float, api_variable: float, model: dict) -> list[tuple[float, float]]:
    """Диапазоны нагрузки в пределах графика, где сервер дешевле API."""
    ranges = []
    margin = api_variable - model["variable_per_task"]
    for servers in range(1, math.ceil(X_MAX / model["capacity"]) + 1):
        low, high = (servers - 1) * model["capacity"], min(servers * model["capacity"], X_MAX)
        if margin <= 0:
            break
        crossing = (servers * model["fixed_total"] - api_fixed) / margin
        if crossing <= high:
            start = max(crossing, low)
            if ranges and abs(ranges[-1][1] - start) < 1:
                ranges[-1] = (ranges[-1][0], high)
            else:
                ranges.append((start, high))
    return ranges


def main() -> None:
    summary = json.loads((HERE / "summary.json").read_text(encoding="utf-8"))
    assumptions = json.loads((HERE / "assumptions.json").read_text(encoding="utf-8"))
    server = assumptions["server"]
    usd_rub, api_fixed, expected = summary["usd_rub"], summary["api_fixed_rub"], summary["tasks_per_month"]

    open_key = next(k for k, m in summary["models"].items() if m["model_id"] == server["model"])
    open_model = summary["models"][open_key]
    tokens = (open_model["input_tokens_per_solved"], open_model["output_tokens_per_solved"])
    base = server_model(server, usd_rub, *tokens)

    api = {k: m["cost_per_solved_rub"] for k, m in summary["models"].items() if m["cost_per_solved_rub"] is not None}
    cheapest_key = min(api, key=api.get)

    out = ["# Собственный сервер для gpt-oss-20b", "",
           "Сформировано скриптом `evaluation/economics/breakeven.py` по `summary.json` и `assumptions.json`.", "",
           "## Затраты за месяц", "", "| Статья | ₽ в месяц | Тип |", "|---|---|---|"]
    out += [f"| {name} | {fmt(value)} | постоянные |" for name, value in base["fixed"].items()]
    out += [f"| **Итого постоянные** | **{fmt(base['fixed_total'])}** | |",
            f"| Электричество под нагрузкой | {fmt(base['variable_per_task'], 6)} ₽ на задачу | зависят от нагрузки |", "",
            f"Сервер стоит {fmt(base['hardware_rub'])} ₽ ({fmt(server['hardware']['price_usd'])} $ × {fmt(usd_rub, 4)}), "
            f"срок службы {server['lifetime_months']} месяцев.", "",
            "## Предел мощности", "",
            "| Показатель | Значение |", "|---|---|",
            f"| Входных токенов на решённую задачу (все вызовы и неудачные запуски) | {fmt(tokens[0])} |",
            f"| Выходных токенов на решённую задачу | {fmt(tokens[1])} |",
            f"| Вызовов модели на решённую задачу | {fmt(open_model['calls_per_solved'], 2)} |",
            f"| Пропускная способность, выходных токенов в секунду | {fmt(base['output_tps'])} |",
            f"| Время видеокарты на задачу, с | {fmt(base['gpu_seconds_per_task'], 3)} |",
            f"| Задач в пиковый час при загрузке {fmt(server['load_profile']['target_utilization_at_peak'] * 100)}% | {fmt(base['tasks_per_peak_hour'])} |",
            f"| Доля пикового часа в суточной нагрузке | {fmt(server['load_profile']['peak_hour_share_of_day'] * 100)}% |",
            f"| **Задач в месяц на один сервер** | **{fmt(base['capacity'])}** |", "",
            "Предел = задач в пиковый час ÷ доля пикового часа × 30 дней. Выше предела в расчёт добавляется ещё один сервер.", "",
            "## Сервер против API", "",
            "| Вариант по API | Переменные затраты, ₽ на задачу | Нагрузка, при которой один сервер окупился бы без предела мощности | Диапазон, где сервер дешевле |",
            "|---|---|---|---|"]
    crossings = {}
    for key, variable in api.items():
        margin = variable - base["variable_per_task"]
        crossing = (base["fixed_total"] - api_fixed) / margin if margin > 0 else None
        crossings[key] = crossing
        ranges = cheaper_ranges(api_fixed, variable, base)
        ranges_text = "; ".join(f"{fmt(a)}–{fmt(b)}" for a, b in ranges) if ranges else "нет"
        if crossing is None:
            crossing_text = "не окупается"
        else:
            crossing_text = f"{fmt(crossing)} задач в месяц" + (" (за пределом мощности)" if crossing > base["capacity"] else "")
        out.append(f"| {key} | {fmt(variable, 5)} | {crossing_text} | {ranges_text} |")
    full_load = base["fixed_total"] / base["capacity"] + base["variable_per_task"]
    out += ["", f"При полной загрузке одна задача на сервере стоит {fmt(full_load, 5)} ₽. "
                f"При ожидаемой нагрузке {fmt(expected)} задач сервер обходится в {fmt(server_cost(expected, base))} ₽ в месяц, "
                f"то есть {fmt(server_cost(expected, base) / expected, 3)} ₽ на задачу.", "",
            "## Чувствительность к допущениям", "",
            "| Сценарий | Постоянные, ₽ в месяц | Предел, задач в месяц | Стоимость задачи при полной загрузке, ₽ |", "|---|---|---|---|"]
    best_published = 2707
    scenarios = [
        ("Базовый", base),
        (f"Пропускная способность {fmt(best_published)} ток/с (опубликованный пик)", server_model(server, usd_rub, *tokens, output_tps=best_published)),
        ("Сервер за 500 000 ₽ (допущение: самостоятельная сборка), пропускная способность та же",
         server_model(server, usd_rub, *tokens, hardware_rub=500_000)),
        (f"Сервер за 500 000 ₽, {fmt(best_published)} ток/с, без затрат на обслуживание",
         server_model(server, usd_rub, *tokens, hardware_rub=500_000, output_tps=best_published, maintenance_rub=0)),
    ]
    for name, model in scenarios:
        out.append(f"| {name} | {fmt(model['fixed_total'])} | {fmt(model['capacity'])} | "
                   f"{fmt(model['fixed_total'] / model['capacity'] + model['variable_per_task'], 5)} |")
    out += ["", f"Для сравнения: `{open_key}` по API стоит {fmt(api[open_key], 5)} ₽ на задачу, "
                f"самый дешёвый вариант по API (`{cheapest_key}`) — {fmt(api[cheapest_key], 5)} ₽.", ""]
    (HERE / "server.md").write_text("\n".join(out), encoding="utf-8")

    draw_chart(api, api_fixed, base, expected, crossings, open_key)
    print(f"Предел одного сервера: {fmt(base['capacity'])} задач в месяц, постоянные затраты {fmt(base['fixed_total'])} ₽")
    print("Расчёт сервера: evaluation/economics/server.md")
    print("График: evaluation/economics/breakeven.png")


def spread_labels(points: list[tuple[float, str]], min_ratio: float = 1.42) -> list[tuple[float, float, str]]:
    """Разводит подписи у правого края по логарифмической оси, чтобы они не наезжали друг на друга."""
    placed = []
    for y, label in sorted(points):
        position = y if not placed else max(y, placed[-1][1] * min_ratio)
        placed.append((y, position, label))
    return placed


def draw_chart(api: dict, api_fixed: float, base: dict, expected: float, crossings: dict, open_key: str) -> None:
    plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 10, "text.color": TEXT,
                         "axes.labelcolor": TEXT, "xtick.color": TEXT_SECONDARY, "ytick.color": TEXT_SECONDARY})
    fig, ax = plt.subplots(figsize=(12, 7), dpi=160, facecolor=SURFACE)
    ax.set_facecolor(SURFACE)
    ax.set_xscale("log")
    ax.set_yscale("log")

    x = np.unique(np.concatenate([
        np.logspace(math.log10(X_MIN), math.log10(X_MAX), 600),
        [n * base["capacity"] * f for n in range(1, math.ceil(X_MAX / base["capacity"]) + 1) for f in (1.0, 1.000001)],
    ]))
    x = x[(x >= X_MIN) & (x <= X_MAX)]

    end_labels = []
    drawn: list[tuple[float, int]] = []
    for (key, variable), color in zip(api.items(), SERIES_COLORS):
        y = api_fixed + variable * x
        # Линия, почти совпадающая с уже нарисованной, идёт под ней и шире, чтобы были видны обе.
        twin = next((index for value, index in drawn if abs(variable / value - 1) < 0.05), None)
        ax.plot(x, y, color=color, linewidth=2 if twin is None else 5, solid_capstyle="round",
                label=f"{key} по API", zorder=3 if twin is None else 2.5)
        if twin is None:
            drawn.append((variable, len(end_labels)))
            end_labels.append((y[-1], f"{key} по API"))
        else:
            end_labels[twin] = (end_labels[twin][0], end_labels[twin][1].replace(" по API", "") + f" и {key} по API\n(линии почти совпадают)")
    server_y = np.array([server_cost(v, base) for v in x])
    ax.plot(x, server_y, color=SERVER_COLOR, linewidth=2, solid_joinstyle="round",
            label="gpt-oss-20b на своём сервере", zorder=4)
    end_labels.append((server_y[-1], "свой сервер"))

    # Продолжение линии одного сервера за предел мощности: показывает, где он окупился бы.
    crossing = crossings.get(open_key)
    if crossing and base["capacity"] < crossing < X_MAX:
        tail = np.logspace(math.log10(base["capacity"]), math.log10(crossing), 50)
        ax.plot(tail, base["fixed_total"] + base["variable_per_task"] * tail, color=SERVER_COLOR,
                linewidth=1, alpha=0.55, zorder=2)
        y_cross = base["fixed_total"] + base["variable_per_task"] * crossing
        ax.plot([crossing], [y_cross], marker="o", markersize=9, markerfacecolor=SURFACE,
                markeredgecolor=SERVER_COLOR, markeredgewidth=2, zorder=5)
        ax.annotate(f"Один сервер сравнялся бы с {open_key}\nпо API при {short(round(crossing, -5))} задач —\nэто выше его предела",
                    xy=(crossing, y_cross), xytext=(base["capacity"] * 1.25, y_cross * 0.13), fontsize=9, color=TEXT, ha="left", va="top",
                    arrowprops={"arrowstyle": "-", "color": TEXT_SECONDARY, "linewidth": 0.8})

    # Точки пересечения в пределах мощности, если они есть.
    for (key, variable), color in zip(api.items(), SERIES_COLORS):
        for start, _ in cheaper_ranges(api_fixed, variable, base):
            if start > X_MIN:
                ax.plot([start], [server_cost(start, base)], marker="o", markersize=9, markerfacecolor=color,
                        markeredgecolor=SURFACE, markeredgewidth=2, zorder=6)
                ax.annotate(f"сервер дешевле {key}\nот {short(round(start, -4))} задач", xy=(start, server_cost(start, base)),
                            xytext=(8, -26), textcoords=OFFSET, fontsize=9, color=TEXT)

    y_min, y_max = 300, max(server_y[-1], max(e[0] for e in end_labels)) * 3
    for value, label, align in ((expected, f"Ожидаемая нагрузка\n{fmt(expected)} задач в месяц", "left"),
                                (base["capacity"], f"Предел одного сервера\n{short(round(base['capacity'], -4))} задач в месяц", "left")):
        ax.axvline(value, color=TEXT_SECONDARY, linewidth=1.5, linestyle=(0, (6, 4)), zorder=1)
        ax.text(value * 1.12, y_max * 0.78, label, fontsize=9, color=TEXT, ha=align, va="top")

    # Значения при ожидаемой нагрузке.
    cheapest = min(api.values())
    ax.plot([expected], [api_fixed + cheapest * expected], marker="o", markersize=8, markerfacecolor=TEXT,
            markeredgecolor=SURFACE, markeredgewidth=2, zorder=6)
    ax.annotate(f"API: {fmt(api_fixed + cheapest * expected)}–{fmt(api_fixed + max(api.values()) * expected)} ₽",
                xy=(expected, api_fixed + cheapest * expected), xytext=(-10, -18), textcoords=OFFSET,
                fontsize=9, color=TEXT, ha="right")
    ax.plot([expected], [server_cost(expected, base)], marker="o", markersize=8, markerfacecolor=SERVER_COLOR,
            markeredgecolor=SURFACE, markeredgewidth=2, zorder=6)
    ax.annotate(f"свой сервер: {fmt(server_cost(expected, base))} ₽", xy=(expected, server_cost(expected, base)),
                xytext=(-10, 8), textcoords=OFFSET, fontsize=9, color=TEXT, ha="right")

    for y, position, label in spread_labels(end_labels):
        ax.annotate(label, xy=(X_MAX, y), xytext=(X_MAX * 1.25, position), fontsize=9, color=TEXT, va="center",
                    annotation_clip=False, arrowprops={"arrowstyle": "-", "color": GRID, "linewidth": 0.8})

    ax.set_xlim(X_MIN, X_MAX)
    ax.set_ylim(y_min, y_max)
    ax.xaxis.set_major_locator(FixedLocator([10 ** p for p in range(3, 9)]))
    ax.yaxis.set_major_locator(FixedLocator([10 ** p for p in range(3, 8)]))
    ax.xaxis.set_minor_locator(NullLocator())
    ax.yaxis.set_minor_locator(NullLocator())
    ax.xaxis.set_major_formatter(FuncFormatter(short))
    ax.yaxis.set_major_formatter(FuncFormatter(short))
    ax.grid(True, which="major", color=GRID, linewidth=1)
    ax.set_axisbelow(True)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color(GRID)
    ax.tick_params(length=0)
    ax.set_xlabel("Решённых задач в месяц (логарифмическая шкала)")
    ax.set_ylabel("Полные расходы за месяц, ₽ (логарифмическая шкала)")
    fig.suptitle("Расходы за месяц: модели по API и собственный сервер", x=0.085, y=0.975, ha="left",
                 fontsize=14, fontweight="bold", color=TEXT)
    server_wins = any(cheaper_ranges(api_fixed, variable, base) for variable in api.values())
    subtitle = ("Сервер дешевле части вариантов по API только при отмеченной нагрузке" if server_wins
                else "API дешевле собственного сервера при любой нагрузке, включая покупку дополнительных серверов")
    ax.set_title(subtitle, loc="left", fontsize=10.5, color=TEXT_SECONDARY, pad=12)
    ax.legend(loc="upper left", frameon=False, fontsize=9, labelcolor=TEXT)
    fig.subplots_adjust(left=0.085, right=0.8, top=0.88, bottom=0.09)
    fig.savefig(HERE / "breakeven.png", facecolor=SURFACE)
    plt.close(fig)


if __name__ == "__main__":
    main()
