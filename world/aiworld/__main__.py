"""python -m aiworld run | check | export"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

from . import config as configs
from . import outside, web
from .engine import Engine, wait_forever
from .experts import ExpertError, Experts, load_keys
from .llm import BadAnswer, ModelDown
from .schema import obj, text
from .store import Store


def run(config, args) -> int:
    engine = Engine(config, demo=args.demo)
    if not args.demo and config.sandbox.get("enabled") and not engine.world.sandbox:
        print("Docker не запущен или не установлен: персонажи пишут код, но выполнять его не могут")
    server = None
    if not args.no_web:
        host, port = args.host or config.web["host"], args.port or config.web["port"]
        server = web.make_server(config, host, port)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        print(f"Пульт: http://{host}:{port}/#{web.token(config)}", flush=True)
    worker = threading.Thread(target=engine.run, args=(args.ticks,), daemon=True)
    worker.start()
    try:
        worker.join()
        if server:
            print("Такты закончились, пульт работает. Остановить: Ctrl+C", flush=True)
            wait_forever(engine)
    except KeyboardInterrupt:
        print("\nОстанавливаюсь, текущий ход доделается")
        engine.stop.set()
        worker.join(timeout=30)
    if server:
        server.shutdown()
    return 0


def check(config, args) -> int:
    """Проверка всего, от чего зависит запуск."""
    from .llm import Client
    good = True
    for name, settings in config.models.items():
        users = [c for c in config.characters.values() if c.model == name]
        if not users:
            continue
        client = Client(settings)
        try:
            print(f"модель {name}: на сервере {', '.join(client.check())}")
            schema = obj({"text": text("одно предложение по-русски о том, кто ты")})
            answer = client.complete(users[0], [{"role": "user", "content": "Представься. Ответь JSON с полем text."}], schema)
            speed = answer.tokens_out / answer.seconds if answer.seconds else 0
            print(f"  ответ за {answer.seconds:.1f} с, {speed:.0f} токенов/с: {json.loads(answer.text)['text'][:200]}")
        except (ModelDown, BadAnswer, ValueError, KeyError, TypeError) as e:
            good = False
            print(f"  НЕ РАБОТАЕТ: {e}")
    asked = set()
    for feed in sorted({f for c in config.characters.values() for f in c.feeds}):
        host = urlsplit(feed).hostname
        if host in asked:
            time.sleep(5)  # Reddit и другие отказывают, если спрашивать подряд
        asked.add(host)
        try:
            print(f"лента {feed}: материалов {len(outside.read_feed(feed))}")
        except (OSError, ValueError, SyntaxError) as e:
            print(f"лента {feed}: не читается ({e}); если так каждый раз, замените её в profile.toml")
    experts = Experts(config.experts, Store(config.data_dir / "world.db"))
    for name, title in (("helper", "советник и поиск"), ("judge", "проверка идей"), ("demand", "число запросов")):
        s = config.experts.get(name)
        if not s:
            continue
        if not experts.ready(name):
            print(f"{title}: не подключено, в keys.env нет {', '.join(s['keys'])}")
        elif name == "demand":
            print(f"{title}: ключ есть, проверится при первом измерении")
        else:
            try:
                experts.ask(name, "проверка связи", "Отвечай одним словом.", "Напиши слово «готово».")
                print(f"{title}: {s['model']} отвечает, сегодня потрачено {experts.spent(name):.4f} из {s['usd_per_day']} USD")
            except ExpertError as e:
                good = False
                print(f"{title}: НЕ РАБОТАЕТ: {e}")
    print("простой поиск: " + (config.search.get("url") or "Hacker News и GitHub; для всего интернета укажите свой SearXNG"))
    if config.sandbox.get("enabled"):
        if outside.docker_ready():
            pulled = subprocess.run(["docker", "pull", "-q", config.sandbox["image"]], capture_output=True, text=True)
            print("песочница: " + ("готова" if pulled.returncode == 0 else f"образ не скачался: {pulled.stderr.strip()}"))
        else:
            print("песочница: Docker не запущен или не установлен, код персонажей выполняться не будет")
    return 0 if good else 1


def export(config, args) -> int:
    """Одобренные человеком примеры в формате messages, его понимают TRL и Unsloth."""
    store = Store(config.data_dir / "world.db")
    if store.get("demo"):
        print("Это демо-мир: ответы заглушки учить незачем")
        return 1
    folder = config.data_dir / "datasets"
    folder.mkdir(exist_ok=True)
    for c in config.characters.values():
        rows = store.all("SELECT messages FROM dataset WHERE char=? AND status='approved' ORDER BY id", c.id)
        if rows:
            path = folder / f"{c.id}.jsonl"
            path.write_text("".join(f'{{"messages": {r["messages"]}}}\n' for r in rows), "utf-8")
            print(f"{path}: {len(rows)}")
    if not any(folder.iterdir()):
        print("Одобренных примеров пока нет: отметьте лучшие на вкладке «Опыт»")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(prog="aiworld", description="Первый мир ИИ-жителей")
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parent.parent, help="папка с config.toml и characters")
    parser.add_argument("--data", help="папка данных, если не та, что в config.toml")
    commands = parser.add_subparsers(dest="command", required=True)
    p = commands.add_parser("run", help="запустить мир и пульт")
    p.add_argument("--ticks", type=int, help="остановиться после стольких тактов")
    p.add_argument("--demo", action="store_true", help="заглушка вместо модели")
    p.add_argument("--no-web", action="store_true")
    p.add_argument("--host")
    p.add_argument("--port", type=int)
    commands.add_parser("check", help="проверить модель, ленты и песочницу")
    commands.add_parser("export", help="выгрузить одобренные примеры для LoRA")
    args = parser.parse_args()
    demo = getattr(args, "demo", False)
    load_keys(args.root / "keys.env")
    config = configs.load(args.root, args.data or ("data-demo" if demo else None))
    return {"run": run, "check": check, "export": export}[args.command](config, args)


if __name__ == "__main__":
    sys.exit(main())
