"""Платная помощь извне: сильные модели и данные о спросе. Каждый доллар учтён, лимит проверяется до запроса.

DeepSeek и Claude говорят на одном протоколе (Messages API), поэтому клиент один. Ключи лежат в keys.env, вне git.
"""
from __future__ import annotations

import base64
import json
import os
import urllib.error
import urllib.request
from datetime import date
from pathlib import Path

from .store import Store, now

SEARCH_TOKENS = 15_000  # с запасом: столько текста один поиск может добавить в запрос
MAX_PAUSES = 3


class ExpertError(ValueError):
    """Помощь сейчас недоступна: нет ключа, кончился лимит, сервер не ответил."""


class Unsure(ExpertError):
    """Связь оборвалась, и неизвестно, взяли ли деньги."""


def load_keys(path: Path) -> list[str]:
    """Строки ИМЯ=значение. То, что уже задано в окружении, важнее файла."""
    if not path.exists():
        return []
    names = []
    for line in path.read_text("utf-8").splitlines():
        name, eq, value = line.strip().partition("=")
        if eq and value.strip() and not name.startswith("#"):
            os.environ.setdefault(name.strip(), value.strip().strip("\"'"))
            names.append(name.strip())
    return names


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None  # ключ не должен уйти на другой адрес


def post(url: str, headers: dict, body, timeout: float) -> dict:
    if not url.startswith("https://"):
        raise ExpertError("ключи отправляем только по https")
    request = urllib.request.Request(url, None if body is None else json.dumps(body).encode(),
                                     {"Content-Type": "application/json", **headers})
    try:
        with urllib.request.build_opener(_NoRedirect).open(request, timeout=timeout) as response:
            return json.load(response)
    except urllib.error.HTTPError as e:
        raise ExpertError(f"HTTP {e.code}: {e.read(300).decode('utf-8', 'replace')}") from e
    except (OSError, ValueError) as e:
        raise Unsure(f"нет ответа: {str(e)[:200]}") from e


