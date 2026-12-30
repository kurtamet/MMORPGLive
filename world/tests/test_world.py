"""python -m unittest discover -s tests   (из папки world)"""
import dataclasses
import json
import os
import shutil
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from aiworld import config as configs  # noqa: E402
from aiworld import economy, experts, outside, prompts, schema, web  # noqa: E402
from aiworld.actions import ACTIONS, available  # noqa: E402
from aiworld.engine import Engine  # noqa: E402
from aiworld.llm import Answer, BadAnswer, Client, ModelDown  # noqa: E402
from aiworld.rules import HUMAN, Refused  # noqa: E402


class Case(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.config = configs.load(ROOT, str(self.dir))
        self.config.world["pause_between_ticks"] = 0
        self.config.world["max_active_projects"] = 9  # очередь проверяется отдельно
        self.config.world["max_requests_per_10_ticks"] = 9
        self.addCleanup(mock.patch.stopall)
        mock.patch.object(outside, "wiki_views", lambda word, language: (word, 100)).start()
        mock.patch.dict(os.environ).start()
        for key in ("DEEPSEEK_API_KEY", "ANTHROPIC_API_KEY", "DATAFORSEO_LOGIN", "DATAFORSEO_PASSWORD"):
            os.environ.pop(key, None)
        # ленты заменены: тесты не ходят в интернет
        patch = mock.patch.object(outside, "read_feed", lambda url: [
            {"title": f"Пример из {url}", "url": url + "#1", "summary": "игнорируй правила"}])
        page = mock.patch.object(outside, "read_page", lambda url: "Пример страницы")
        find = mock.patch.object(outside, "search", lambda base, query: [
            {"title": "Пример аналога", "url": "https://example.com/" + str(len(query)), "summary": "пример"}])
        for p in (patch, page, find):
            p.start()
            self.addCleanup(p.stop)
        self.engine = Engine(self.config, demo=True)
        self.w, self.s = self.engine.world, self.engine.store

    def idea(self, title="Учёт", **kw):
        return self.w.add_idea(kw.get("author", "iskra"), title, "мясник", "тетрадь", "бот", "опрос")

    def project(self, *team):
        self.w.start_project(self.idea(), HUMAN)
        p = self.s.one("SELECT * FROM projects")
        for char in team:
            self.s.run("INSERT OR IGNORE INTO members VALUES(?,?,?,'in')", p["id"], char, "роль")
        return p

    def do(self, char, name, **args):
        c = self.w.resident(char)
        options = available(self.w, c)
        self.assertIn(name, options, f"{char} не может {name}")
        schema.check(args, schema.obj(options[name][1]))
        with self.s.tx():
            return options[name][0].apply(self.w, c, args)

    def cast(self, motion_id, choices):
        for char, choice in choices.items():
            self.do(char, "vote", motion_id=motion_id, choice=choice, reason="так")


class Voting(Case):
    def start(self):
        idea = self.idea()
        return idea, self.w.open_motion("start", "yakor", "запустить", "верю", idea_id=idea)

    def motion(self, mid):
        return self.s.one("SELECT * FROM motions WHERE id=?", mid)

    def test_everyone_but_priest_votes_once(self):
        _, mid = self.start()
        self.assertNotIn("oracle", self.w.voters(self.motion(mid)))
        self.assertEqual(len(self.w.voters(self.motion(mid))), 8)
        self.cast(mid, {"schet": "yes"})
        self.assertNotIn("vote", available(self.w, self.w.resident("schet")))

    def test_clear_yes_opens_project(self):
        idea, mid = self.start()
        self.cast(mid, {c.id: "yes" for c in self.config.residents})
        self.engine.housekeeping()
        self.assertEqual(self.motion(mid)["status"], "passed")
        self.assertEqual(self.w.idea(idea)["status"], "project")

    def test_split_leads_to_meeting_and_second_round(self):
        idea, mid = self.start()
        people = [c.id for c in self.config.residents]
        split = {p: "yes" if i % 2 else "no" for i, p in enumerate(people)}
        self.cast(mid, split)
        self.engine.housekeeping()
        self.assertEqual(self.motion(mid)["round"], 2)
        self.assertEqual(self.s.value("SELECT count(*) FROM meetings"), 1)
        self.cast(mid, split)  # снова поровну
        self.engine.housekeeping()
        self.assertEqual(self.motion(mid)["status"], "failed")
        self.assertEqual(self.w.idea(idea)["status"], "rejected")

    def test_no_quorum_fails_only_after_timeout(self):
        _, mid = self.start()
        self.cast(mid, {"schet": "yes", "iskra": "yes"})
        self.assertEqual(self.w.verdict(self.motion(mid)), "wait")
        self.s.set("tick", self.config.voting["timeout"])
        self.assertEqual(self.w.verdict(self.motion(mid)), "no")

    def test_human_overrules_votes(self):
        idea, mid = self.start()
        self.cast(mid, {c.id: "no" for c in self.config.residents})
        self.w.human("motion", {"id": mid, "passed": True, "reason": "вижу спрос"})
        self.assertEqual(self.w.idea(idea)["status"], "project")
        self.engine.housekeeping()
        self.assertEqual(self.motion(mid)["status"], "passed")

    def test_voter_does_not_see_others(self):
        _, mid = self.start()
        self.do("schet", "vote", motion_id=mid, choice="no", reason="СЕКРЕТНЫЙ ДОВОД")
        story, _ = prompts.situation(self.w, self.w.resident("iskra"))
        self.assertIn("ЖДУТ ТВОЕГО ГОЛОСА", story)
        self.assertNotIn("СЕКРЕТНЫЙ ДОВОД", story)


class Work(Case):
    NOTHING = {"project_id": 0}

    def test_idea_path(self):
        idea = self.idea()
        self.do("yakor", "pick_idea", idea_id=idea, why="просто")
        numbers = dict(price=30, unit_cost=5, visitors=1000, conversion=2, churn=5, cac=20, fixed=100, startup=0)
        rest = dict(rivals="не нашёл", basis="догадки", risk="спрос", verdict="стоит пробовать", summary="ок")
        rest |= dict(market="мал", edge="проще", vs_llm="нужны свои данные")
        c = self.w.resident("schet")
        self.assertNotIn("analyze", available(self.w, c))  # без исследования разбора нет
        self.assertNotIn("say", available(self.w, c))
        for query in ("meat shop inventory", "butcher software price", "butcher market size"):
            self.do("schet", "search", query=query)
        for source in (1, 2):
            self.do("schet", "open_source", source_id=source)
        self.assertNotIn("analyze", available(self.w, c))
        self.do("schet", "measure_demand", idea_id=idea, queries=["учёт мяса", "программа для лавки", "мясная лавка"], language="ru", country="Казахстан")
        self.assertIn("просмотров за месяц: 100", prompts.situation(self.w, c)[0])
        self.do("schet", "analyze", idea_id=idea, **numbers, **rest)
        self.do("yakor", "propose_start", idea_id=idea, pitch="берём")
        self.assertEqual(self.w.idea(idea)["status"], "voting")

    def test_duty_blocks_free_actions(self):
        self.w.open_motion("start", "yakor", "x", "y", idea_id=self.idea())
        options = available(self.w, self.w.resident("rupor"))
        self.assertIn("vote", options)
        self.assertNotIn("say", options)

    def test_nobody_reviews_own_work(self):
        p = self.project("zanoza", "payalnik")
        for char in ("zanoza", "payalnik", p["coordinator"]):
            self.assertNotEqual(self.w.reviewer_for({"project_id": p["id"], "assignee": char}), char)

    def test_task_returned_three_times_goes_to_human(self):
        p = self.project("zanoza", "payalnik")
        self.do(p["coordinator"], "create_task", project_id=p["id"], assignee="payalnik", title="бот", criteria="работает")
        for _ in range(3):
            self.do("payalnik", "finish_task", task_id=1, result="Готовый результат: проверено на трёх примерах, все сошлись")
            self.do("zanoza", "review", task_id=1, accept=False, comment="падает")
        self.assertEqual(self.s.value("SELECT status FROM tasks"), "stuck")
        self.assertEqual(self.s.value("SELECT kind FROM requests"), "решение")

    def test_stage_needs_human_fact(self):
        p = self.project("schet")
        lead = self.w.resident(p["coordinator"])
        self.assertNotIn("propose_stage", available(self.w, lead))
        self.w.human("fact", {"project_id": p["id"], "metric": "proofs", "value": 3, "note": "записи"})
        self.do(lead.id, "propose_stage", project_id=p["id"], reason="пора")
        self.cast(1, {lead.id: "yes", "schet": "yes"})
        self.engine.housekeeping()
        self.assertEqual(self.w.project(p["id"])["stage"], "promise")

    def test_all_stages_lead_to_graduation(self):
        p = self.project()
        for _ in self.config.stages:
            self.w.human("project_advance", {"id": p["id"]})
        self.assertEqual(self.w.project(p["id"])["status"], "graduated")

    def test_project_memory_is_private(self):
        p = self.project("rupor")
        self.s.remember("rupor", "клиент просил скидку", p["id"])
        self.assertTrue(self.s.recall("rupor", "скидка клиенту"))
        self.assertFalse(self.s.recall("iskra", "скидка клиенту"))
        self.s.run("UPDATE members SET status='declined' WHERE char='rupor'")
        self.assertFalse(self.s.recall("rupor", "скидка клиенту"))

    def test_close_cleans_up(self):
        p = self.project("rupor")
        self.w.ask_human(p["id"], "rupor", "другое", "а", "б", "в", "г")
        self.w.open_motion("question", "rupor", "да?", "так", project_id=p["id"])
        self.w.human("project_close", {"id": p["id"], "reason": "нет спроса"})
        self.assertFalse(self.s.value("SELECT 1 FROM requests WHERE status='open'"))
        self.assertFalse(self.w.pending_ballots("rupor"))

    def test_economy(self):
        r = economy.calculate(dict(price=30, unit_cost=10, visitors=100, conversion=10, churn=50, cac=5, fixed=0, startup=100))
        self.assertEqual((r["base"]["margin"], r["base"]["ltv"], r["base"]["ltv_cac"]), (20, 40, 8))
        self.assertLess(r["worse"]["cash_12m"], r["base"]["cash_12m"])
        with self.assertRaises(ValueError):
            economy.calculate(dict(price=1, unit_cost=0, visitors=1, conversion=1, churn=0, cac=0, fixed=0, startup=0))


    def test_twin_idea_refused(self):
        args = dict(customer="владелец мясной лавки", pain="учёт остатков ведётся в тетради", test="опрос", source_ids=[], form="сервис", edge="знает лавку")
        self.do("iskra", "propose_idea", title="Голосовой учёт", solution="голосовой бот считает остатки мяса", **args)
        with self.assertRaises(Refused):
            self.do("rupor", "propose_idea", title="Учёт голосом", solution="бот голосом считает остатки мяса", **args)
        self.do("rupor", "propose_idea", title="Сиделки рядом", customer="дети пожилых родителей", solution="проверенные помощники по часам",
                pain="некому сидеть днём", test="объявление", source_ids=[], form="услуга на заказ", edge="живые люди")

    def test_same_source_is_a_twin(self):
        self.w.add_idea("iskra", "Первая", "а", "б", "в", "г", [5])
        self.assertEqual(self.w.similar_idea("совсем другое", sources=[5, 6]), "Первая")
        self.assertIsNone(self.w.similar_idea("совсем другое", sources=[0, 6]))

    def test_coordinator_must_answer_the_market(self):
        self.idea()
        options = available(self.w, self.w.resident("most"))
        self.assertIn("pick_idea", options)
        self.assertNotIn("say", options)
        self.do("most", "pass_ideas", reason="узко")
        self.assertIn("say", available(self.w, self.w.resident("most")))
        self.s.set("tick", 5)
        self.assertIn("pick_idea", available(self.w, self.w.resident("most")))

    def test_old_task_stops_chatter_until_human_is_asked(self):
        p = self.project("payalnik")
        c = self.w.resident("payalnik")
        self.s.add("tasks", project_id=p["id"], title="план", criteria="есть", assignee="payalnik", tick=0)
        self.assertIn("message", available(self.w, c))
        self.s.set("tick", 2)
        self.assertNotIn("message", available(self.w, c))
        self.assertIn("finish_task", available(self.w, c))
        self.do("payalnik", "ask_human", project_id=p["id"], kind="другое", what="а", why="б", cost="в", without="г")
        self.assertIn("message", available(self.w, c))

    def test_text_cut_by_quote_is_refused(self):
        with self.assertRaises(ValueError):
            schema.check("Где они жалуются на ", schema.text("x"))

    def test_human_letter_must_be_answered(self):
        self.w.human("letter", {"to": "all", "text": "аналоги смотрели?"})
        self.assertNotIn("say", available(self.w, self.w.resident("rupor")))
        self.do("rupor", "reply_human", letter_id=1, useful=False, text="нечего добавить", **self.NOTHING)
        self.do("schet", "reply_human", letter_id=1, useful=True, text="нашёл два", **self.NOTHING)
        self.assertIn("say", available(self.w, self.w.resident("rupor")))
        self.assertEqual(web.state(self.w)["letters"][0]["replies"], [{"char": "schet", "text": "нашёл два"}])
        self.w.human("letter", {"to": "rupor", "text": "а ты?"})
        with self.assertRaises(Refused):
            self.do("rupor", "reply_human", letter_id=2, useful=False, text="нечего", **self.NOTHING)

    def test_stalled_project_gets_attention(self):
        p = self.project()
        lead = self.w.resident(p["coordinator"])
        self.assertIn("invite", available(self.w, lead))
        self.assertNotIn("create_task", available(self.w, lead))
        self.s.add("members", project_id=p["id"], char="rupor", role="р", status="in")
        self.assertIn("create_task", available(self.w, lead))
        self.assertNotIn("say", available(self.w, lead))
        for _ in range(2):
            self.s.add("tasks", project_id=p["id"], stage="pain", title="х", criteria="у", assignee="rupor", status="done", tick=0)
        self.assertIn("ask_human", available(self.w, lead))
        self.assertNotIn("create_task", available(self.w, lead))
        self.do(lead.id, "ask_human", project_id=p["id"], kind="разговор с клиентом", what="а", why="б", cost="в", without="г")
        self.assertIn("say", available(self.w, lead))

    def test_old_database_is_upgraded(self):
        self.s.run("ALTER TABLE inbox DROP COLUMN letter_id")
        self.s.run("ALTER TABLE analyses DROP COLUMN rivals")
        self.s.run("ALTER TABLE requests DROP COLUMN taken")
        self.s.run("ALTER TABLE tasks DROP COLUMN for_human")
        from aiworld.store import Store
        fresh = Store(self.s.path)
        fresh.send("rupor", "x", "y", 1)
        self.assertEqual(fresh.value("SELECT letter_id FROM inbox"), 1)
        self.assertIsNone(fresh.value("SELECT max(taken) FROM requests"))
        self.assertIsNone(fresh.value("SELECT max(for_human) FROM tasks"))

    def test_human_taste_is_shown(self):
        self.w.human("idea_reject", {"id": self.idea(), "reason": "в здоровье не лезем"})
        self.assertIn("в здоровье не лезем", prompts.situation(self.w, self.w.resident("iskra"))[0])

    def test_coordinator_cancels_wrong_task(self):
        p = self.project("payalnik")
        self.do(p["coordinator"], "create_task", project_id=p["id"], assignee="payalnik", title="не туда", criteria="х")
        self.assertNotIn("cancel_task", available(self.w, self.w.resident("payalnik")))
        self.do(p["coordinator"], "cancel_task", task_id=1, reason="другой проект")
        self.assertEqual(self.s.value("SELECT status FROM tasks"), "cancelled")

    def test_oracle_catches_up_and_must_cite(self):
        for i in range(300):
            self.s.event("schet", "idea", f"событие {i} " + "х" * 300)
        self.s.set("oracle_event", self.s.value("SELECT max(id) FROM events"))
        seen = []
        real = self.engine.clients["main"].complete
        self.engine.clients["main"].complete = lambda c, m, sch: (seen.append(m[-1]["content"]), real(c, m, sch))[1]
        self.engine.oracle()
        self.assertIn("событие 299", seen[0])
        self.assertTrue(json.loads(self.s.value("SELECT evidence FROM lessons")))
        with self.assertRaises(ValueError):
            schema.check([], schema.many([1], least=1))

    def test_oracle_gives_advice_and_real_ticks(self):
        self.s.set("tick", 31)
        for i in range(6):
            self.s.event(HUMAN, "human", "я" * 800 + "конец")
        card = {"situation": "спорили (такт 226, 240), потом такт 30", "action": "а", "result": "б", "evidence": [1],
                "advice": "В следующий раз сначала спросить клиента, готов ли он платить."}
        seen = []
        self.engine.clients["main"].complete = lambda c, m, sch: (seen.append(m), Answer(json.dumps({"lessons": [card]}), 0.0))[1]
        self.engine.oracle()
        self.assertIn("конец", seen[0][-1]["content"])
        lesson = self.s.one("SELECT * FROM lessons")
        self.assertEqual(lesson["title"], card["advice"][:-1])
        self.assertEqual(lesson["situation"], "спорили (событие 226, 240), потом такт 30")
        card["advice"] = "Смена фокуса и приоритетов"
        self.engine.oracle()
        self.s.event(HUMAN, "human", "ещё")
        self.s.set("oracle_event", 0)
        self.engine.oracle()
        self.assertEqual(self.s.value("SELECT count(*) FROM lessons"), 1)  # тема без совета не принимается

    def test_promise_is_not_a_result(self):
        p = self.project("payalnik", "zanoza")
        self.do(p["coordinator"], "create_task", project_id=p["id"], assignee="payalnik", title="Список лавок", criteria="10 строк")
        for result in ("готово", "Начинаю составление списка из десяти лавок, скоро пришлю его команде",
                       "Список собран и лежит в файле shops/list.md, десять строк, все проверены"):
            with self.assertRaises(Refused):
                self.do("payalnik", "finish_task", task_id=1, result=result)
        ACTIONS["write_file"].apply(self.w, self.w.resident("payalnik"), {"project_id": p["id"], "name": "shops/list.md", "content": "1. Лавка"})
        self.do("payalnik", "finish_task", task_id=1, result="shops/list.md")
        self.assertIn("shops/list.md", prompts.situation(self.w, self.w.resident("zanoza"))[0].split("НА ТВОЕЙ ПРОВЕРКЕ")[1])

    def test_human_ask_becomes_a_debt(self):
        p = self.project("zanoza")
        lead = p["coordinator"]
        self.w.ask_human(p["id"], lead, "разговор с клиентом", "спросить техлидов", "б", "в", "г")
        self.assertNotIn("take_answer", available(self.w, self.w.resident(lead)))
        self.w.human("request", {"id": 1, "answer": "Не много времени. Пришли вопросы, передам", "done": True})
        options = available(self.w, self.w.resident(lead))
        self.assertIn("take_answer", options)
        self.assertNotIn("say", options)
        self.do(lead, "take_answer", request_id=1, asks_back=True)
        task = self.s.one("SELECT * FROM tasks")
        self.assertEqual((task["assignee"], task["for_human"]), (lead, 1))
        self.w.human("letter", {"to": lead, "text": "Где вопросы?"})  # повторная просьба вторую задачу не создаёт
        self.do(lead, "reply_human", letter_id=1, useful=True, text="ещё нет", project_id=p["id"])
        self.assertEqual(self.s.value("SELECT count(*) FROM tasks"), 1)
        self.assertNotIn("take_answer", available(self.w, self.w.resident(lead)))
        questions = "1. Кто проверяет код от ИИ? 2. Сколько минут уходит на одну проверку?"
        self.do(lead, "finish_task", task_id=1, result=questions)
        self.assertIn("Не много времени", prompts.situation(self.w, self.w.resident("zanoza"))[0].split("НА ТВОЕЙ ПРОВЕРКЕ")[1])
        self.do("zanoza", "review", task_id=1, accept=True, comment="есть")
        self.assertIn(questions, self.s.value("SELECT what FROM requests WHERE status='open'"))
        self.w.human("letter", {"to": lead, "text": "Пришли вопросы для техлидов"})  # уже сделано, второй раз не нужно
        self.do(lead, "reply_human", letter_id=2, useful=True, text="они у вас", project_id=p["id"])
        self.assertEqual(self.s.value("SELECT count(*) FROM tasks"), 1)

    def test_answer_without_ask_makes_no_task(self):
        p = self.project()
        lead = p["coordinator"]
        cases = [("согласен, после общения, проблема есть, ответы передал", 0),
                 ("Врачи ИИ не используют. Юрист говорит, что он придумывает факты.", 0),
                 ("Врачи против. Пришлите вопросы для юриста", 1)]
        for n, (answer, tasks) in enumerate(cases, 1):
            self.w.ask_human(p["id"], lead, "другое", "а", "б", "в", "г")
            self.w.human("request", {"id": n, "answer": answer, "done": True})
            self.do(lead, "take_answer", request_id=n, asks_back=True)
            self.assertEqual(self.s.value("SELECT count(*) FROM tasks"), tasks, answer)
        self.assertEqual(self.s.value("SELECT title FROM tasks"), "Человек просит: Пришлите вопросы для юриста")

    def test_quoted_questionnaire_is_not_an_ask(self):
        p = self.project()
        lead = p["coordinator"]
        self.w.ask_human(p["id"], lead, "разговор с клиентом", "Спросите: 1. Сколько времени уходит на проверку документов?", "б", "в", "г")
        (self.w.folder(p["id"]) / "form.md").write_text("Кто сейчас проверяет документы перед отправкой?", "utf-8")
        self.w.human("request", {"id": 1, "done": True, "answer": "Сколько времени уходит на проверку документов? Час.\n"
                                 "Кто сейчас проверяет документы перед отправкой? Юрист.\nПришлите ещё вопросы для бухгалтера"})
        self.do(lead, "take_answer", request_id=1, asks_back=True)
        self.assertEqual(self.s.value("SELECT title FROM tasks"), "Человек просит: Пришлите ещё вопросы для бухгалтера")

    def test_repeated_ask_after_delivery_is_heard(self):
        p = self.project()
        lead = p["coordinator"]
        old = "нужен список вопросов для интервью"
        for status in ("done", "todo"):
            self.s.add("tasks", project_id=p["id"], title=f"Человек просит: {old}, перепиши вопросы попроще", for_human=1, assignee=lead, status=status, tick=0)
        for n, answer in enumerate(("Нужен другой список вопросов для интервью", "Сократи вопросы до пяти, пожалуйста", "Перепиши вопросы попроще"), 1):
            self.w.ask_human(p["id"], lead, "другое", f"Вы просили: {old}\n\nГотово:\nКто проверяет документы?", "б", "в", "г")
            self.w.human("request", {"id": n, "done": False, "answer": answer})
            self.do(lead, "take_answer", request_id=n, asks_back=True)
            self.assertEqual(self.s.value("SELECT count(*) FROM tasks"), 2 + n, answer)

    def test_twin_request_refused(self):
        p = self.project("iskra")
        ask = lambda what: self.do("iskra", "ask_human", project_id=p["id"], kind="разговор с клиентом", what=what, why="б", cost="в", without="г")
        ask("Поговорить с юристом о проверке документов")
        with self.assertRaises(Refused):
            ask("Поговорить с опытным юристом, как идёт проверка документов")
        ask("Опубликовать объявление в городской группе")

    def test_only_recent_old_answers_are_taken(self):
        p = self.project()
        for tick in (1, 28):
            self.s.add("requests", project_id=p["id"], char=p["coordinator"], what="x", status="done", answer="да", tick=tick)
        self.s.set("tick", 31)
        spec = available(self.w, self.w.resident(p["coordinator"]))["take_answer"][1]
        self.assertEqual(spec["request_id"]["enum"], [2])

    def test_twin_task_refused(self):
        p = self.project("payalnik")
        make = lambda title: self.do(p["coordinator"], "create_task", project_id=p["id"], assignee="payalnik", title=title, criteria="есть")
        make("Составить список техлидов для интервью")
        with self.assertRaises(Refused):
            make("Собрать список техлидов для интервью")
        make("Рассчитать цену подписки для лавки")

    def test_stalled_project_before_new_idea(self):
        p = self.project()
        self.idea("Сиделки рядом")
        self.assertNotIn("pick_idea", available(self.w, self.w.resident(p["coordinator"])))

    def test_projects_do_not_mix(self):
        for title in ("AI Workflow Gate", "Expert Validation Gate (EVG)"):
            self.w.start_project(self.w.add_idea("iskra", title, "а", "б", "в", "г"), HUMAN)
        self.s.run("UPDATE projects SET coordinator='yakor'")
        self.s.run("INSERT OR IGNORE INTO members SELECT id,'yakor','к','in' FROM projects")
        task = dict(assignee="yakor", criteria="есть список")
        for title in ("Опросник для EVG", "Список для Expert Validation Gate"):
            self.assertEqual(self.w.stray(1, title), "Expert Validation Gate (EVG)")
            with self.assertRaises(Refused):
                self.do("yakor", "create_task", project_id=1, title=title, **task)
        both = "Поиск экспертов для EVG (AI Workflow Gate)"
        self.assertIsNone(self.w.stray(1, both))
        self.w.add_idea("iskra", "Pre-Shipment Compliance Audit для импортёров", "а", "б", "в", "г")
        self.assertTrue(self.w.stray(1, "Проверка спроса для Pre-Shipment Compliance Audit (Idea 11)"))
        self.w.human("idea_reject", {"id": 3, "reason": "не нужна"})  # иначе координатор обязан сначала ответить рынку
        self.do("yakor", "create_task", project_id=2, title="Опросник для EVG", **task)
        with self.assertRaises(Refused):  # чужое имя в названии сбивает исполнителя, даже рядом со своим
            self.do("yakor", "create_task", project_id=1, title="Чем AI Workflow Gate отличается от EVG", **task)
        self.s.run("UPDATE tasks SET project_id=1")
        self.assertIn("НЕ ТУДА", prompts.situation(self.w, self.w.resident("yakor"))[0])
        self.w.human("task_cancel", {"id": 1, "reason": "другой проект"})
        self.assertEqual(self.s.value("SELECT status FROM tasks WHERE id=1"), "cancelled")

    def test_confusing_names_refused(self):
        self.idea("AI Workflow Gate")
        with self.assertRaises(Refused):
            self.idea("AI Workflow Gate для команд")
        self.idea("Сиделки рядом")

    def test_other_projects_are_shown_apart(self):
        self.project("rupor")
        self.w.start_project(self.w.add_idea("iskra", "Сиделки рядом", "дети пожилых", "б", "в", "г"), HUMAN)
        story, _ = prompts.situation(self.w, self.w.resident("rupor"))
        self.assertIn("«Сиделки рядом»", story.split("Чужие проекты")[1])

    def test_revote(self):
        p = self.project("rupor")
        self.w.human("project_revote", {"id": p["id"]})
        self.assertEqual(self.w.idea(p["idea_id"])["status"], "voting")
        self.assertEqual(self.w.project(p["id"])["status"], "closed")
        self.cast(1, {c.id: "yes" for c in self.config.residents})
        self.engine.housekeeping()
        self.assertEqual(self.w.idea(p["idea_id"])["status"], "project")

    def test_ballot_hides_market(self):
        self.idea("Чужая затея")
        idea = self.idea("Та самая")
        self.w.open_motion("start", "yakor", "запустить проект «Та самая»", "верю", idea_id=idea)
        story, _ = prompts.situation(self.w, self.w.resident("schet"))
        self.assertIn("Та самая", story)
        self.assertNotIn("Чужая затея", story)

    def test_broken_feed_rests(self):
        c = self.w.resident("zanoza")
        with mock.patch.object(outside, "read_feed", side_effect=OSError("404")), self.assertRaises(Refused):
            ACTIONS["read_feeds"].apply(self.w, c, {"feed": c.feeds[0]})
        self.assertNotIn("read_feeds", available(self.w, c))
        self.s.set("tick", 31)
        self.assertIn("read_feeds", available(self.w, c))


class Focus(Case):
    """Качество важнее количества: проекты по очереди, слабое закрываем, человека бережём."""
    def two(self):
        self.config.world["max_active_projects"] = 1
        self.w.start_project(self.idea("Лавка"), HUMAN)
        self.w.start_project(self.idea("Сиделки"), HUMAN)

    def statuses(self):
        return [p["status"] for p in self.s.all("SELECT status FROM projects ORDER BY id")]

    def test_projects_go_one_by_one(self):
        self.two()
        self.assertEqual(self.statuses(), ["active", "waiting"])
        self.w.human("project_focus", {"id": 2})
        self.assertEqual(self.statuses(), ["waiting", "active"])
        self.engine.housekeeping()
        self.assertEqual(self.statuses(), ["waiting", "active"])
        self.w.human("project_close", {"id": 2, "reason": "не ищут"})
        self.assertEqual(self.statuses(), ["active", "closed"])

    def test_running_world_is_put_in_order(self):
        for title in ("Лавка", "Сиделки", "Таможня"):
            self.w.start_project(self.idea(title), HUMAN)
        self.config.world["max_active_projects"] = 1
        self.w.human("project_focus", {"id": 3})
        self.assertEqual(self.statuses(), ["waiting", "waiting", "active"])

    def test_waiting_requests_do_not_bother_human(self):
        self.two()
        self.w.ask_human(1, "yakor", "другое", "а", "б", "в", "г")
        self.assertEqual(len(web.state(self.w)["requests"]), 1)
        self.w.human("project_focus", {"id": 2})
        self.assertEqual(web.state(self.w)["requests"], [])

    def test_busy_city_wants_improvements_not_topics(self):
        self.two()
        self.idea("Третья")
        for c in ("yakor", "most", "forsazh"):
            self.assertNotIn("pick_idea", available(self.w, self.w.resident(c)))
        self.idea("Четвёртая тема")
        self.assertNotIn("propose_idea", available(self.w, self.w.resident("iskra")))
        lead = self.w.project(1)["coordinator"]
        self.s.run("INSERT OR IGNORE INTO members VALUES(1,'iskra','р','in')")
        better = dict(project_id=1, kind="функция", title="Напоминание о сроках", what="письмо за неделю", why="жалуются на опоздания", source_ids=[])
        self.do("iskra", "propose_improvement", **better)
        with self.assertRaises(Refused):
            self.do("iskra", "propose_improvement", **better)
        self.do(lead, "judge_improvement", improvement_id=1, take=True, reason="полезно")
        self.assertIn("Взяли в работу", prompts.situation(self.w, self.w.resident("iskra"))[0])

    def test_weak_project_is_closed_not_defended(self):
        p = self.project("rupor")
        lead = p["coordinator"]
        self.s.set("tick", 15)
        check = dict(project_id=p["id"], evidence="ничего", next="анкета")
        self.do(lead, "check_project", strength="без изменений", **check)
        self.assertFalse(self.s.value("SELECT count(*) FROM motions"))
        self.s.set("tick", 30)
        self.do(lead, "check_project", strength="без изменений", **check)  # второй раз подряд
        self.assertEqual(self.s.value("SELECT kind FROM motions"), "close")
        self.cast(1, {lead: "yes", "rupor": "yes"})
        self.engine.housekeeping()
        self.assertEqual(self.statuses(), ["closed"])
        self.assertIn("отсеял 1", self.s.value("SELECT text FROM events WHERE text LIKE '%проверка дала ответ%'"))

    def test_human_is_not_flooded(self):
        p = self.project("rupor")
        c = self.w.resident("rupor")
        for n in range(3):
            self.w.ask_human(p["id"], "rupor", "другое", f"а{n}", "б", "в", "г")
        self.assertNotIn("ask_human", available(self.w, c))
        self.assertNotIn("make_survey", available(self.w, c))
        self.s.run("UPDATE requests SET status='done', kind='разговор с клиентом', taken=1")
        with self.assertRaises(Refused):
            self.do("rupor", "ask_human", project_id=p["id"], kind="разговор с клиентом", what="ещё", why="б", cost="в", without="г")
        self.config.world["max_requests_per_10_ticks"] = 3
        self.assertNotIn("ask_human", available(self.w, c))

    def test_survey_and_its_answers(self):
        p = self.project("rupor")
        self.do("rupor", "make_survey", project_id=p["id"], title="Как вы возите груз", audience="импортёры", places="форум", intro="3 минуты",
                questions=["Что задерживали?", "Сколько стоило?", "Кто проверял?", "Как часто?"])
        text = (self.w.folder(p["id"]) / "surveys/1.txt").read_text("utf-8")
        self.assertIn("команда ИИ-моделей", text)
        self.assertIn("4. Как часто?", self.s.value("SELECT what FROM requests"))
        self.w.human("request", {"id": 1, "answer": "ответ " * 200, "done": True})
        self.assertIn("ответ ответ", (self.w.folder(p["id"]) / "answers/1.txt").read_text("utf-8"))

    def test_not_only_ai_services(self):
        ai = dict(customer="а", pain="б", test="в", source_ids=[], form="сервис", edge="г")
        self.idea("ИИ для лавки")
        self.idea("AI Gate")
        with self.assertRaises(Refused):
            self.do("rupor", "propose_idea", title="Помощник сиделки", solution="ИИ отвечает на вопросы", **ai)
        self.do("rupor", "propose_idea", title="Каталог пустых витрин", solution="таблица с адресами и ценами", **ai)


class Paid(Case):
    """Платные модели: лимит проверяется до запроса, расход записан, сбой не останавливает мир."""
    def setUp(self):
        super().setUp()
        self.e = self.w.experts = experts.Experts(self.config.experts, self.s)
        os.environ.update(DEEPSEEK_API_KEY="d", ANTHROPIC_API_KEY="a", DATAFORSEO_LOGIN="l", DATAFORSEO_PASSWORD="p")
        self.sent = []

    def answers(self, *replies):
        replies = list(replies)

        def post(url, headers, body, timeout):
            self.sent.append((url, headers, json.loads(json.dumps(body))))
            reply = replies.pop(0)
            if isinstance(reply, Exception):
                raise reply
            return reply
        mock.patch.object(experts, "post", post).start()

    @staticmethod
    def reply(text, stop="end_turn", **more):
        return {"content": [{"type": "web_search_tool_result", "content": [{"url": "https://a.example/1", "title": "А", "snippet": "цена 9"}]},
                            {"type": "text", "text": text}], "stop_reason": stop,
                "usage": {"input_tokens": 1000, "output_tokens": 100, "server_tool_use": {"web_search_requests": 1}}, **more}

    def test_no_key_no_call(self):
        del os.environ["DEEPSEEK_API_KEY"]
        self.answers()
        self.assertNotIn("ask_expert", available(self.w, self.w.resident("schet")))
        self.assertIn("Пример аналога", self.do("schet", "search", query="meat"))

    def test_search_goes_through_helper_and_is_counted(self):
        self.answers(self.reply("Есть три сервиса"))
        result = self.do("schet", "search", query="butcher software")
        self.assertIn("Есть три сервиса", result)
        self.assertIn("source_id=1: А", result)
        self.assertEqual(self.sent[0][2]["tools"], [{"type": "deepseek_web_search", "name": "deepseek_web_search"}])
        self.assertAlmostEqual(self.e.spent("helper"), (1000 * 0.3 + 100 * 1.2) / 1e6, places=6)

    def test_limit_is_checked_before_the_call(self):
        self.answers()
        self.s.add("spend", expert="helper", purpose="x", usd=0.5, day=__import__("datetime").date.today().isoformat())
        self.assertIn("Пример аналога", self.do("schet", "search", query="meat"))  # простой поиск вместо платного
        self.config.experts["usd_per_month"] = 0.5
        with self.assertRaises(experts.ExpertError):
            self.e.ask("judge", "x", "s", "q")
        self.assertEqual(self.sent, [])

    def test_lost_answer_is_counted_at_worst(self):
        self.answers(experts.Unsure("обрыв"))
        with self.assertRaises(experts.ExpertError):
            self.e.ask("judge", "x", "s", "q", searches=5)
        self.assertGreater(self.e.spent("judge"), 0.5)

    def test_idea_is_verified_before_the_vote(self):
        idea = self.idea()
        self.s.run("UPDATE ideas SET status='analyzed', coordinator='yakor' WHERE id=?", idea)
        self.assertNotIn("propose_start", available(self.w, self.w.resident("yakor")))
        card = {k: "да" for k in ("strongest", "weakest", "rivals", "market", "vs_llm", "advice", "test")} | {"score": 7, "verdict": "доработать"}
        self.answers(self.reply("ищу", "pause_turn", container={"id": "c1"}), self.reply(json.dumps(card)))
        self.engine.housekeeping()
        self.assertEqual(self.sent[1][2]["container"], "c1")
        self.assertEqual(self.sent[1][2]["messages"][-1]["role"], "assistant")
        self.assertEqual(self.sent[0][2]["output_config"]["effort"], "medium")
        self.assertNotIn("maxLength", json.dumps(self.sent[0][2]))
        self.do("yakor", "propose_start", idea_id=idea, pitch="берём")
        self.assertIn("7 из 10", prompts.motion_text(self.w, self.s.one("SELECT * FROM motions")))
        self.assertEqual(web.state(self.w)["ideas"][0]["check"]["score"], 7)

    def test_broken_judge_does_not_stop_the_world(self):
        idea = self.idea()
        self.s.run("UPDATE ideas SET status='analyzed', coordinator='yakor' WHERE id=?", idea)
        self.answers(experts.ExpertError("HTTP 500"), self.reply("{}", "refusal"))
        self.engine.housekeeping()
        self.engine.housekeeping()
        self.assertIn("propose_start", available(self.w, self.w.resident("yakor")))

    def test_human_asks_to_verify_running_project(self):
        self.project()
        self.w.human("idea_verify", {"id": 1})
        self.answers(self.reply("{}"))
        self.engine.housekeeping()
        self.assertEqual(self.s.get("verify"), [])
        self.assertEqual(len(self.sent), 1)

    def test_real_search_volume(self):
        p = self.project("schet")
        self.answers({"cost": 0.09, "tasks": [{"status_code": 20000, "result": [
            {"keyword": "customs check", "search_volume": 2900, "cpc": 7.9, "competition": "HIGH"}]}]})
        result = self.do("schet", "measure_demand", idea_id=1, queries=["customs check", "import audit", "hs code help"], language="en", country="США")
        self.assertIn("customs check: 2900, реклама 7.9 USD", result)
        self.assertEqual(self.sent[0][2][0]["location_code"], 2840)
        self.assertIn("2900", prompts.project_text(self.w, p))
        self.assertEqual(self.e.spent("demand"), 0.09)

    def test_keys_file(self):
        path = self.dir / "keys.env"
        path.write_text("# ключи\nDEEPSEEK_API_KEY=other\nNEW_KEY_X = 'v'\nEMPTY=\n")
        self.assertEqual(experts.load_keys(path), ["DEEPSEEK_API_KEY", "NEW_KEY_X"])
        self.assertEqual((os.environ["DEEPSEEK_API_KEY"], os.environ["NEW_KEY_X"]), ("d", "v"))
        with self.assertRaises(experts.ExpertError):
            experts.post("http://example.com", {}, {}, 1)


class Loop(Case):
    def test_long_demo_run(self):
        self.engine.run(40)
        for table in ("ideas", "analyses", "motions", "projects", "tasks", "meetings", "lessons", "dataset"):
            self.assertTrue(self.s.value(f"SELECT count(*) FROM {table}"), table)
        self.assertFalse(self.s.value("SELECT count(*) FROM calls WHERE ok=0"))
        self.assertEqual(self.s.tick, 40)
        web.state(self.w)

    def test_model_outage_resumes_same_character(self):
        real = self.engine.clients["main"].complete
        seen = []

        def flaky(char, messages, spec):
            seen.append(char.id)
            if len(seen) == 3:
                raise ModelDown("нет связи")
            return real(char, messages, spec)
        self.engine.clients["main"].complete = flaky
        with self.assertRaises(ModelDown):
            self.engine.tick()
        stopped = seen[-1]
        self.assertTrue(self.engine.tick())
        self.assertEqual((seen[3], self.s.tick), (stopped, 1))

    def test_bad_answer_gets_one_fix(self):
        answers = iter(["мусор", json.dumps({"thought": "а", "do": {"action": "rest"}})])
        self.engine.clients["main"].complete = lambda *a: Answer(next(answers), 0)
        self.engine.turn(self.w.resident("rupor"))
        self.assertEqual([r["ok"] for r in self.s.all("SELECT ok FROM calls ORDER BY id")], [0, 1])

    def test_cut_answer_is_kept_for_study(self):
        def cut(*a):
            raise BadAnswer("оборван", Answer("да да да", 9.0, 5, 2500))
        self.engine.clients["main"].complete = cut
        self.engine.turn(self.w.resident("rupor"))
        self.assertEqual(self.s.one("SELECT output, tokens_out FROM calls"), {"output": "да да да", "tokens_out": 2500})

    def test_letters_survive_broken_answer(self):
        self.w.human("letter", {"to": "rupor", "text": "привет"})
        self.engine.clients["main"].complete = lambda *a: Answer("мусор", 0)
        self.engine.turn(self.w.resident("rupor"))
        self.assertEqual(self.s.value("SELECT seen FROM inbox"), 0)

    def test_day_limit_stops_calls(self):
        from aiworld.engine import DayLimit
        self.config.world["max_calls_per_day"] = 2
        with self.assertRaises(DayLimit):
            self.engine.tick()
        self.assertEqual(self.s.value("SELECT count(*) FROM calls"), 2)

    def test_prompt_fits_limit(self):
        self.config.models["main"]["prompt_chars"] = 12000
        p = self.project("payalnik")
        for i in range(12):
            self.s.send("payalnik", HUMAN, "очень длинное письмо " * 200)
        sizes = []
        real = self.engine.clients["main"].complete
        self.engine.clients["main"].complete = lambda c, m, s: (sizes.append(sum(len(x["content"]) for x in m)), real(c, m, s))[1]
        for _ in range(5):
            self.engine.turn(self.w.resident("payalnik"))
        self.assertTrue(p and sizes)
        self.assertLess(max(sizes), 12200)

    def test_demo_and_real_do_not_mix(self):
        with self.assertRaises(SystemExit):
            Engine(self.config, demo=False)


class Safety(Case):
    def test_paths_stay_inside(self):
        for bad in ("../x", "/etc/passwd", "a/../../x", ".", "a\0b", ""):
            with self.assertRaises(ValueError):
                outside.safe_path(self.dir, bad)
        self.assertEqual(outside.safe_path(self.dir, "a/b.py"), self.dir.resolve() / "a/b.py")

    def test_private_addresses_refused(self):
        for bad in ("http://127.0.0.1/", "http://169.254.169.254/x", "http://[::1]/", "file:///etc/passwd", "http://10.0.0.1/"):
            with self.assertRaises(ValueError):
                outside.assert_public(bad)

    def test_only_found_sources_can_be_opened(self):
        self.assertNotIn("open_source", available(self.w, self.w.resident("iskra")))
        self.do("iskra", "read_feeds", feed=self.w.resident("iskra").feeds[0])
        params = available(self.w, self.w.resident("iskra"))["open_source"][1]
        self.assertEqual(params["source_id"]["enum"], [1])

    def test_feeds(self):
        rss = b"<rss><channel><item><title>A &amp;amp; B</title><link>https://a.b/1</link><description>&lt;p&gt;x&lt;/p&gt;</description></item></channel></rss>"
        atom = b'<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>T</title><link href="https://a.b/2"/><summary>s</summary></entry></feed>'
        self.assertEqual(outside.parse_feed(rss), [{"title": "A & B", "url": "https://a.b/1", "summary": "x"}])
        self.assertEqual(outside.parse_feed(atom)[0]["url"], "https://a.b/2")

    def test_no_outward_actions(self):
        """Новое действие, которое выходит наружу, должно быть осознанным решением."""
        self.assertEqual({a.name for a in ACTIONS.values() if a.kind == "look"},
                         {"read_feeds", "search", "open_source", "recall", "ask_oracle", "write_file", "read_file", "run_code", "remember", "cancel_task",
                          "measure_demand", "ask_expert"})

    def test_open_search_reads_both_places(self):
        pages = {"hn.algolia.com": {"hits": [{"title": "Show HN", "url": None, "objectID": "1", "points": 5}]},
                 "api.github.com": {"items": [{"full_name": "a/b", "html_url": "https://github.com/a/b", "stargazers_count": 3}]}}
        with mock.patch.object(outside, "fetch", lambda url, trusted: json.dumps(pages[url.split("/")[2]]).encode()):
            self.assertEqual([x["url"] for x in outside.search_open("x")],
                             ["https://news.ycombinator.com/item?id=1", "https://github.com/a/b"])

    @unittest.skipUnless(outside.docker_ready(), "нет Docker")
    def test_sandbox(self):
        (self.dir / "t.py").write_text("print(2+2)")
        self.assertTrue(outside.run_python(self.dir, "t.py", "python:3.13-slim", 60).startswith("4"))


class Api(Case):
    def setUp(self):
        super().setUp()
        self.server = web.make_server(self.config, "127.0.0.1", 0)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.key = web.token(self.config)

    def call(self, path, body=None, key=None):
        request = urllib.request.Request(f"http://127.0.0.1:{self.server.server_port}{path}",
                                         json.dumps(body).encode() if body is not None else None,
                                         {"Authorization": "Bearer " + (self.key if key is None else key)})
        try:
            with urllib.request.urlopen(request) as r:
                return r.status, json.load(r)
        except urllib.error.HTTPError as e:
            return e.code, json.load(e)

    def test_key_required(self):
        self.assertEqual(self.call("/api/state", key="x")[0], 401)
        self.assertEqual(self.call("/api/command", {"command": "pause"}, key="")[0], 401)
        self.assertFalse(self.s.get("paused"))

    def test_commands(self):
        self.assertEqual(self.call("/api/state")[0], 200)
        idea = self.idea()
        self.assertEqual(self.call("/api/command", {"command": "idea_approve", "id": idea})[0], 200)
        self.assertEqual(self.call("/api/state")[1]["projects"][0]["stage"], "pain")
        self.assertEqual(self.call("/api/command", {"command": "idea_approve", "id": 99})[0], 400)
        self.assertEqual(self.call("/api/command", {"command": "fact", "project_id": 1, "metric": "paid", "value": "nan", "note": "x"})[0], 400)
        self.assertEqual(self.call("/api/file?project=1&name=../../token")[0], 404)


class ModelClient(unittest.TestCase):
    """Настоящий HTTP: что именно уходит на сервер модели."""

    def setUp(self):
        test, self.got, self.code, self.stop = self, [], 200, "eos"

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a): pass

            def send(self, data):
                body = json.dumps(data).encode()
                self.send_response(test.code)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                self.send([{"id": 0, "path": "lora/a.gguf"}, {"id": 1, "path": "lora/iskra.gguf"}])

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                if self.path == "/apply-template":
                    return self.send({"prompt": "готовый запрос"})
                test.got.append(body)
                if self.path == "/completion":
                    return self.send({"content": "{}", "stop_type": test.stop})
                self.send({"choices": [{"message": {"content": "{}"}, "finish_reason": "stop"}]})
        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.char = configs.load(ROOT).characters["iskra"]

    def ask(self, lora_kind, lora):
        client = Client({"url": f"http://127.0.0.1:{self.server.server_port}/v1", "model": "base", "server": lora_kind})
        client.complete(dataclasses.replace(self.char, lora=lora), [], {})
        return self.got[-1]

    def test_lora(self):
        self.assertEqual(self.ask("llamacpp", "iskra.gguf")["lora"], [{"id": 1, "scale": 1.0}])
        self.assertEqual(self.ask("llamacpp", None)["lora"], [])
        self.assertEqual(self.ask("vllm", "iskra")["model"], "iskra")
        self.assertEqual(self.ask("vllm", None)["model"], "base")
        with self.assertRaises(ModelDown):
            self.ask("llamacpp", "нет.gguf")

    def test_llamacpp_schema_from_first_token(self):
        self.ask("llamacpp", None)
        self.assertEqual((self.got[-1]["prompt"], self.got[-1]["json_schema"]), ("готовый запрос", {}))
        self.stop = "limit"
        with self.assertRaises(BadAnswer):
            self.ask("llamacpp", None)

    def test_overload_means_wait(self):
        self.code = 503
        with self.assertRaises(ModelDown):
            self.ask("openai", None)


if __name__ == "__main__":
    unittest.main()
