# MMORPG Live

Браузерная киберпанк-MMO с открытым миром, где квесты — реальные проекты, а прокачка — реальные навыки. Игроки собираются в кланы, ИИ ведёт проекты и управляет миром, платформа гарантирует все расчёты через смарт-контракты и сводит команды с инвесторами.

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
| Решения | [DECISIONS.md](DECISIONS.md) — журнал всех принятых решений |
| Термины | [GLOSSARY.md](GLOSSARY.md) |

Раздел **закрывается**, когда все его критерии закрытия выполнены и PR из ветки раздела смержен в `main`. Процесс подробно: [docs/PROCESS.md](docs/PROCESS.md). Онбординг ПМа: [docs/PM-ONBOARDING.md](docs/PM-ONBOARDING.md).

## Разделы

Статусы: 🟡 Каркас → 🔵 В проработке → 🟣 На ревью → 🟢 Закрыт

| # | Раздел | Статус | Ветка |
|---|---|---|---|
| 00 | [Видение, принципы и УТП](sections/00-vision/README.md) | 🟡 Каркас | `section/00-vision` |
| 01 | [Целевая аудитория и сегменты](sections/01-audience/README.md) | 🟡 Каркас | `section/01-audience` |
| 02 | [Основной игровой цикл и динамики](sections/02-core-loop/README.md) | 🟡 Каркас | `section/02-core-loop` |
| 03 | [Многогранник умений, классы и роли](sections/03-skill-polygon/README.md) | 🟡 Каркас | `section/03-skill-polygon` |
| 04 | [Класс Наставники](sections/04-mentors/README.md) | 🟡 Каркас | `section/04-mentors` |
| 05 | [Социальный рейтинг и репутация](sections/05-social-rating/README.md) | 🟡 Каркас | `section/05-social-rating` |
| 06 | [Прокачка, тесты-«боссы» и квесты](sections/06-progression/README.md) | 🟡 Каркас | `section/06-progression` |
| 07 | [Проекты и комната проекта](sections/07-project-room/README.md) | 🟡 Каркас | `section/07-project-room` |
| 08 | [Доли, договор клана и управление](sections/08-equity-governance/README.md) | 🟡 Каркас | `section/08-equity-governance` |
| 09 | [Роль ИИ](sections/09-ai/README.md) | 🟡 Каркас | `section/09-ai` |
| 10 | [Мир, постройки и визуал](sections/10-world/README.md) | 🟡 Каркас | `section/10-world` |
| 11 | [Экономика и монетизация](sections/11-economy/README.md) | 🟡 Каркас | `section/11-economy` |
| 12 | [Инвесторы](sections/12-investors/README.md) | 🟡 Каркас | `section/12-investors` |
| 13 | [Смарт-контракты, эскроу и расчёты](sections/13-smart-contracts/README.md) | 🟡 Каркас | `section/13-smart-contracts` |
| 14 | [Правовое: крипто-юрлицо, IP, юрисдикция](sections/14-legal-ip/README.md) | 🟡 Каркас | `section/14-legal-ip` |
| 15 | [Мотивация и удержание](sections/15-motivation/README.md) | 🟡 Каркас | `section/15-motivation` |
| 16 | [Go-to-market и сообщество](sections/16-go-to-market/README.md) | 🟡 Каркас | `section/16-go-to-market` |
| 17 | [Технологическая архитектура и инфраструктура](sections/17-tech-architecture/README.md) | 🟡 Каркас | `section/17-tech-architecture` |
| 18 | [Безопасность, анти-фрод и модерация](sections/18-trust-safety/README.md) | 🟡 Каркас | `section/18-trust-safety` |
| 19 | [Roadmap разработки и ресурсы](sections/19-delivery/README.md) | 🟡 Каркас | `section/19-delivery` |

## Источники

- Исходный концепт-документ (v1, 01–02.12.2026): [docs/concept-v1.md](docs/concept-v1.md). Раздел «Скоуп MVP» в нём отменён решением D-020.
