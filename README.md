# MMORPG Live

Международная платформа с механиками MMORPG, которая **помогает создать бизнес и повышает вероятность его успеха** (D-102). Она проводит команду за руку с нуля и до денег: спрос, команда, юрлицо, кошелёк, документы, учёт, продвижение. Браузерный киберпанк-мир, ИИ и рабочая среда объединяют специалистов, авторов идей, заказчиков и инвесторов. Платформа гарантирует правила и безопасность отношений между участниками, но не является работодателем и не гарантирует доход.

**Концепция v2:** [GDD](docs/GDD.md) · [Аудит и сверка](docs/CONCEPT-AUDIT.md) · [Открытые вопросы](docs/OPEN-QUESTIONS.md)

**Функциональные спецификации:** [путь пользователя](docs/functional/USER-JOURNEY.md) · [навыки и прогрессия](docs/functional/SKILL-PROGRESSION.md) · [жизненный цикл проекта](docs/functional/PROJECT-LIFECYCLE.md) · [подбор команд](docs/functional/TEAM-MATCHMAKING.md) (в работе)

**Принцип и УТП — отсутствие границ**, тормозящих развитие и взаимодействие людей и технологий. Международный проект с первого дня. Полный функционал на запуске, без урезанного MVP.

![Референс стиля](assets/style-reference.jpg)

## Как устроен этот репозиторий

Концепт разбит на **разделы** (слои, механики, динамики, инфраструктура, мир, ИИ, экономика и т.д.). Каждый раздел — отдельная единица работы:

| Что | Где |
|---|---|
| Документ раздела | `sections/NN-slug/README.md` |
| Ветка проработки | `section/NN-slug` |
| Задача | GitHub Issue с меткой `section:*` и чек-листом критериев закрытия |
| Веха | Milestone «NN · Название» |
| Первый мир из ИИ-жителей: код и запуск | [world/](world/README.md) |
| Решения | [DECISIONS.md](DECISIONS.md) — журнал всех принятых решений |
| Термины | [GLOSSARY.md](GLOSSARY.md) |

Раздел **закрывается**, когда все его критерии закрытия выполнены и PR из ветки раздела смержен в `main`. Процесс подробно: [docs/PROCESS.md](docs/PROCESS.md). Онбординг ПМа: [docs/PM-ONBOARDING.md](docs/PM-ONBOARDING.md).

## Разделы

Статусы: 🟡 Каркас → 🔵 В проработке → 🟣 На ревью → 🟢 Закрыт

| # | Раздел | Статус | Ветка | Issue |
|---|---|---|---|---|
| 00 | [Видение, принципы и УТП](sections/00-vision/README.md) | 🟡 Каркас | `section/00-vision` | [#1](../../issues/1) |
| 01 | [Целевая аудитория и сегменты](sections/01-audience/README.md) | 🟡 Каркас | `section/01-audience` | [#2](../../issues/2) |
| 02 | [Основной игровой цикл и динамики](sections/02-core-loop/README.md) | 🟡 Каркас | `section/02-core-loop` | [#3](../../issues/3) |
| 03 | [Многогранник умений, классы и роли](sections/03-skill-polygon/README.md) | 🟡 Каркас | `section/03-skill-polygon` | [#4](../../issues/4) |
| 04 | [Класс Наставники](sections/04-mentors/README.md) | 🟡 Каркас | `section/04-mentors` | [#5](../../issues/5) |
| 05 | [Социальный рейтинг и репутация](sections/05-social-rating/README.md) | 🟡 Каркас | `section/05-social-rating` | [#6](../../issues/6) |
| 06 | [Прокачка, тесты-«боссы» и квесты](sections/06-progression/README.md) | 🟡 Каркас | `section/06-progression` | [#7](../../issues/7) |
| 07 | [Проекты и комната проекта](sections/07-project-room/README.md) | 🟡 Каркас | `section/07-project-room` | [#8](../../issues/8) |
| 08 | [Доли, договор клана и управление](sections/08-equity-governance/README.md) | 🟡 Каркас | `section/08-equity-governance` | [#9](../../issues/9) |
| 09 | [Роль ИИ](sections/09-ai/README.md) | 🟡 Каркас | `section/09-ai` | [#10](../../issues/10) |
| 10 | [Мир, постройки и визуал](sections/10-world/README.md) | 🟡 Каркас | `section/10-world` | [#11](../../issues/11) |
| 11 | [Экономика и монетизация](sections/11-economy/README.md) | 🔵 В проработке | `section/11-economy` | [#12](../../issues/12) |
| 12 | [Инвесторы](sections/12-investors/README.md) | 🟡 Каркас | `section/12-investors` | [#13](../../issues/13) |
| 13 | [Смарт-контракты, эскроу и расчёты](sections/13-smart-contracts/README.md) | 🟡 Каркас | `section/13-smart-contracts` | [#14](../../issues/14) |
| 14 | [Правовое: крипто-юрлицо, IP, юрисдикция](sections/14-legal-ip/README.md) | 🟡 Каркас | `section/14-legal-ip` | [#15](../../issues/15) |
| 15 | [Мотивация и удержание](sections/15-motivation/README.md) | 🟡 Каркас | `section/15-motivation` | [#16](../../issues/16) |
| 16 | [Go-to-market и сообщество](sections/16-go-to-market/README.md) | 🟡 Каркас | `section/16-go-to-market` | [#17](../../issues/17) |
| 17 | [Технологическая архитектура и инфраструктура](sections/17-tech-architecture/README.md) | 🟡 Каркас | `section/17-tech-architecture` | [#18](../../issues/18) |
| 18 | [Безопасность, анти-фрод и модерация](sections/18-trust-safety/README.md) | 🟡 Каркас | `section/18-trust-safety` | [#19](../../issues/19) |
| 19 | [Roadmap разработки и ресурсы](sections/19-delivery/README.md) | 🟡 Каркас | `section/19-delivery` | [#20](../../issues/20) |
| 20 | [ИИ-жители](sections/20-ai-residents/README.md) | 🔵 В проработке | `claude/project-thread-9q9xf4` | [#31](../../issues/31) |

## Источники

- Исходный концепт-документ (v1, 01–02.12.2026): [docs/concept-v1.md](docs/concept-v1.md). Раздел «Скоуп MVP» в нём отменён решением D-020.
