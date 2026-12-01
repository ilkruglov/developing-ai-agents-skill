---
name: developing-ai-agents
description: Use when designing, building, reviewing, debugging or evaluating an AI agent - any system where a model calls tools, changes external systems or works over several steps (assistant, bot, copilot, autonomous worker), even if it is never called an agent - or the environment that steers one, Claude Code and Codex included - a Skill, system prompt, CLAUDE.md or AGENTS.md, hook, MCP server, subagent and when to delegate to it. Covers architecture, context and prompt caching, tool contracts, Harness checks and recovery, memory and knowledge, evals and release gates (is a prompt or model change better), trace diagnosis, post-training, self-evolution, event ingress, voice, computer use, multi-agent. Not for code with no model in the loop, one-off text-generation prompts, or document search and ML training outside an agent. Not for AI infrastructure - GPU sizing, KV cache, serving capacity, parallelism, cost per token on hardware (use designing-ai-infra); an agent's own context, token use, cost and latency stay here.
---

Read this whole file before you act - about 4500 tokens. Unless the whole file is already in your context, use `cat`, and if the output is cut, read the rest in parts; never stop at `head`, `rg` or a few lines: the second half holds the book's cross-cutting rules, the answer format and the list of all materials.

# Разработка AI-агентов

Скилл опирается на книгу Bojie Li «AI-агенты изнутри: принципы проектирования и инженерная практика» (русское издание 3.1) и на факты текущего проекта. Агент = модель + Harness; Harness = управление контекстом + интерфейс инструментов + ограничения + верификация + исправление. Агент взаимодействует со средой: файлами и процессами в песочнице, внешними базами данных, веб-страницами, пользователями и физическим миром (`references/source-book/chapter1.md:324`).

## Как работать

1. **Выполнено — значит видно в мире.** Задача считается сделанной только по следу во внешней среде: статусу транзакции, выписке, прошедшему тесту, файлу. Слова агента, сотрудника или контрагента — заявление, а не доказательство (`references/source-book/introduction.md:3`, `references/source-book/chapter1.md:324`). Для любого агента первым делом назови, каким внешним свидетельством подтверждается его работа.
2. **Сначала — что делегируют.** До выбора архитектуры выясни, от какого этапа работы пользователь хочет избавиться и в каком хочет участвовать сам (`references/source-book/chapter1.md:421`).
3. **Сначала найди этап сбоя.** Прежде чем править промпт, определи, где сломалось: инструкции, организация информации или механизм выполнения (`references/source-book/chapter1.md:399`). Результат оценки ухудшился — сначала проверь саму систему оценки: инициализацию задач, ресурсы, валидатор, условия теста (`references/source-book/chapter7.md:707`).
4. **Факт, гипотеза, что измерить.** Отделяй подтверждённое трассой, логом, тестом или кодом от гипотезы о причине; для неизмеренного предложи замер, гипотезу причиной не называй. В разборе сбоя различай непосредственную ошибку, гипотезу о причине и последующие симптомы (`references/source-book/chapter7.md:382`).
5. **Критичное — вне модели.** Права на операции задают доверенная идентификация и правила авторизации, бюджет — среда выполнения и квоты, внешние действия выполняют инструменты и окружение; критичные для безопасности проверки выполняются вне контекста модели, а не в промпте (`references/source-book/chapter1.md:557`, `references/source-book/afterword.md:51`).
6. **Только чтение при разборе и ревью**, пока пользователь не попросил менять систему. Факты о текущих моделях, API, ценах и протоколах сверяй с первичными источниками и называй дату. Оба правила — практика скилла.

## Маршрут по задаче

| Запрос | Плейбук | Шаблон |
|---|---|---|
| спроектировать агента, выбрать режим оркестрации | [design-agent](references/playbooks/design-agent.md) | [agent-design](references/templates/agent-design.md) |
| контекст, кэш префикса, панель состояния, сжатие, субагент | [context-design](references/playbooks/context-design.md) | раздел "Контекст" в agent-design |
| написать или починить Skill, системный промпт, CLAUDE.md; Skill не срабатывает | [skill-and-instructions](references/playbooks/skill-and-instructions.md) | [skill-spec](references/templates/skill-spec.md) |
| инструмент, MCP-сервер, исполнитель; форма возможности | [tool-design](references/playbooks/tool-design.md) | [tool-contract](references/templates/tool-contract.md) |
| ревью агентной системы | [harness-review](references/playbooks/harness-review.md) | [harness-spec](references/templates/harness-spec.md) |
| сбои, повторы, восстановление, смена поставщика, обрыв вывода | [failure-recovery](references/playbooks/failure-recovery.md) | — |
| память пользователя, база знаний, RAG | [memory-and-knowledge](references/playbooks/memory-and-knowledge.md) | [memory-and-knowledge-policy](references/templates/memory-and-knowledge-policy.md) |
| где чинить работающего агента; выпустить изменение из опыта | [continual-evolution](references/playbooks/continual-evolution.md) | [update-proposal](references/templates/update-proposal.md) |
| нужно ли дообучение и какое | [post-training-decision](references/playbooks/post-training-decision.md) | — |
| построить или починить оценку; сравнить варианты | [build-evals](references/playbooks/build-evals.md) | [eval-plan](references/templates/eval-plan.md) |
| разобрать неудачную траекторию или отчёт бенчмарка | [diagnose-trace](references/playbooks/diagnose-trace.md) | [trace-diagnosis](references/templates/trace-diagnosis.md) |
| асинхронный агент, события из нескольких источников, прерывания | [async-events](references/playbooks/async-events.md) | [ingress-spec](references/templates/ingress-spec.md) |
| голосовой агент, realtime | [voice-realtime](references/playbooks/voice-realtime.md) | — |
| Computer Use, GUI- или мобильный агент | [ch06](references/chapters/ch06-interaction.md) (раздел Computer Use); конструкция — [design-agent](references/playbooks/design-agent.md), [tool-design](references/playbooks/tool-design.md) | — |
| один агент или несколько; роли, передача работы | [multi-agent-choice](references/playbooks/multi-agent-choice.md) | [subagent-brief](references/templates/subagent-brief.md) |
| известен симптом, неизвестна причина | [symptoms](references/symptoms.md) | — |
| что говорит книга по теме | [source-map](references/source-map.md), конспект главы | — |

