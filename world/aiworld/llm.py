"""Обращение к модели. Один ответ - один JSON-объект по заданной схеме."""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from dataclasses import dataclass

from .config import Character


class ModelDown(Exception):
    """Сервер модели недоступен: мир ждёт, а не теряет ходы."""


class BadAnswer(Exception):
    """Сервер ответил, но ответом нельзя воспользоваться. Сам ответ сохраняем для разбора."""

    def __init__(self, reason: str, answer: Answer | None = None):
        super().__init__(reason)
        self.answer = answer


@dataclass
class Answer:
    text: str
    seconds: float
    tokens_in: int = 0
    tokens_out: int = 0


class Client:
    def __init__(self, settings: dict):
        self.settings = settings
        self.base = settings["url"].rstrip("/")
        self._adapters: dict[str, int] | None = None

    def adapter(self, name: str) -> int:
        """Номер адаптера llama.cpp по имени файла: порядок файлов в командной строке может меняться."""
        if self._adapters is None:
            root = self.base.removesuffix("/v1")
            self._adapters = {a["path"].rpartition("/")[2]: a["id"] for a in self._request(root + "/lora-adapters", None, 15)}
        if name not in self._adapters:
            raise ModelDown(f"сервер модели запущен без адаптера {name}")
        return self._adapters[name]

    def body(self, char: Character, messages: list[dict], schema: dict) -> dict:
        s = self.settings
        body = {
            "model": s["model"],
            "messages": messages,
            "temperature": s.get("temperature", 0.8) if char.temperature is None else char.temperature,
            "max_tokens": s.get("max_tokens", 4000),
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": "turn", "strict": True, "schema": schema},
            },
            **s.get("extra", {}),
        }
        kind = s.get("lora", "none")
        if char.lora is not None and kind == "llamacpp":
            body["lora"] = [{"id": self.adapter(char.lora), "scale": char.lora_scale}]
        elif kind == "llamacpp":
            body["lora"] = []  # без этого сервер применит ко всем адаптеры из командной строки
        elif char.lora is not None and kind == "vllm":
            body["model"] = char.lora
        return body

    def _request(self, url: str, body: dict | None, timeout: float):
        headers = {"Content-Type": "application/json"}
        if name := self.settings.get("api_key_env"):
            if not os.environ.get(name):
                raise ModelDown(f"не задана переменная окружения {name} с ключом")
            headers["Authorization"] = "Bearer " + os.environ[name]
        data = None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(url, data, headers)
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return json.load(response)
        except urllib.error.HTTPError as e:
            detail = e.read(500).decode("utf-8", "replace")
            # 400/413/422 - дело в самом запросе; остальное (ключ, лимит, перегрузка) пройдёт со временем
            error = BadAnswer if e.code in (400, 413, 422) else ModelDown
            raise error(f"HTTP {e.code}: {detail}") from e
        except (OSError, json.JSONDecodeError) as e:
            raise ModelDown(str(e)) from e

    def complete(self, char: Character, messages: list[dict], schema: dict) -> Answer:
        started = time.monotonic()
        data = self._request(self.base + "/chat/completions", self.body(char, messages, schema), self.settings.get("timeout", 600))
        try:
            choice = data["choices"][0]
            text = choice["message"]["content"] or ""
        except (KeyError, IndexError, TypeError) as e:
            raise BadAnswer(f"непонятный ответ сервера: {str(data)[:300]}") from e
        usage = data.get("usage") or {}
        if not text.strip():  # часть серверов кладёт ответ в поле для рассуждений
            text = choice["message"].get("reasoning_content") or ""
        if text.strip() and not text.lstrip().startswith("{") and "{" in text:
            text = text[text.index("{"):]
        answer = Answer(text, time.monotonic() - started, usage.get("prompt_tokens") or 0, usage.get("completion_tokens") or 0)
        if choice.get("finish_reason") == "length":
            raise BadAnswer("ответ оборван по длине, пиши короче", answer)
        return answer

    def check(self) -> list[str]:
        return [m["id"] for m in self._request(self.base + "/models", None, 15).get("data", [])]
