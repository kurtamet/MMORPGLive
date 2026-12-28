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
        model = char.lora if char.lora is not None and s.get("server") == "vllm" else s["model"]
        return {
            "model": model,
            "messages": messages,
            "temperature": self.temperature(char),
            "max_tokens": s.get("max_tokens", 4000),
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": "turn", "strict": True, "schema": schema},
            },
            **s.get("extra", {}),
        }

    def temperature(self, char: Character) -> float:
        return self.settings.get("temperature", 0.8) if char.temperature is None else char.temperature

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
        if self.settings.get("server") == "llamacpp":
            return self.complete_llamacpp(char, messages, schema)
        started = time.monotonic()
        data = self._request(self.base + "/chat/completions", self.body(char, messages, schema), self.settings.get("timeout", 600))
        try:
            choice = data["choices"][0]
            text = choice["message"].get("content") or choice["message"].get("reasoning_content") or ""
        except (KeyError, IndexError, TypeError, AttributeError) as e:
            raise BadAnswer(f"непонятный ответ сервера: {str(data)[:300]}") from e
        usage = data.get("usage") or {}
        return self.finished(Answer(text, time.monotonic() - started, usage.get("prompt_tokens") or 0,
                                    usage.get("completion_tokens") or 0), choice.get("finish_reason") == "length")

    def complete_llamacpp(self, char: Character, messages: list[dict], schema: dict) -> Answer:
        """Через чат llama.cpp Gemma 4 иногда начинает с рассуждений или с ```json, и схема на них не действует.

        Поэтому берём у сервера готовый текст запроса и просим продолжить его: так схема работает с первого знака.
        """
        s, root = self.settings, self.base.removesuffix("/v1")
        started = time.monotonic()
        prompt = self._request(root + "/apply-template", {"messages": messages, **s.get("extra", {})}, 60)["prompt"]
        data = self._request(root + "/completion", {
            "prompt": prompt, "json_schema": schema, "n_predict": s.get("max_tokens", 4000),
            "temperature": self.temperature(char),
            # пустой список важен: иначе сервер применит ко всем адаптеры из командной строки
            "lora": [] if char.lora is None else [{"id": self.adapter(char.lora), "scale": char.lora_scale}],
        }, s.get("timeout", 600))
        if "content" not in data:
            raise BadAnswer(f"непонятный ответ сервера: {str(data)[:300]}")
        return self.finished(Answer(data["content"], time.monotonic() - started, data.get("tokens_evaluated") or 0,
                                    data.get("tokens_predicted") or 0), data.get("stop_type") == "limit")

    @staticmethod
    def finished(answer: Answer, cut: bool) -> Answer:
        if cut:
            raise BadAnswer("ответ оборван по длине, пиши короче", answer)
        return answer

    def check(self) -> list[str]:
        return [m["id"] for m in self._request(self.base + "/models", None, 15).get("data", [])]
