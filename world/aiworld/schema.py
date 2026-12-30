"""Описание параметров действий: JSON Schema для модели и проверка её ответа.

Проверяем сами, даже если сервер обещает следовать схеме: не все серверы это делают.
"""
from __future__ import annotations

import math
import re


def text(hint: str, limit: int | None = 700) -> dict:
    """Предел длины не даёт маленькой модели зациклиться посреди фразы и сжечь минуты."""
    spec = {"type": "string", "description": hint}
    return spec if limit is None else {**spec, "maxLength": limit}


def number(hint: str) -> dict:
    return {"type": "number", "description": hint}


def choice(options, hint: str = "") -> dict:
    return {"enum": list(options), "description": hint}


def many(options, hint: str = "", limit: int = 8, least: int = 0) -> dict:
    return {"type": "array", "items": {"enum": list(options)}, "minItems": least, "maxItems": limit, "description": hint}


def lines(hint: str, least: int = 1, limit: int = 8, size: int = 200) -> dict:
    return {"type": "array", "items": text("", size), "minItems": least, "maxItems": limit, "description": hint}


def flag(hint: str) -> dict:
    return {"type": "boolean", "description": hint}


def obj(properties: dict) -> dict:
    return {"type": "object", "properties": properties, "required": list(properties), "additionalProperties": False}


def turn_schema(actions: dict[str, dict]) -> dict:
    options = [obj({"action": {"const": name}, **params}) for name, params in actions.items()]
    return obj({"thought": text("что ты думаешь, одно короткое предложение", limit=450), "do": {"anyOf": options}})


def check(value, spec: dict, path: str = "") -> None:
    """Бросает ValueError с понятным модели объяснением."""
    where = path or "ответ"
    if "const" in spec:
        if value != spec["const"]:
            raise ValueError(f"{where}: должно быть {spec['const']!r}")
    elif "enum" in spec:
        if isinstance(value, bool) or value not in spec["enum"]:
            raise ValueError(f"{where}: можно только одно из {spec['enum']}")
    elif spec["type"] == "string":
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{where}: нужен непустой текст")
        if "maxLength" in spec and value.endswith(" "):
            raise ValueError(f"{where}: текст обрывается. Внутри текста ставь кавычки «ёлочки», а не \"")
        if "pattern" in spec and not re.search(spec["pattern"], value):
            raise ValueError(f"{where}: не по образцу, нужно: {spec['description']}")
        if len(value) > spec.get("maxLength", len(value)):
            raise ValueError(f"{where}: длиннее {spec['maxLength']} знаков, сократи")
    elif spec["type"] == "number":
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise ValueError(f"{where}: нужно число")
    elif spec["type"] == "boolean":
        if not isinstance(value, bool):
            raise ValueError(f"{where}: нужно true или false")
    elif spec["type"] == "array":
        if not isinstance(value, list):
            raise ValueError(f"{where}: нужен список")
        if not spec.get("minItems", 0) <= len(value) <= spec.get("maxItems", len(value)):
            raise ValueError(f"{where}: в списке должно быть от {spec.get('minItems', 0)} до {spec.get('maxItems', 'любого числа')}")
        for i, item in enumerate(value):
            check(item, spec["items"], f"{where}[{i}]")
    elif spec["type"] == "object":
        if not isinstance(value, dict):
            raise ValueError(f"{where}: нужен объект")
        missing = [k for k in spec["required"] if k not in value]
        if missing:
            raise ValueError(f"{where}: не хватает {', '.join(missing)}")
        for key, item in value.items():
            if key not in spec["properties"]:
                raise ValueError(f"{where}: лишнее поле {key}")
            check(item, spec["properties"][key], f"{path}.{key}" if path else key)
