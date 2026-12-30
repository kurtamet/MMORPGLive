"""Правила мира: места, голосования, проекты. Здесь только код, без обращений к модели.

Модель предлагает, правила решают, можно ли. Поэтому человек может вмешаться в любой момент:
каждое действие заново проверяет состояние мира прямо перед записью.
"""
from __future__ import annotations

import json
import re

from .config import Character, Config
from .store import Store, now

PLACES = {
    "square": "Площадь",
    "bar": "Бар «Второй шанс»",
    "market": "Рынок идей",
    "lab": "Лаборатория",
    "offices": "Офисы проектов",
    "temple": "Храм опыта",
}
HOME = {"ideas": "market", "analyst": "lab", "developer": "offices", "tester": "lab",
        "promoter": "square", "coordinator": "offices", "priest": "temple"}
HUMAN = "человек"
MAX_ATTEMPTS = 3


class Refused(ValueError):
    """Действие сейчас невозможно. Текст видит тот, кто его пытался сделать."""


class World:
    def __init__(self, config: Config, store: Store):
        self.config = config
        self.store = store
        self.sandbox = False          # есть ли Docker, выясняет движок при запуске
        self.call_id: int | None = None        # обращение к модели, из которого родилось текущее действие
        self.experts = None           # платная помощь (experts.Experts), подключает движок
        self.meeting_wanted: tuple[int, str] | None = None
        with store.tx():
            for c in config.characters.values():
                store.run("INSERT OR IGNORE INTO chars(id, place) VALUES(?,?)", c.id, HOME[c.role])

    def name(self, who: str | None) -> str:
        c = self.config.characters.get(who or "")
        return c.name if c else (who or "")

    # --- идеи ---

    def add_idea(self, author: str, title: str, customer: str, pain: str, solution: str, test: str, sources=(), form="", edge="") -> int:
        s = self.store
        with s.tx():
            if s.value("SELECT 1 FROM ideas WHERE lower(title)=lower(?)", title):
                raise Refused("идея с таким названием уже есть")
            words = set(re.findall(r"\w+", title.lower()))
            for i in s.all("SELECT title FROM ideas") if author != HUMAN else []:
                other = set(re.findall(r"\w+", i["title"].lower()))
                if min(len(words), len(other)) > 1 and len(words & other) / min(len(words), len(other)) > 0.6:
                    raise Refused(f"название почти как у «{i['title']}», их будут путать. Придумай другое")
            idea = s.add("ideas", author=author, title=title, customer=customer, pain=pain, solution=solution,
                         test=test, sources=list(sources), form=form, edge=edge, tick=s.tick)
            s.event(author, "idea", f"Новая идея: {title}", place="market", idea_id=idea)
        return idea

    def similar_idea(self, *texts: str, sources=()) -> str | None:
        """Название живой идеи, которая почти повторяет эту: тот же источник или те же слова."""
        def stems(*parts):
            return {x[:5] for x in re.findall(r"\w{4,}", " ".join(parts).lower())}
        mine = stems(*texts)
        for i in self.store.all("SELECT * FROM ideas WHERE status NOT IN ('rejected','archived')"):
            if {x for x in sources if x} & set(loads(i["sources"], [])):
                return i["title"]
            other = stems(i["title"], i["customer"], i["pain"], i["solution"])
            if mine and other and len(mine & other) / min(len(mine), len(other)) > 0.5:
                return i["title"]
        return None

    def idea(self, idea_id: int, *statuses: str) -> dict:
        idea = self.store.one("SELECT * FROM ideas WHERE id=?", idea_id)
        if not idea:
            raise Refused("такой идеи нет")
        if statuses and idea["status"] not in statuses:
            raise Refused(f"идея уже в состоянии «{idea['status']}»")
        return idea

    def reject_idea(self, who: str, idea_id: int, reason: str) -> None:
        s = self.store
        with s.tx():
            idea = self.idea(idea_id, "new", "picked", "analyzed", "voting")
            s.run("UPDATE ideas SET status='rejected', reason=? WHERE id=?", reason, idea_id)
            s.run("UPDATE motions SET status='cancelled', outcome=? WHERE idea_id=? AND status='open'",
                  f"Идею закрыли: {reason}", idea_id)
            s.event(who, "idea", f"Идея «{idea['title']}» отклонена: {reason}", idea_id=idea_id)
            if idea["author"] in self.config.characters:
                s.send(idea["author"], who, f"Идея «{idea['title']}» закрыта: {reason}. Это не провал: время уйдёт на более сильную. {self.closed_count()}")

    def closed_count(self) -> str:
        n = (self.store.value("SELECT count(*) FROM ideas WHERE status='rejected'")
             + self.store.value("SELECT count(*) FROM projects WHERE status='closed'"))
        return f"Город уже проверил и отсеял {n}, с каждым разом следующая точнее."

    # --- очередь проектов: качество важнее количества ---

    def load(self) -> int:
        """Сколько проектов идёт и ждёт очереди."""
        return self.store.value("SELECT count(*) FROM projects WHERE status IN ('active','waiting')")

    def balance(self) -> None:
        """Одновременно идёт не больше max_active_projects. Лишние ждут, освободилось место - идёт следующий."""
        s, limit = self.store, self.config.world["max_active_projects"]
        with s.tx():
            chosen = s.get("focus")
            order = lambda p: (p["id"] != chosen, p["id"])
            active = sorted(s.all("SELECT * FROM projects WHERE status='active'"), key=order)
            waiting = sorted(s.all("SELECT * FROM projects WHERE status='waiting'"), key=order)
            moves = [(p, "waiting") for p in active[limit:]] + [(p, "active") for p in waiting[:max(0, limit - len(active))]]
            for p, status in moves:
                s.run("UPDATE projects SET status=?, checked=? WHERE id=?", status, s.tick, p["id"])
                text = (f"Проект «{p['name']}» ждёт очереди: сейчас город занят другим" if status == "waiting"
                        else f"Подошла очередь проекта «{p['name']}», беритесь за него")
                s.event("город", "project", text, place="offices", idea_id=p["idea_id"], project_id=p["id"])
                for char in self.team(p["id"]):
                    s.send(char, "город", text)
            s.run("UPDATE projects SET checked=? WHERE status='active' AND checked IS NULL", s.tick)

    def least_busy_coordinator(self) -> str:
        load = {c.id: self.store.value("SELECT count(*) FROM projects WHERE coordinator=? AND status='active'", c.id)
                for c in self.config.residents if c.role == "coordinator"}
        return min(load, key=load.get)

    def start_project(self, idea_id: int, who: str) -> int:
        s = self.store
        with s.tx():
            idea = self.idea(idea_id)
            if s.value("SELECT 1 FROM projects WHERE idea_id=? AND status IN ('active','waiting','paused')", idea_id):
                raise Refused("по этой идее уже есть проект")
            coordinator = idea["coordinator"] or self.least_busy_coordinator()
            busy = s.value("SELECT count(*) FROM projects WHERE status='active'") >= self.config.world["max_active_projects"]
            project = s.add("projects", idea_id=idea_id, name=idea["title"], coordinator=coordinator,
                            stage=self.config.stages[0]["id"], status="waiting" if busy else "active", checked=s.tick, tick=s.tick)
            s.add("members", project_id=project, char=coordinator, role="координатор", status="in")
            s.run("UPDATE ideas SET status='project', coordinator=? WHERE id=?", coordinator, idea_id)
            s.run("UPDATE motions SET status='cancelled', outcome='Решено без голосования' "
                  "WHERE idea_id=? AND status='open'", idea_id)
            s.event(who, "project", f"Открыт проект «{idea['title']}», ведёт {self.name(coordinator)}",
                    place="offices", idea_id=idea_id, project_id=project)
            s.send(coordinator, who, f"Проект «{idea['title']}» открыт, ты его ведёшь. "
                   + ("Он ждёт очереди: город доделывает другой." if busy else "Собери команду и поставь первые задачи."))
        return project

    # --- проекты ---

    def stray(self, project_id: int, text: str, strict: bool = False) -> str | None:
        """Название другой живой затеи, о которой на самом деле этот текст. Узнаём по имени и по сокращению вроде EVG.

        strict: чужое имя мешает, даже если рядом стоит своё.
        """
        def mentioned(name: str) -> bool:
            given = re.search(r"\(([^()\s]{2,10})\)", name)  # «Expert Validation Gate (EVG)»: сокращение уже дано
            name = re.sub(r"\([^()]*\)", " ", name)
            short = given[1] if given else "".join(x[0] for x in re.findall(r"\w+", name)).upper()
            start = " ".join(name.lower().split()[:3])  # длинные названия жители сокращают до первых слов
            return start in " ".join(text.lower().split()) or (len(short) > 2 and re.search(rf"\b{re.escape(short)}\b", text) is not None)
        own = self.project(project_id)
        if not strict and mentioned(own["name"]):
            return None
        others = self.store.all("SELECT title FROM ideas WHERE id!=? AND status NOT IN ('rejected','archived')", own["idea_id"])
        return next((i["title"] for i in others if mentioned(i["title"])), None)

    def assert_own(self, project_id: int, text: str) -> None:
        if other := self.stray(project_id, text):
            raise Refused(f"это про «{other}», а выбран проект «{self.project(project_id)['name']}». "
                          "Укажи верный project_id или перепиши под свой проект")

    def project(self, project_id: int, *statuses: str) -> dict:
        p = self.store.one("SELECT * FROM projects WHERE id=?", project_id)
        if not p:
            raise Refused("такого проекта нет")
        if statuses and p["status"] not in statuses:
            raise Refused(f"проект сейчас в состоянии «{p['status']}»")
        return p

    def folder(self, project_id: int):
        path = self.config.data_dir / "projects" / str(project_id)
        path.mkdir(parents=True, exist_ok=True)
        return path

    def team(self, project_id: int, status: str = "in") -> list[str]:
        return [r["char"] for r in self.store.all(
            "SELECT char FROM members WHERE project_id=? AND status=? ORDER BY rowid", project_id, status)]

    def projects_of(self, char: str) -> list[dict]:
        return self.store.all(
            "SELECT p.* FROM projects p JOIN members m ON m.project_id=p.id "
            "WHERE m.char=? AND m.status='in' AND p.status='active' ORDER BY p.id", char)

    def close_project(self, project_id: int, who: str, reason: str) -> None:
        s = self.store
        with s.tx():
            p = self.project(project_id, "active", "paused", "waiting")
            s.run("UPDATE projects SET status='closed' WHERE id=?", project_id)
            s.run("UPDATE tasks SET status='cancelled' WHERE project_id=? AND status IN ('todo','review')", project_id)
            s.run("UPDATE requests SET status='cancelled' WHERE project_id=? AND status='open'", project_id)
            s.run("UPDATE motions SET status='cancelled', outcome=? WHERE project_id=? AND status='open'",
                  f"Проект закрыт: {reason}", project_id)
            s.event(who, "project", f"Проект «{p['name']}» закрыт, проверка дала ответ: {reason}. {self.closed_count()}", idea_id=p["idea_id"], project_id=project_id)
            for char in self.team(project_id):
                s.send(char, who, f"Проект «{p['name']}» закрыт: {reason}. Хорошая работа: вы узнали это дёшево, место освободилось для более сильного.")
            self.balance()

    def fact(self, project_id: int, metric: str) -> float:
        value = self.store.value(
            "SELECT value FROM facts WHERE project_id=? AND metric=? ORDER BY id DESC LIMIT 1", project_id, metric)
        return value or 0

    def stage_ready(self, p: dict) -> bool:
        stage = self.config.stage(p["stage"])
        return self.fact(p["id"], stage["metric"]) >= stage["target"]

    def advance(self, project_id: int, who: str) -> None:
        s = self.store
        with s.tx():
            p = self.project(project_id, "active")
            following = self.config.next_stage(p["stage"])
            s.run("UPDATE tasks SET status='cancelled' WHERE project_id=? AND status='todo'", project_id)
            if following is None:
                s.run("UPDATE projects SET status='graduated' WHERE id=?", project_id)
                text = f"Проект «{p['name']}» прошёл все этапы и выходит в самостоятельную жизнь"
            else:
                s.run("UPDATE projects SET stage=?, checked=?, stale=0 WHERE id=?", following["id"], s.tick, project_id)
                text = f"Проект «{p['name']}» перешёл на этап «{following['name']}»"
            s.event(who, "stage", text, place="offices", idea_id=p["idea_id"], project_id=project_id)
            for char in self.team(project_id):
                s.send(char, who, text)

    def reviewer_for(self, task: dict) -> str:
        """Свою работу никто не принимает (PL-D009)."""
        team = [c for c in self.team(task["project_id"]) if c != task["assignee"]]
        by_role = {self.config.characters[c].role: c for c in reversed(team)}
        for role in ("tester", "coordinator", "analyst"):
            if role in by_role:
                return by_role[role]
        if team:
            return team[0]
        return next(c.id for c in sorted(self.config.residents, key=lambda c: c.role != "tester") if c.id != task["assignee"])

    def ask_human(self, project_id: int, char: str, kind: str, what: str, why: str, cost: str, without: str) -> int:
        s = self.store
        with s.tx():
            p = self.project(project_id, "active")
            request = s.add("requests", project_id=project_id, char=char, kind=kind, what=what, why=why,
                            cost=cost, without=without, tick=s.tick)
            s.event(char, "request", f"Просьба к людям ({kind}): {what}", idea_id=p["idea_id"], project_id=project_id)
        return request

    # --- голосования ---

    def open_motion(self, kind: str, author: str, title: str, reason: str, idea_id=None, project_id=None) -> int:
        s = self.store
        with s.tx():
            if s.value("SELECT 1 FROM motions WHERE kind=? AND idea_id IS ? AND project_id IS ? AND status='open'",
                       kind, idea_id, project_id):
                raise Refused("такое голосование уже идёт")
            motion = s.add("motions", kind=kind, idea_id=idea_id, project_id=project_id, author=author,
                           title=title, reason=reason, opened=s.tick)
            s.event(author, "motion", f"Голосование: {title}", idea_id=idea_id, project_id=project_id)
        return motion

    def voters(self, motion: dict) -> list[str]:
        """Запуск проекта решают все жители, дела проекта - его команда."""
        if motion["kind"] == "start":
            return [c.id for c in self.config.residents]
        return self.team(motion["project_id"])

    def pending_ballots(self, char: str) -> list[dict]:
        return [m for m in self.store.all("SELECT * FROM motions WHERE status='open' ORDER BY id")
                if char in self.voters(m) and not self.store.value(
                    "SELECT 1 FROM ballots WHERE motion_id=? AND round=? AND char=?", m["id"], m["round"], char)]

    def tally(self, motion: dict) -> dict:
        votes = self.store.all("SELECT * FROM ballots WHERE motion_id=? AND round=? ORDER BY rowid", motion["id"], motion["round"])
        count = {"yes": 0, "no": 0, "abstain": 0}
        for v in votes:
            count[v["choice"]] += 1
        return {"votes": votes, "count": count, "voters": len(self.voters(motion))}

    def verdict(self, motion: dict) -> str:
        """wait, meet, yes или no. Меньше половины голосов - кворума нет, ничья - отказ."""
        t = self.tally(motion)
        yes, no = t["count"]["yes"], t["count"]["no"]
        if len(t["votes"]) < t["voters"]:
            if self.store.tick - motion["opened"] < self.config.voting["timeout"]:
                return "wait"
            if len(t["votes"]) * 2 <= t["voters"]:
                return "no"
        if yes + no == 0:
            return "no"
        if motion["round"] == 1 and max(yes, no) / (yes + no) < self.config.voting["clear_majority"]:
            return "meet"
        return "yes" if yes > no else "no"

    def settle(self, motion_id: int, passed: bool, who: str, reason: str = "") -> None:
        """Закрыть голосование и выполнить решение. Так же решает и человек, поверх любых голосов."""
        s = self.store
        with s.tx():
            m = s.one("SELECT * FROM motions WHERE id=?", motion_id)
            if not m or m["status"] != "open":
                raise Refused("это голосование уже закрыто")
            c = self.tally(m)["count"]
            outcome = f"за {c['yes']}, против {c['no']}, воздержались {c['abstain']}"
            if who == HUMAN:
                outcome = f"решил человек{': ' + reason if reason else ''}; голоса: {outcome}"
            s.run("UPDATE motions SET status=?, outcome=? WHERE id=?", "passed" if passed else "failed", outcome, motion_id)
            s.event(who, "motion", f"{'Принято' if passed else 'Отклонено'}: {m['title']} ({outcome})",
                    idea_id=m["idea_id"], project_id=m["project_id"])
            if m["kind"] == "start":
                if passed:
                    self.start_project(m["idea_id"], who)
                else:
                    self.reject_idea(who, m["idea_id"], f"голосование: {outcome}")
            elif m["kind"] == "stage" and passed:
                if who == HUMAN or self.stage_ready(self.project(m["project_id"], "active")):
                    self.advance(m["project_id"], who)
            elif m["kind"] == "close" and passed:
                self.close_project(m["project_id"], who, m["reason"])
            elif m["project_id"]:
                for char in self.team(m["project_id"]):
                    s.send(char, "голосование", f"{'Принято' if passed else 'Отклонено'}: {m['title']}")

    # --- вмешательство человека (D-134) ---

    def human(self, command: str, a: dict) -> str:
        s = self.store
        reason = str(a.get("reason") or "").strip()

        def need(key: str) -> str:
            value = str(a.get(key) or "").strip()
            if not value:
                raise Refused(f"не заполнено поле «{key}»")
            return value

        def num(key: str) -> int:
            try:
                return int(a[key])
            except (KeyError, TypeError, ValueError):
                raise Refused(f"неверное поле «{key}»") from None

        with s.tx():
            if command == "pause":
                s.set("paused", True)
                s.event(HUMAN, "human", "Мир на паузе")
            elif command == "resume":
                s.set("paused", False)
                s.event(HUMAN, "human", "Мир снова идёт")
            elif command == "step":
                s.set("steps", (s.get("steps", 0) or 0) + 1)
            elif command == "idea_add":
                self.add_idea(HUMAN, need("title"), need("customer"), need("pain"), need("solution"),
                              str(a.get("test") or "").strip() or "не указано")
            elif command == "idea_approve":
                idea = self.idea(num("id"), "new", "picked", "analyzed", "voting", "rejected", "archived")
                self.start_project(idea["id"], HUMAN)
                if reason:
                    s.event(HUMAN, "human", f"Почему выбрана идея «{idea['title']}»: {reason}", idea_id=idea["id"])
            elif command == "idea_reject":
                self.reject_idea(HUMAN, num("id"), need("reason"))
            elif command == "motion":
                self.settle(num("id"), bool(a.get("passed")), HUMAN, reason)
            elif command == "request":
                r = s.one("SELECT * FROM requests WHERE id=?", num("id"))
                if not r or r["status"] != "open":
                    raise Refused("эта просьба уже закрыта")
                answer, done = need("answer"), bool(a.get("done"))
                s.run("UPDATE requests SET status=?, answer=?, taken=0 WHERE id=?", "done" if done else "declined", answer, r["id"])
                word = "выполнена" if done else "отклонена"
                if len(answer) > 600:  # ответы на анкету и длинные заметки жители читают как файл
                    (folder := self.folder(r["project_id"]) / "answers").mkdir(exist_ok=True)
                    (folder / f"{r['id']}.txt").write_text(f"Ответ человека на просьбу: {r['what']}\n\n{answer}\n", "utf-8")
                s.event(HUMAN, "human", f"Просьба {word}: {r['what']} Ответ: {answer}", project_id=r["project_id"])
                s.send(r["char"], HUMAN, f"Твоя просьба «{r['what']}» {word}. Ответ: {answer}")
            elif command == "fact":
                p = self.project(num("project_id"), "active", "paused", "waiting")
                stage = next((x for x in self.config.stages if x["metric"] == a.get("metric")), None)
                if not stage:
                    raise Refused("нет такого показателя")
                try:
                    value = float(a["value"])
                except (KeyError, TypeError, ValueError):
                    raise Refused("значение должно быть числом") from None
                if not 0 <= value < 1e9:
                    raise Refused("значение должно быть от нуля и выше")
                s.add("facts", project_id=p["id"], metric=stage["metric"], value=value, note=need("note"), tick=s.tick, at=now())
                text = f"Факт: {stage['metric_name']}: {value:g}. {a['note']}"
                s.event(HUMAN, "fact", text, idea_id=p["idea_id"], project_id=p["id"])
                for char in self.team(p["id"]):
                    s.send(char, HUMAN, f"«{p['name']}». {text}")
            elif command == "project_close":
                self.close_project(num("id"), HUMAN, need("reason"))
            elif command == "task_cancel":
                t = s.one("SELECT * FROM tasks WHERE id=?", num("id"))
                if not t or t["status"] not in ("todo", "review", "stuck"):
                    raise Refused("эта задача уже закрыта")
                s.run("UPDATE tasks SET status='cancelled', review=? WHERE id=?", need("reason"), t["id"])
                s.event(HUMAN, "task", f"Отменяет: {t['title']}. {reason}", project_id=t["project_id"])
                for char in {t["assignee"], self.project(t["project_id"])["coordinator"]}:
                    s.send(char, HUMAN, f"Задача «{t['title']}» отменена: {reason}")
            elif command == "project_revote":
                p = self.project(num("id"), "active", "paused", "waiting")
                self.close_project(p["id"], HUMAN, "голосуем заново")
                s.run("UPDATE ideas SET status='voting', reason=NULL WHERE id=?", p["idea_id"])
                self.open_motion("start", p["coordinator"], f"запустить проект «{p['name']}»",
                                 reason or "Человек попросил проголосовать ещё раз.", idea_id=p["idea_id"])
            elif command == "project_focus":
                p = self.project(num("id"), "active", "waiting", "paused")
                s.set("focus", p["id"])
                s.run("UPDATE projects SET status='active', checked=? WHERE id=?", s.tick, p["id"])
                s.event(HUMAN, "human", f"Главный проект города сейчас: «{p['name']}»", idea_id=p["idea_id"], project_id=p["id"])
                self.balance()
            elif command == "idea_verify":
                idea = self.idea(num("id"))
                s.set("verify", list(dict.fromkeys([*s.get("verify", []), idea["id"]])))
                s.event(HUMAN, "human", f"Просит проверить у сильной модели: «{idea['title']}»", idea_id=idea["id"])
            elif command in ("project_pause", "project_resume"):
                pausing = command == "project_pause"
                p = self.project(num("id"), "active" if pausing else "paused")
                s.run("UPDATE projects SET status=?, checked=? WHERE id=?", "paused" if pausing else "active", s.tick, p["id"])
                if not pausing:
                    s.set("focus", p["id"])
                self.balance()
                s.event(HUMAN, "human", f"Проект «{p['name']}» {'на паузе' if pausing else 'продолжается'}", project_id=p["id"])
            elif command == "project_advance":
                self.advance(num("id"), HUMAN)
                self.balance()
            elif command == "letter":
                text, to = need("text"), need("to")
                targets = list(self.config.characters) if to == "all" else [to]
                if any(t not in self.config.characters for t in targets):
                    raise Refused("нет такого персонажа")
                letter = s.add("letters", target=to, text=text, tick=s.tick)
                for t in targets:
                    s.send(t, HUMAN, text, letter)
                s.event(HUMAN, "human", f"Письмо для {'всех' if to == 'all' else self.name(to)}: {text}")
            elif command == "lesson_drop":
                s.run("UPDATE lessons SET status='dropped' WHERE id=?", num("id"))
            elif command == "example":
                s.run("UPDATE dataset SET status=? WHERE id=?", "approved" if a.get("ok") else "rejected", num("id"))
            else:
                raise Refused("неизвестная команда")
        return "ok"

    def resident(self, char_id: str) -> Character:
        return self.config.characters[char_id]


def loads(raw: str | None, default):
    return json.loads(raw) if raw else default