Загружай только нужные файлы.

## Сквозные правила книги

- **Режим оркестрации — по свойству задачи.** Данных достаточно и результат определён — однократный вызов; одни и те же шаги повторяются — рабочий процесс; путь меняется по обратной связи среды — автономный агент (`references/source-book/chapter1.md:459`). Рабочий процесс и автономного агента можно сочетать: программа задаёт критические этапы, условия проверки и полномочия, агент работает внутри узлов, где нужны гибкие решения (`references/source-book/chapter1.md:517`). Начинай с самого простого решения, способного выполнить задачу, и добавляй новые механизмы, лишь когда оценка выявила устойчивую проблему (`references/source-book/chapter1.md:421`). Не добавляй ветвление под каждый новый сценарий: семантические решения, которые модель могла бы принимать по контексту, постепенно превратятся в трудно сопровождаемые фиксированные правила. Лучше дать достаточно способному агенту ясную цель, нужный контекст и комбинируемые инструменты, а правила, которые должны соблюдаться всегда (полномочия, защита исходных материалов, атомарная публикация), обеспечить программой. Специализированный валидатор, независимого агента или детерминированный процесс добавляют, когда оценка показала, что система постоянно ошибается в задачах одного типа. Сложность структуры определяют бизнес-ограничения и реальные неудачи (`references/source-book/chapter1.md:459`).
- **Где чинить.** Не хватало фактов → знания; факты были, но один и тот же шаг постоянно пропускался → промпт или Skill; условия и результат точно описываются → программа; только трудноописуемые суждения → параметры модели (`references/source-book/chapter9.md:65`, `references/source-book/chapter9.md:440`).
- **Изменение проверяют дважды:** на граничном наборе (что должно исправиться) и на наборе сохранения (что не должно сломаться); правку делай минимальной и обратимой (`references/source-book/chapter1.md:610`).
- Все пять сквозных паттернов книги — конспект [ch01](references/chapters/ch01-agent-foundations.md), запись «Сквозные паттерны проектирования» (`references/source-book/chapter1.md:610`).
- **Оценивают агента целиком** — модель вместе с Harness, варианты — на одинаковых задачах в одинаковых условиях (`references/source-book/chapter7.md:3`). Метрику выбирают под способ использования (`references/source-book/chapter7.md:80`): Pass@k — успешна хотя бы одна из k попыток (`references/source-book/chapter7.md:84`), Pass^k — успешен каждый из k запусков (`references/source-book/chapter7.md:94`).
- **Несколько агентов.** Сначала спроси, что приносит ещё один участник: новые свидетельства, другой путь поиска, иное профессиональное суждение или меньшее ожидание за счёт параллельной работы; прирост информации оценивают раньше, чем выигрыш от параллельной работы и изоляции контекста. Базовая линия — хорошо настроенный одиночный агент; роли добавляй, когда выигрыш в качестве или времени окупает коммуникацию, повторные вычисления и сопровождение (`references/source-book/chapter10.md:25`). Сравнивай по качеству, времени и общим затратам, дав обоим вариантам по возможности одинаковые свидетельства, задачу и критерии приёмки (`references/source-book/chapter10.md:761`) и сопоставимый бюджет (`references/source-book/reference-answers.md:429`).

## Формат ответа

1. **Решение или диагноз** — в первых строках, с условием, при котором оно меняется.
2. **Факт / гипотеза / что измерить.**
3. **Что делегировано и чем подтверждается выполнение.**
4. **Конструкция** — компоненты, контракты, пути отказа; или **разбор** — первая ошибка, категория, регрессионная задача.
5. **Проверка** — какие задачи, метрики и порог выпуска.
6. **Риски и откат.**
7. **Источники книги** — `references/source-book/*.md:строка`, только для применённых идей.

По умолчанию до 1200 слов; заполненный шаблон — по запросу.

## Все материалы

Конспекты глав по разделам книги 3.1: [ch00](references/chapters/ch00-preface.md) · [ch01](references/chapters/ch01-agent-foundations.md) · [ch02](references/chapters/ch02-context-engineering.md) · [ch03](references/chapters/ch03-memory-and-knowledge.md) · [ch04](references/chapters/ch04-tools.md) · [ch05](references/chapters/ch05-coding-agents.md) · [ch06](references/chapters/ch06-interaction.md) · [ch07](references/chapters/ch07-evaluation.md) · [ch08](references/chapters/ch08-post-training.md) · [ch09](references/chapters/ch09-continual-evolution.md) · [ch10](references/chapters/ch10-multi-agent.md) · [ch11](references/chapters/ch11-afterword.md) · [ch12](references/chapters/ch12-reference-answers.md)

Справочники: [glossary](references/glossary.md) · [symptoms](references/symptoms.md) · [source-map](references/source-map.md). Полный текст книги — `references/source-book/`.
