"""Связь с внешним миром: только чтение лент и найденных страниц, плюс песочница для кода.

Персонажи не могут ничего публиковать, отправлять или оплачивать. Адреса они тоже не сочиняют:
открыть можно лишь то, что пришло из ленты или поиска.
"""
from __future__ import annotations

import html
import ipaddress
import json
import os
import re
import shutil
import socket
import subprocess
import urllib.parse
import urllib.request
import uuid
import xml.etree.ElementTree as ET
from datetime import date, timedelta
from html.parser import HTMLParser
from pathlib import Path

AGENT = "Mozilla/5.0 (compatible; feed-reader/1.0)"
MAX_BYTES = 2_000_000


def assert_public(url: str) -> None:
    parts = urllib.parse.urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ValueError("открываются только http и https")
    for info in socket.getaddrinfo(parts.hostname, parts.port or 443):
        if not ipaddress.ip_address(info[4][0].split("%")[0]).is_global:
            raise ValueError("адрес ведёт во внутреннюю сеть")


class _Redirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        assert_public(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch(url: str, trusted: bool = False) -> bytes:
    """trusted - адрес из config.toml, он может быть и локальным (свой SearXNG)."""
    if not trusted:
        assert_public(url)
    opener = urllib.request.build_opener() if trusted else urllib.request.build_opener(_Redirects)
    request = urllib.request.Request(url, headers={"User-Agent": AGENT, "Accept": "*/*"})
    with opener.open(request, timeout=20) as response:
        return response.read(MAX_BYTES)


class _Text(HTMLParser):
    SKIP = {"script", "style", "noscript", "svg", "nav", "header", "footer", "form", "template"}

    def __init__(self):
        super().__init__()
        self.depth = 0
        self.parts: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self.depth += 1
        elif tag in ("p", "br", "li", "h1", "h2", "h3", "div", "tr"):
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in self.SKIP and self.depth:
            self.depth -= 1

    def handle_data(self, data):
        if not self.depth:
            self.parts.append(data)


def to_text(markup: str) -> str:
    parser = _Text()
    parser.feed(markup)
    text = re.sub(r"[ \t\xa0]+", " ", "".join(parser.parts))
    return re.sub(r"\s*\n\s*", "\n", text).strip()


def parse_feed(data: bytes) -> list[dict]:
    """RSS 2.0, RSS 1.0 (arXiv и подобные) и Atom."""
    root = ET.fromstring(data)
    items = []
    for node in root.iter():
        if node.tag.rpartition("}")[2] not in ("item", "entry"):
            continue
        found = {"title": "", "url": "", "summary": ""}
        for child in node:
            tag = child.tag.rpartition("}")[2]
            value = "".join(child.itertext()).strip()
            if tag == "title":
                found["title"] = html.unescape(value)
            elif tag == "link":
                if child.get("rel", "alternate") == "alternate":
                    found["url"] = child.get("href") or value
            elif tag in ("description", "summary", "content") and not found["summary"]:
                found["summary"] = to_text(value)[:600]
        if found["title"] and found["url"].startswith(("http://", "https://")):
            items.append(found)
    return items


def read_feed(url: str) -> list[dict]:
    return parse_feed(fetch(url, trusted=True))


def search(base: str, query: str) -> list[dict]:
    """Свой SearXNG, если настроен. Иначе Hacker News и GitHub: ключ не нужен, а продукты-аналоги там видны."""
    if base:
        return search_web(base, query)
    # там ищут по совпадению всех слов: длинный запрос не находит ничего, короткий находит
    return search_open(query) or search_open(" ".join(query.split()[:2]))


def search_open(query: str) -> list[dict]:
    found, errors = [], []
    places = [
        ("https://hn.algolia.com/api/v1/search?" + urllib.parse.urlencode({"query": query, "tags": "story", "hitsPerPage": 6}), _hn),
        ("https://api.github.com/search/repositories?" + urllib.parse.urlencode({"q": query, "per_page": 5}), _github),
    ]
    for url, read in places:
        try:
            found += read(json.loads(fetch(url, trusted=True)))
        except (OSError, ValueError) as e:
            errors.append(e)
    if len(errors) == len(places):
        raise errors[0]
    return found


def _hn(data: dict) -> list[dict]:
    return [{"title": h.get("title") or "", "url": h.get("url") or f"https://news.ycombinator.com/item?id={h['objectID']}",
             "summary": f"Hacker News, {h.get('points') or 0} баллов, комментариев {h.get('num_comments') or 0}, {str(h.get('created_at'))[:10]}"}
            for h in data.get("hits", []) if h.get("title")]


def _github(data: dict) -> list[dict]:
    return [{"title": r["full_name"], "url": r["html_url"],
             "summary": f"GitHub, звёзд {r['stargazers_count']}. {(r.get('description') or '')[:400]}"} for r in data.get("items", [])]


def search_web(base: str, query: str) -> list[dict]:
    url = base.rstrip("/") + "/search?" + urllib.parse.urlencode({"q": query, "format": "json"})
    results = json.loads(fetch(url, trusted=True)).get("results", [])[:8]
    return [{"title": r.get("title") or r["url"], "url": r["url"], "summary": (r.get("content") or "")[:600]}
            for r in results if str(r.get("url", "")).startswith(("http://", "https://"))]


def wiki_views(word: str, language: str) -> tuple[str, int] | None:
    """Статья Википедии по теме и её просмотры за последний полный месяц. Это интерес к теме, а не спрос на продукт."""
    site = f"https://{language}.wikipedia.org/w/api.php?"
    found = json.loads(fetch(site + urllib.parse.urlencode(
        {"action": "query", "list": "search", "srsearch": word, "srlimit": 1, "format": "json"}), trusted=True))["query"]["search"]
    if not found:
        return None
    title = found[0]["title"]
    last = date.today().replace(day=1) - timedelta(days=1)
    url = ("https://wikimedia.org/api/rest_v1/metrics/pageviews/per-article/"
           f"{language}.wikipedia/all-access/user/{urllib.parse.quote(title.replace(' ', '_'), safe='')}/monthly/{last:%Y%m}0100/{last:%Y%m%d}00")
    return title, sum(x["views"] for x in json.loads(fetch(url, trusted=True)).get("items", []))


def read_page(url: str) -> str:
    return to_text(fetch(url).decode("utf-8", "replace"))


def safe_path(folder: Path, name: str) -> Path:
    """Путь к файлу внутри папки проекта. Наружу не выпускает."""
    if not re.fullmatch(r"[\w\-. /]{1,120}", name) or name.startswith("/"):
        raise ValueError("имя файла: буквы, цифры, точка, дефис, подчёркивание и / для подпапок")
    folder = folder.resolve()
    path = (folder / name).resolve()
    if path == folder or not path.is_relative_to(folder):
        raise ValueError("файл должен лежать внутри папки проекта")
    return path


def docker_ready() -> bool:
    if not shutil.which("docker"):
        return False
    try:
        return subprocess.run(["docker", "info"], capture_output=True, timeout=15).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def run_python(folder: Path, name: str, image: str, timeout: int) -> str:
    """Запуск файла в одноразовом контейнере: без сети, без прав, папка проекта только для чтения."""
    path = safe_path(folder, name)
    if not path.is_file():
        raise ValueError(f"нет файла {name}")
    container = f"aiworld-{uuid.uuid4().hex[:12]}"
    command = [
        "docker", "run", "--rm", "--name", container, "--network", "none", "--read-only", "--cap-drop", "ALL",
        "--security-opt", "no-new-privileges", "--user", f"{os.getuid()}:{os.getgid()}", "--memory", "512m", "--memory-swap", "512m",
        "--cpus", "1", "--pids-limit", "128", "--tmpfs", "/tmp:size=64m", "-e", "PYTHONDONTWRITEBYTECODE=1",
        "-v", f"{folder.resolve()}:/work:ro", "-w", "/work", image,
        # вывод режем внутри контейнера, чтобы бесконечная печать не съела память мира
        "sh", "-c", '{ timeout -s KILL "$2" python "$1" 2>&1; echo "код выхода: $?"; } | tail -c 6000', "sh",
        path.relative_to(folder.resolve()).as_posix(), str(timeout),
    ]
    try:
        done = subprocess.run(command, capture_output=True, timeout=timeout + 30)
    except subprocess.TimeoutExpired:
        subprocess.run(["docker", "kill", container], capture_output=True)
        return "песочница не ответила вовремя"
    out = done.stdout.decode("utf-8", "replace")
    if out.rstrip().endswith("код выхода: 137"):
        out += f"остановлено: дольше {timeout} секунд или не хватило памяти"
    if done.returncode:
        out += "\nпесочница: " + done.stderr.decode("utf-8", "replace")[-1000:]
    return out.strip()
