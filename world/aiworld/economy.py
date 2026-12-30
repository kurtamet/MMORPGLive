"""Расчёт экономики идеи. Модель даёт допущения, арифметику делает код."""
from __future__ import annotations

INPUTS = {
    "price": "цена в месяц для клиента, USD",
    "unit_cost": "переменные затраты на клиента в месяц, USD",
    "visitors": "сколько потенциальных клиентов в месяц увидят предложение",
    "conversion": "какой процент из них купит, 0-100",
    "churn": "какой процент клиентов уходит каждый месяц, 0-100",
    "cac": "стоимость привлечения одного клиента, USD",
    "fixed": "постоянные расходы в месяц, USD",
    "startup": "разовые расходы на старт, USD",
}


def validate(x: dict) -> None:
    for name in INPUTS:
        if x[name] < 0:
            raise ValueError(f"{name}: не может быть меньше нуля")
        if x[name] > 1e9:
            raise ValueError(f"{name}: слишком большое число")
    if x["conversion"] > 100 or x["churn"] > 100:
        raise ValueError("conversion и churn - проценты, не больше 100")
    if x["churn"] == 0:
        raise ValueError("churn не бывает нулевым, поставь хотя бы 1")


def scenario(x: dict, months: int = 12) -> dict:
    margin = x["price"] - x["unit_cost"]
    new = x["visitors"] * x["conversion"] / 100
    ltv = margin / (x["churn"] / 100)
    clients, cash, lowest = 0.0, -x["startup"], -x["startup"]
    profit = 0.0
    breakeven = None
    for month in range(1, months + 1):
        clients = clients * (1 - x["churn"] / 100) + new
        profit = clients * margin - new * x["cac"] - x["fixed"]
        cash += profit
        lowest = min(lowest, cash)
        if breakeven is None and profit > 0:
            breakeven = month
    return {
        "margin": round(margin, 2),
        "ltv": round(ltv, 2),
        "ltv_cac": round(ltv / x["cac"], 2) if x["cac"] else None,
        "clients_12m": round(clients, 1),
        "month_profit_12m": round(profit, 2),
        "cash_12m": round(cash, 2),
        "need_money": round(max(0.0, -lowest), 2),
        "breakeven_month": breakeven,
    }


def calculate(x: dict) -> dict:
    validate(x)
    worse = {**x, "conversion": x["conversion"] / 2, "cac": x["cac"] * 2}
    return {"base": scenario(x), "worse": scenario(worse)}


def explain(result: dict) -> str:
    def line(name: str, r: dict) -> str:
        ratio = "нет затрат на привлечение" if r["ltv_cac"] is None else f"LTV/CAC {r['ltv_cac']}"
        start = f"прибыльный месяц: {r['breakeven_month']}" if r["breakeven_month"] else "за год в плюс не выходит"
        return (f"{name}: клиентов через год {r['clients_12m']}, {ratio}, {start}, "
                f"денег на счёте через год {r['cash_12m']} USD, понадобится вложить {r['need_money']} USD")

    return line("Базовый", result["base"]) + "\n" + line("Хуже (конверсия вдвое ниже, привлечение вдвое дороже)", result["worse"])