class Experts:
    def __init__(self, settings: dict, store: Store):
        self.settings = settings
        self.store = store

    def ready(self, name: str) -> bool:
        s = self.settings.get(name)
        return bool(s) and s.get("enabled", True) and all(os.environ.get(k) for k in s["keys"])

    # --- деньги ---

    def spent(self, name: str | None = None) -> float:
        """По имени - за сегодня, без имени - всё за месяц."""
        if name:
            return self.store.value("SELECT coalesce(sum(usd),0) FROM spend WHERE expert=? AND day=?", name, date.today().isoformat())
        return self.store.value("SELECT coalesce(sum(usd),0) FROM spend WHERE day LIKE ?", date.today().isoformat()[:7] + "%")

    def afford(self, name: str, usd: float) -> None:
        """Сначала самая плохая цена, потом запрос. Так лимит нельзя перескочить дорогим ответом."""
        if self.spent(name) + usd > self.settings[name]["usd_per_day"]:
            raise ExpertError(f"дневной лимит «{name}» исчерпан, завтра снова можно")
        if self.spent() + usd > self.settings["usd_per_month"]:
            raise ExpertError("месячный лимит трат исчерпан")

    def record(self, name: str, purpose: str, usd: float) -> None:
        self.store.add("spend", expert=name, purpose=purpose[:200], usd=round(usd, 6), tick=self.store.tick, day=date.today().isoformat(), at=now())

    def price(self, name: str, tokens_in: int, tokens_out: int, searches: int) -> float:
        s = self.settings[name]
        return (tokens_in * s["usd_in"] + tokens_out * s["usd_out"]) / 1e6 + searches * s.get("usd_per_search", 0)

    # --- сильная модель ---

    def ask(self, name: str, purpose: str, system: str, question: str, schema: dict | None = None, searches: int = 0) -> dict:
        """Возвращает text и sources. searches - сколько раз модели можно поискать в интернете."""
        if not self.ready(name):
            raise ExpertError(f"«{name}» не подключён: нет ключа")
        s = self.settings[name]
        body = {"model": s["model"], "max_tokens": s["max_tokens"], "system": system, **s.get("extra", {})}
        if searches:
            body["tools"] = [{"type": s["search_tool"], "name": s["search_name"], **({"max_uses": searches} if s.get("search_limit") else {})}]
        if schema:
            body["output_config"] = {**body.get("output_config", {}), "format": {"type": "json_schema", "schema": schema}}
        headers = {"x-api-key": os.environ[s["keys"][0]], "anthropic-version": "2026-10-21"}
        messages, blocks = [{"role": "user", "content": question}], []
        for _ in range(MAX_PAUSES):
            size = len(json.dumps(messages, ensure_ascii=False)) + len(system)
            worst = self.price(name, size // 2 + searches * SEARCH_TOKENS, s["max_tokens"], searches)
            self.afford(name, worst)
            try:
                data = post(s["url"].rstrip("/") + "/v1/messages", headers, {**body, "messages": messages}, s.get("timeout", 600))
            except Unsure:
                self.record(name, purpose + " (ответ потерян, записано по максимуму)", worst)
                raise
            usage = data.get("usage") or {}
            # чтение из кэша дешевле, но считаем по полной цене: ошибаться лучше в эту сторону
            tokens = sum(usage.get(k) or 0 for k in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"))
            made = (usage.get("server_tool_use") or {}).get("web_search_requests") or 0
            self.record(name, purpose, self.price(name, tokens, usage.get("output_tokens") or 0, made))
            blocks += data.get("content") or []
            if data.get("stop_reason") != "pause_turn":
                break
            messages.append({"role": "assistant", "content": data["content"]})  # поиск не закончен: продолжаем с того же места
            if data.get("container"):
                body["container"] = data["container"]["id"]
        if data.get("stop_reason") not in ("end_turn", "stop_sequence"):
            raise ExpertError(f"ответ не закончен: {data.get('stop_reason')}")
        texts = [b["text"] for b in blocks if b.get("type") == "text" and b.get("text")]
        if not texts:
            raise ExpertError("пустой ответ")
        return {"text": texts[-1] if schema else "".join(texts).strip(), "sources": sources(blocks), "model": s["model"]}

    # --- спрос ---

    def volumes(self, words: list[str], country: int, language: str) -> list[dict]:
        """Сколько раз в месяц ищут каждую фразу в Google: данные Google Ads через DataForSEO."""
        name = "demand"
        if not self.ready(name):
            raise ExpertError("точное число запросов недоступно: нет ключа DataForSEO")
        s = self.settings[name]
        login = ":".join(os.environ[k] for k in s["keys"])
        self.afford(name, s["usd_per_request"])
        task = {"keywords": [w.lower()[:80] for w in words], "language_code": language, **({"location_code": country} if country else {})}
        try:
            data = post(s["url"], {"Authorization": "Basic " + base64.b64encode(login.encode()).decode()}, [task], 60)
        except Unsure:
            self.record(name, "спрос (ответ потерян)", s["usd_per_request"])
            raise
        self.record(name, "спрос: " + ", ".join(words), data.get("cost") or 0)
        task = (data.get("tasks") or [{}])[0]
        if task.get("status_code") != 20000:
            raise ExpertError(f"DataForSEO: {task.get('status_message') or data.get('status_message')}")
        return task.get("result") or []


def sources(blocks: list[dict]) -> list[dict]:
    found = {}
    for b in blocks:
        content = b.get("content") if b.get("type") == "web_search_tool_result" else b.get("citations")
        for x in content if isinstance(content, list) else []:  # ошибка поиска приходит объектом, а не списком
            url = str(x.get("url") or "")
            if url.startswith(("http://", "https://")) and url not in found:
                found[url] = {"title": x.get("title") or url, "url": url, "summary": (x.get("snippet") or "")[:600]}
    return list(found.values())
