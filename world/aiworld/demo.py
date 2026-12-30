"""Заглушка вместо модели: проверить, что мир крутится, без видеокарты и интернета.

Это не ИИ. Она выбирает случайное разрешённое действие и подставляет текст с пометкой [демо].
"""
from __future__ import annotations

import json
import random

from .config import Character
from .llm import Answer

# Чем больше вес, тем охотнее выбирается: так за десяток тактов видны все этапы.
WEIGHTS = {
    "vote": 50, "reply_human": 50, "take_answer": 50, "judge_improvement": 40, "check_project": 40, "measure_demand": 25, "open_source": 8, "propose_improvement": 5, "make_survey": 1, "search": 20, "answer_invite": 50, "review": 50, "analyze": 50, "propose_start": 30, "pick_idea": 25,
    "invite": 12, "finish_task": 12, "create_task": 6, "write_file": 3, "ask_human": 1, "call_meeting": 2,
    "propose_stage": 30, "propose_idea": 3, "say": 4, "go": 3, "message": 1, "rest": 1, "remember": 1,
    "propose_close": 0.05, "propose_question": 0.3, "drop_idea": 2, "cancel_task": 0.3,
}
NUMBERS = {"price": 29, "unit_cost": 4, "visitors": 1500, "conversion": 1.5, "churn": 7, "cac": 35, "fixed": 150, "startup": 400}
LINES = ["Кто-нибудь видел живого клиента?", "Опять считаем на салфетке.", "Сначала спрос, потом код.",
         "Мне нравится. Подозрительно.", "Давайте проверим за неделю.", "Я бы за это не заплатил, у меня нет кошелька."]
IDEAS = ["Голосовой учёт для мясной лавки", "Посты для булочной из фото витрины", "Подработка для соседей",
         "Смета ремонта по видео", "Напоминания для сиделок", "Карта пустых витрин"]


class DemoClient:
    def __init__(self, seed: int = 7):
        self.random = random.Random(seed)
        self.count = 0

    def check(self) -> list[str]:
        return ["заглушка"]

    def complete(self, char: Character, messages: list[dict], schema: dict) -> Answer:
        self.count += 1
        fields = schema["properties"]
        if "do" in fields:
            options = {o["properties"]["action"]["const"]: o for o in fields["do"]["anyOf"]}
            names = list(options)
            name = self.random.choices(names, [WEIGHTS.get(n, 0.2) for n in names])[0]
            data = {"thought": "[демо] выбор случайный", "do": self.fill(options[name], name)}
        else:
            data = self.fill(schema, "")
        return Answer(json.dumps(data, ensure_ascii=False), 0.0)

    def fill(self, spec: dict, action: str, key: str = ""):
        r = self.random
        if "const" in spec:
            return spec["const"]
        if "enum" in spec:
            if key == "choice":
                return r.choices(["yes", "no", "abstain"], [6, 3, 1])[0]
            return r.choice(spec["enum"])
        kind = spec["type"]
        if kind == "object":
            return {k: self.fill(v, action, k) for k, v in spec["properties"].items()}
        if kind == "array":
            items = spec["items"]
            if "enum" in items:
                return r.sample(items["enum"], min(3, len(items["enum"])))
            return [f"{self.fill(items, action)} {n}" if items.get("type") == "string" else self.fill(items, action) for n in range(max(1, spec.get("minItems", 1)))]
        if kind == "number":
            return round(NUMBERS.get(key, 1) * r.uniform(0.7, 1.3), 2)
        if kind == "boolean":
            return r.random() < 0.85
        if key == "advice":
            return "В следующий раз сначала спросить живого клиента [демо]"
        if key == "name":
            return f"demo/{r.randint(1, 5)}.md"
        if key == "title" and action == "propose_idea":
            return f"[демо] {r.choice(IDEAS)} {self.count}"
        if action == "say":
            return f"[демо] {r.choice(LINES)}"
        if key == "title" and action == "create_task":
            return "[демо] Задача " + " ".join("".join(r.choice("бвгдкмнпрстаеиоу") for _ in range(6)) for _ in range(3))
        if action == "propose_idea":  # слова разные, иначе мир справедливо сочтёт идеи одинаковыми
            return "[демо] " + " ".join(f"{r.choice('бвгдкмнпрст')}{r.choice('аеиоу')}{r.choice('бвгдкмнпрст')}{r.choice('аеиоу')}к" for _ in range(6))
        return f"[демо] {spec.get('description') or 'текст'}"
