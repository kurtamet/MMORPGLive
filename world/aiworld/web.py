"""Пульт: страница и небольшой API. Любой запрос к данным требует ключ из адреса страницы."""
from __future__ import annotations

import hmac
import json
import secrets
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from . import outside
from .actions import files
from .config import Config
from .experts import Experts
from .rules import PLACES, Refused, World, loads
from .store import Store

STATIC = Path(__file__).parent / "static"
MIME = {".html": "text/html", ".js": "text/javascript", ".css": "text/css"}


def token(config: Config) -> str:
    path = config.data_dir / "token"
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch(mode=0o600)
        path.write_text(secrets.token_urlsafe(24))
    return path.read_text().strip()


def state(w: World) -> dict:
    s, cfg = w.store, w.config
    experts = Experts(cfg.experts, s)
    chars = {r["id"]: r for r in s.all("SELECT * FROM chars")}
    ideas = s.all("SELECT * FROM ideas ORDER BY id DESC LIMIT 60")
    for i in ideas:
        marks = loads(i["sources"], [])
        i["sources"] = [x for m in marks if (x := s.one("SELECT title, url FROM sources WHERE id=?", m))]
        i["analysis"] = s.one("SELECT * FROM analyses WHERE idea_id=? ORDER BY id DESC LIMIT 1", i["id"])
        if i["analysis"]:
            i["analysis"]["result"] = loads(i["analysis"]["result"], {})
            i["analysis"]["inputs"] = loads(i["analysis"]["inputs"], {})
        i["research"] = s.all("SELECT kind, query, result FROM research WHERE idea_id=? ORDER BY kind='спрос' DESC, id DESC LIMIT 12", i["id"])
        i["check"] = s.one("SELECT * FROM verifications WHERE idea_id=? ORDER BY id DESC LIMIT 1", i["id"])
        if i["check"]:
            i["check"]["body"], i["check"]["sources"] = loads(i["check"]["body"], {}), loads(i["check"]["sources"], [])
    motions = s.all("SELECT * FROM motions ORDER BY status='open' DESC, id DESC LIMIT 30")
    for m in motions:
        m |= w.tally(m)
    projects = s.all("SELECT * FROM projects ORDER BY status='active' DESC, status IN ('paused','waiting') DESC, id DESC LIMIT 30")
    for p in projects:
        stage = cfg.stage(p["stage"])
        p["value"] = w.fact(p["id"], stage["metric"])
        p["team"] = s.all("SELECT char, role, status FROM members WHERE project_id=?", p["id"])
        p["tasks"] = s.all("SELECT id,title,criteria,assignee,status,result,reviewer,review,stage FROM tasks WHERE project_id=? ORDER BY id DESC LIMIT 40", p["id"])
        p["meetings"] = s.all("SELECT topic,summary,tick FROM meetings WHERE project_id=? ORDER BY id DESC LIMIT 5", p["id"])
        p["facts"] = s.all("SELECT metric,value,note,at FROM facts WHERE project_id=? ORDER BY id DESC LIMIT 20", p["id"])
        p["improvements"] = s.all("SELECT * FROM improvements WHERE project_id=? ORDER BY id DESC LIMIT 20", p["id"])
        p["files"] = [f.partition(":")[2] for f in files(w, [p["id"]])]
    calls = s.one("SELECT count(*) AS n, sum(ok=0) AS bad, avg(seconds) AS sec FROM (SELECT * FROM calls ORDER BY id DESC LIMIT 100)")
    return {
        "tick": s.tick, "paused": bool(s.get("paused")), "now": s.get("now"), "trouble": s.get("trouble"),
        "demo": bool(s.get("demo")), "calls": calls, "places": PLACES, "stages": cfg.stages,
        "chars": [{"id": c.id, "name": c.name, "title": c.title, "color": c.color, "role": c.role, **{
            k: chars[c.id][k] for k in ("place", "last_say", "last_say_tick")}} for c in cfg.characters.values()],
        "events": s.all("SELECT * FROM events ORDER BY id DESC LIMIT 120"),
        "ideas": ideas, "motions": motions, "projects": projects,
        # просьбы проектов, которые ждут очереди, человека не отвлекают; вернутся вместе с проектом
        "requests": s.all("SELECT r.* FROM requests r JOIN projects p ON p.id=r.project_id "
                          "WHERE NOT (r.status='open' AND p.status='waiting') ORDER BY r.status='open' DESC, r.id DESC LIMIT 40"),
        "experts": [{"name": n, "ready": experts.ready(n), "today": experts.spent(n), "limit": cfg.experts[n]["usd_per_day"]}
                    for n in ("helper", "judge", "demand") if n in cfg.experts],
        "month": {"spent": experts.spent(), "limit": cfg.experts.get("usd_per_month", 0)},
        "letters": [{**x, "replies": s.all("SELECT char, text FROM replies WHERE letter_id=? AND text!='' ORDER BY rowid", x["id"])}
                    for x in s.all("SELECT * FROM letters ORDER BY id DESC LIMIT 10")],
        "lessons": s.all("SELECT * FROM lessons WHERE status='active' ORDER BY id DESC LIMIT 60"),
        "examples": [{"id": x["id"], "char": x["char"], "source": x["source"], "answer": loads(x["messages"], [{}])[-1].get("content", "")}
                     for x in s.all("SELECT * FROM dataset WHERE status='candidate' ORDER BY id DESC LIMIT 20")],
        "approved": s.value("SELECT count(*) FROM dataset WHERE status='approved'"),
    }


def make_server(config: Config, host: str, port: int) -> ThreadingHTTPServer:
    world = World(config, Store(config.data_dir / "world.db"))
    key = token(config).encode()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def reply(self, code: int, body: bytes, mime: str) -> None:
            self.send_response(code)
            self.send_header("Content-Type", mime + "; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'")
            self.end_headers()
            self.wfile.write(body)

        def json(self, code: int, data) -> None:
            self.reply(code, json.dumps(data, ensure_ascii=False).encode(), "application/json")

        def allowed(self) -> bool:
            sent = self.headers.get("Authorization", "").encode()
            if hmac.compare_digest(sent, b"Bearer " + key):
                return True
            self.json(401, {"error": "нужен ключ: откройте адрес, который напечатан при запуске"})
            return False

        def do_GET(self):
            url = urlsplit(self.path)
            if not url.path.startswith("/api/"):
                name = "index.html" if url.path == "/" else url.path[1:]
                path = STATIC / name
                if "/" in name or path.suffix not in MIME or not path.is_file():
                    return self.reply(404, "нет такой страницы".encode(), "text/plain")
                return self.reply(200, path.read_bytes(), MIME[path.suffix])
            if not self.allowed():
                return None
            if url.path == "/api/state":
                return self.json(200, state(world))
            if url.path == "/api/file":
                query = parse_qs(url.query)
                try:
                    project = world.project(int(query["project"][0]))
                    path = outside.safe_path(world.folder(project["id"]), query["name"][0])
                    return self.json(200, {"text": path.read_text("utf-8", "replace")[:200_000]})
                except (KeyError, ValueError, OSError):
                    return self.json(404, {"error": "нет такого файла"})
            return self.json(404, {"error": "нет такого адреса"})

        def do_POST(self):
            if not self.allowed():
                return
            try:
                size = int(self.headers.get("Content-Length") or 0)
                if self.path != "/api/command" or not 0 < size <= 100_000:
                    raise Refused("неверный запрос")
                data = json.loads(self.rfile.read(size))
                if not isinstance(data, dict):
                    raise Refused("неверный запрос")
                self.json(200, {"ok": world.human(str(data.get("command")), data)})
            except ValueError as e:
                self.json(400, {"error": str(e)})

    server = ThreadingHTTPServer((host, port), Handler)
    server.daemon_threads = True
    return server
