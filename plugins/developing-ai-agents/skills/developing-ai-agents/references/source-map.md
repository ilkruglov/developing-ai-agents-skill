# Карта книги

Где в книге Bojie Li «AI-агенты изнутри: принципы проектирования и инженерная практика» (русское издание 3.1) разобрана тема и в каком конспекте её искать.
Плюс происхождение текста, правила чтения ссылок, девять пометок русского издания и порядок обновления скилла при новой редакции книги.

## Откуда книга

- Оригинал: [bojieli/ai-agent-book](https://github.com/bojieli/ai-agent-book), версия post-v3.1, коммит `b8cdc9c0` (`b8cdc9c0470836bb1e78514baeb52d831597a6ef`).
- Перевод: [ilkruglov/ai-agent-book](https://github.com/ilkruglov/ai-agent-book), «Русский перевод: community edition», издание 3.1, коммит `ff476269` (`ff476269c24e5090f91341d755192af0197998a7`), каталог `updates/v3.1/book`.
- Вложенная копия — `references/source-book/`: 13 файлов этого каталога, побайтно (сверка sha256 по каждому файлу).
- Те же коммиты и каталог записаны в `scripts/build_source_lock.py`, `SOURCE.json` и `NOTICE` (в корне репозитория и в `plugins/developing-ai-agents/`) и в `README.md`.

| Файл книги | Что в нём | Конспект |
|---|---|---|
| `introduction.md` | Предисловие | [ch00](chapters/ch00-preface.md) |
| `chapter1.md` | Введение в AI-агентов | [ch01](chapters/ch01-agent-foundations.md) |
| `chapter2.md` | Инженерия контекста | [ch02](chapters/ch02-context-engineering.md) |
| `chapter3.md` | Память пользователя и база знаний | [ch03](chapters/ch03-memory-and-knowledge.md) |
| `chapter4.md` | Инструменты | [ch04](chapters/ch04-tools.md) |
| `chapter5.md` | Coding Agent и универсальный агент | [ch05](chapters/ch05-coding-agents.md) |
| `chapter6.md` | Взаимодействие: асинхронность, голос, Computer Use, роботы | [ch06](chapters/ch06-interaction.md) |
| `chapter7.md` | Оценка AI-агента | [ch07](chapters/ch07-evaluation.md) |
| `chapter8.md` | Постобучение модели | [ch08](chapters/ch08-post-training.md) |
| `chapter9.md` | Непрерывная эволюция AI-агента | [ch09](chapters/ch09-continual-evolution.md) |
| `chapter10.md` | Совместная работа нескольких AI-агентов | [ch10](chapters/ch10-multi-agent.md) |
| `afterword.md` | Послесловие | [ch11](chapters/ch11-afterword.md) |
| `reference-answers.md` | Справочные ответы на вопросы для размышления | [ch12](chapters/ch12-reference-answers.md) |

## Как читать ссылки

- `references/source-book/<file>.md:N` — строка N (с единицы) файла вложенной копии; путь — от каталога скилла.
- Якорь указывает на заголовок раздела (`#`–`####`) или на строку пометки «Уточнение русского издания». Строки `#` внутри блоков кода заголовками не считаются.
- Раздел — текст от заголовка до ближайшего следующего заголовка любого уровня. Ссылка на `##` не покрывает вложенные `###`: утверждение из подраздела ссылается на подраздел.
- Цитата в кавычках-ёлочках в конспекте — дословный текст из раздела по ссылке, до 200 символов; валидатор ищет её в этом разделе, сводя к одному виду кавычки, тире и пробелы.
- Строка "Раздел:" в записи конспекта связывает запись с разделом книги: заголовок записи совпадает с заголовком книги на этой строке; запись "Вступление главы" ссылается на заголовок главы.
- Каждый якорь зафиксирован в `references/source-map.lock.json`: sha256 строки, её начало и вид (`heading` или `note`). Сдвиг или правка строки в книге без пересборки lock — ошибка валидатора.

## Карта по темам

### Основы и проектирование агента

| Тема | Раздел книги | Конспект |
|---|---|---|
| Выполнение подтверждает след во внешнем мире | `references/source-book/introduction.md:3` | [ch00](chapters/ch00-preface.md) |
| Три вопроса каждого шага; агент = LLM + контекст + инструменты | `references/source-book/introduction.md:31`, `references/source-book/chapter1.md:9` | [ch00](chapters/ch00-preface.md), [ch01](chapters/ch01-agent-foundations.md) |
| Пространство наблюдений и пространство действий | `references/source-book/chapter1.md:41` | [ch01](chapters/ch01-agent-foundations.md) |
| Пять типов контекста, абляция | `references/source-book/chapter1.md:170` | [ch01](chapters/ch01-agent-foundations.md) |
| Цикл ReAct, траектория | `references/source-book/chapter1.md:202` | [ch01](chapters/ch01-agent-foundations.md) |
| Agent = Model + Harness, пять функций, граница со средой, `verify_completion` | `references/source-book/chapter1.md:324` | [ch01](chapters/ch01-agent-foundations.md) |
| Этап сбоя до правки промпта; от промпт-инжиниринга к графовому | `references/source-book/chapter1.md:399` | [ch01](chapters/ch01-agent-foundations.md) |
| Какой этап делегирует пользователь; простота, прозрачность, ACI | `references/source-book/chapter1.md:421` | [ch01](chapters/ch01-agent-foundations.md) |
| Выбор модели | `references/source-book/chapter1.md:441` | [ch01](chapters/ch01-agent-foundations.md) |
| Однократный вызов, рабочий процесс, автономный агент | `references/source-book/chapter1.md:459`, `references/source-book/chapter1.md:467`, `references/source-book/chapter1.md:505`, `references/source-book/chapter1.md:517` | [ch01](chapters/ch01-agent-foundations.md) |
| Защитные барьеры трёх уровней, участие человека | `references/source-book/chapter1.md:557`, `references/source-book/chapter1.md:580` | [ch01](chapters/ch01-agent-foundations.md) |
| Пять сквозных паттернов | `references/source-book/chapter1.md:610` | [ch01](chapters/ch01-agent-foundations.md) |
| Harness в Coding-агенте; ясность цели × проверяемость | `references/source-book/chapter5.md:117` | [ch05](chapters/ch05-coding-agents.md) |
| Файлы проектных инструкций (`CLAUDE.md`, `AGENTS.md`) | `references/source-book/chapter5.md:77` | [ch05](chapters/ch05-coding-agents.md) |
| Код как метаспособность; бизнес-правила в коде | `references/source-book/chapter5.md:381`, `references/source-book/chapter5.md:430` | [ch05](chapters/ch05-coding-agents.md) |
| Что остаётся вне модели | `references/source-book/afterword.md:51` | [ch11](chapters/ch11-afterword.md) |
| Основные изменения версии 3.0: специализированные модели для суждений, разрежение наблюдений, новые примеры | `references/source-book/afterword.md:79` | [ch11](chapters/ch11-afterword.md) |

### Контекст

| Тема | Раздел книги | Конспект |
|---|---|---|
| Роли сообщений и состав контекста API | `references/source-book/chapter2.md:43`, `references/source-book/chapter2.md:407` | [ch02](chapters/ch02-context-engineering.md) |
| KV-кэш, стабильный префикс, три правила | `references/source-book/chapter2.md:454` | [ch02](chapters/ch02-context-engineering.md) |
| Chat Template, протокол рассуждений | `references/source-book/chapter2.md:509` | [ch02](chapters/ch02-context-engineering.md) |
| Что ломает кэш (эксперимент 2-3) | `references/source-book/chapter2.md:548` | [ch02](chapters/ch02-context-engineering.md) |
| Prompt Cache и условия кэширования в API | `references/source-book/chapter2.md:584` | [ch02](chapters/ch02-context-engineering.md) |
| Кэш как архитектурное ограничение, preserved thinking | `references/source-book/chapter2.md:594` | [ch02](chapters/ch02-context-engineering.md) |
| Панель состояния: состав, место, способ обновления | `references/source-book/chapter2.md:876`, `references/source-book/chapter2.md:884`, `references/source-book/chapter2.md:963` | [ch02](chapters/ch02-context-engineering.md) |
| Цели сжатия, контекстная тревожность | `references/source-book/chapter2.md:1001` | [ch02](chapters/ch02-context-engineering.md) |
| Деградация контекста | `references/source-book/chapter2.md:1011` | [ch02](chapters/ch02-context-engineering.md) |
| Сжатие и KV-кэш | `references/source-book/chapter2.md:1032` | [ch02](chapters/ch02-context-engineering.md) |
| Многоуровневое сжатие | `references/source-book/chapter2.md:1072` | [ch02](chapters/ch02-context-engineering.md) |
| Принципы сжатия, документ о прогрессе | `references/source-book/chapter2.md:1086` | [ch02](chapters/ch02-context-engineering.md) |
| Изоляция контекста субагента | `references/source-book/chapter2.md:1097` | [ch02](chapters/ch02-context-engineering.md) |
| Строка состояния и точное управление контекстом в Coding-агенте | `references/source-book/chapter5.md:232` | [ch05](chapters/ch05-coding-agents.md) |

### Skills и промпты

| Тема | Раздел книги | Конспект |
|---|---|---|
| Системный промпт: тон, структура | `references/source-book/chapter2.md:638` | [ch02](chapters/ch02-context-engineering.md) |
| Правила в виде процесса | `references/source-book/chapter2.md:673` | [ch02](chapters/ch02-context-engineering.md) |
| Однозначные бизнес-правила | `references/source-book/chapter2.md:702` | [ch02](chapters/ch02-context-engineering.md) |
| Few-shot-примеры | `references/source-book/chapter2.md:722` | [ch02](chapters/ch02-context-engineering.md) |
| Определения инструментов в промпте | `references/source-book/chapter2.md:730` | [ch02](chapters/ch02-context-engineering.md) |
| Инъекция в промпт | `references/source-book/chapter2.md:762` | [ch02](chapters/ch02-context-engineering.md) |
| Skills: уровни раскрытия, описание как условие маршрутизации | `references/source-book/chapter2.md:798` | [ch02](chapters/ch02-context-engineering.md) |
| Как написать Skill | `references/source-book/chapter2.md:819` | [ch02](chapters/ch02-context-engineering.md) |
| Место Skills в контексте | `references/source-book/chapter2.md:840` | [ch02](chapters/ch02-context-engineering.md) |
| Skill не сработал или пропустил шаг (вопросы 7–8 главы 2) | `references/source-book/reference-answers.md:61` | [ch12](chapters/ch12-reference-answers.md) |
| Skills как обнаружение по мере необходимости | `references/source-book/chapter4.md:237` | [ch04](chapters/ch04-tools.md) |
| Опыт → инструкции; Skill уточнения требований | `references/source-book/chapter9.md:122`, `references/source-book/chapter9.md:162` | [ch09](chapters/ch09-continual-evolution.md) |
| Версионирование и рендеринг системного промпта | `references/source-book/chapter7.md:803` | [ch07](chapters/ch07-evaluation.md) |

### Инструменты

| Тема | Раздел книги | Конспект |
|---|---|---|
| Пять типов инструментов | `references/source-book/chapter1.md:87`, `references/source-book/chapter4.md:9` | [ch01](chapters/ch01-agent-foundations.md), [ch04](chapters/ch04-tools.md) |
| ACI: инструменты вокруг задач | `references/source-book/chapter4.md:35` | [ch04](chapters/ch04-tools.md) |
| Форма возможности: специализированный инструмент, универсальный исполнитель, Skill, Code Mode | `references/source-book/chapter4.md:43` | [ch04](chapters/ch04-tools.md) |
| Описание инструмента | `references/source-book/chapter4.md:86` | [ch04](chapters/ch04-tools.md) |
| Точность передачи параметров | `references/source-book/chapter4.md:108` | [ch04](chapters/ch04-tools.md) |
| MCP и Skill Hub | `references/source-book/chapter4.md:120` | [ch04](chapters/ch04-tools.md) |
| Много инструментов: индекс, загрузка по запросу, активное обнаружение | `references/source-book/chapter4.md:165`, `references/source-book/chapter4.md:171`, `references/source-book/chapter4.md:192` | [ch04](chapters/ch04-tools.md) |
| Инструменты восприятия: усечение, продолжение чтения, кэш | `references/source-book/chapter4.md:255` | [ch04](chapters/ch04-tools.md) |
| Инструменты выполнения: проверка, Sidecar, программа одобрения Sentinel, песочница, идемпотентность, отмена | `references/source-book/chapter4.md:331` | [ch04](chapters/ch04-tools.md) |
| Инструменты совместной работы | `references/source-book/chapter4.md:465` | [ch04](chapters/ch04-tools.md) |
| Поиск и редактирование файлов в Coding-агенте | `references/source-book/chapter5.md:279`, `references/source-book/chapter5.md:307` | [ch05](chapters/ch05-coding-agents.md) |
| Код как системный адаптер | `references/source-book/chapter5.md:619` | [ch05](chapters/ch05-coding-agents.md) |

### Надёжность и безопасность

| Тема | Раздел книги | Конспект |
|---|---|---|
| Восстановление после сбоев: уровни, отпечаток вызова, тайм-ауты, нейтральная траектория, обрыв вывода | `references/source-book/chapter5.md:167` | [ch05](chapters/ch05-coding-agents.md) |
| Смертельная триада, постоянная память, лояльность принципалу | `references/source-book/chapter5.md:341` | [ch05](chapters/ch05-coding-agents.md) |
| Самозагрузка агента, детерминированные проверки среды | `references/source-book/chapter5.md:790` | [ch05](chapters/ch05-coding-agents.md) |
| Сгенерированный код на компьютере пользователя: копии выбранных файлов, Bubblewrap и Landlock, проверка перед сохранением; эксперимент 5-17 | `references/source-book/chapter5.md:832` | [ch05](chapters/ch05-coding-agents.md) |

### Память и знания

| Тема | Раздел книги | Конспект |
|---|---|---|
| Память пользователя и база знаний: чем различаются | `references/source-book/chapter3.md:3` | [ch03](chapters/ch03-memory-and-knowledge.md) |
| Что сказал пользователь, при каких условиях, что вывела модель | `references/source-book/chapter3.md:13` | [ch03](chapters/ch03-memory-and-knowledge.md) |
| Оценка памяти: три уровня | `references/source-book/chapter3.md:50` | [ch03](chapters/ch03-memory-and-knowledge.md) |
| Иерархия и форматы памяти, память как код | `references/source-book/chapter3.md:85`, `references/source-book/chapter3.md:97`, `references/source-book/chapter3.md:123` | [ch03](chapters/ch03-memory-and-knowledge.md) |
| Эпизодическая, семантическая, процедурная память | `references/source-book/chapter3.md:206` | [ch03](chapters/ch03-memory-and-knowledge.md) |
| Фреймворки памяти; применимость воспоминания | `references/source-book/chapter3.md:228` | [ch03](chapters/ch03-memory-and-knowledge.md) |
| Сжатие памяти, обезличивание журналов | `references/source-book/chapter3.md:264`, `references/source-book/chapter3.md:272` | [ch03](chapters/ch03-memory-and-knowledge.md) |
| RAG: фрагменты, эмбеддинги, BM25, гибридный поиск | `references/source-book/chapter3.md:288`, `references/source-book/chapter3.md:309`, `references/source-book/chapter3.md:325`, `references/source-book/chapter3.md:396`, `references/source-book/chapter3.md:440` | [ch03](chapters/ch03-memory-and-knowledge.md) |
| Структурированный индекс | `references/source-book/chapter3.md:508` | [ch03](chapters/ch03-memory-and-knowledge.md) |
| Файловая парадигма; совместимые и взаимоисключающие записи | `references/source-book/chapter3.md:547` | [ch03](chapters/ch03-memory-and-knowledge.md) |
| Обновление знаний: изменение как PR, периодическая реорганизация | `references/source-book/chapter3.md:579`, `references/source-book/chapter3.md:598` | [ch03](chapters/ch03-memory-and-knowledge.md) |
| Агентный RAG, граница доверия к найденному | `references/source-book/chapter3.md:614` | [ch03](chapters/ch03-memory-and-knowledge.md) |
| Контекстно-зависимый поиск | `references/source-book/chapter3.md:652` | [ch03](chapters/ch03-memory-and-knowledge.md) |
| Разбор ошибки RAG по цепочке | `references/source-book/chapter3.md:742` | [ch03](chapters/ch03-memory-and-knowledge.md) |

### Оценка

| Тема | Раздел книги | Конспект |
|---|---|---|
| Объект оценки — модель вместе с Harness; замена модели | `references/source-book/chapter7.md:3` | [ch07](chapters/ch07-evaluation.md) |
| Задача τ²-bench: четыре части, проверка по траектории | `references/source-book/chapter7.md:29`, `references/source-book/chapter7.md:50` | [ch07](chapters/ch07-evaluation.md) |
| Метрики: Pass@k, Best@k, Pass^k | `references/source-book/chapter7.md:80`, `references/source-book/chapter7.md:84`, `references/source-book/chapter7.md:94` | [ch07](chapters/ch07-evaluation.md) |
| Среда оценки: пять компонентов | `references/source-book/chapter7.md:133` | [ch07](chapters/ch07-evaluation.md) |
| Оценочный набор: валидаторы, утечки, сопровождение, источники | `references/source-book/chapter7.md:189`, `references/source-book/chapter7.md:225`, `references/source-book/chapter7.md:233`, `references/source-book/chapter7.md:257` | [ch07](chapters/ch07-evaluation.md) |
| Программные проверки и LLM-as-a-Judge | `references/source-book/chapter7.md:275`, `references/source-book/chapter7.md:287` | [ch07](chapters/ch07-evaluation.md) |
| Атрибуция сбоев; конечное состояние и итоговый ответ | `references/source-book/chapter7.md:382`, `references/source-book/chapter7.md:406` | [ch07](chapters/ch07-evaluation.md) |
| Регрессионные задачи: сквозные и по префиксу | `references/source-book/chapter7.md:463` | [ch07](chapters/ch07-evaluation.md) |
| Парные сравнения и рейтинг | `references/source-book/chapter7.md:497` | [ch07](chapters/ch07-evaluation.md) |
| Выбор модели: задержка, затраты | `references/source-book/chapter7.md:538`, `references/source-book/chapter7.md:581` | [ch07](chapters/ch07-evaluation.md) |
| Статистическая значимость | `references/source-book/chapter7.md:649` | [ch07](chapters/ch07-evaluation.md) |
| Наблюдаемость: трасса и span | `references/source-book/chapter7.md:689` | [ch07](chapters/ch07-evaluation.md) |
| От отчёта бенчмарка к улучшению | `references/source-book/chapter7.md:707`, `references/source-book/chapter7.md:715`, `references/source-book/chapter7.md:721`, `references/source-book/chapter7.md:729`, `references/source-book/chapter7.md:743` | [ch07](chapters/ch07-evaluation.md) |
| Абляция, A/B-тесты, флаги функций, защита данных | `references/source-book/chapter7.md:767`, `references/source-book/chapter7.md:777`, `references/source-book/chapter7.md:793`, `references/source-book/chapter7.md:811` | [ch07](chapters/ch07-evaluation.md) |
| Среды симуляции | `references/source-book/chapter7.md:819` | [ch07](chapters/ch07-evaluation.md) |
| Сравнимы ли варианты: один набор задач | `references/source-book/chapter7.md:859` | [ch07](chapters/ch07-evaluation.md) |

### Постобучение

| Тема | Раздел книги | Конспект |
|---|---|---|
| Четыре этапа: предобучение, Mid-training, SFT, RL | `references/source-book/chapter8.md:17` | [ch08](chapters/ch08-post-training.md) |
| Протокол вывода, Pass@1 и Pass@k до обучения | `references/source-book/chapter8.md:66` | [ch08](chapters/ch08-post-training.md) |
| SFT и RL: как сигналы влияют на поведение | `references/source-book/chapter8.md:84` | [ch08](chapters/ch08-post-training.md) |
| Mid-training, SFT, синтез данных | `references/source-book/chapter8.md:274`, `references/source-book/chapter8.md:318`, `references/source-book/chapter8.md:374` | [ch08](chapters/ch08-post-training.md) |
| Когда выбирать Mid-training, SFT и RL | `references/source-book/chapter8.md:396` | [ch08](chapters/ch08-post-training.md) |
| Алгоритм RL, среда RL | `references/source-book/chapter8.md:507`, `references/source-book/chapter8.md:573` | [ch08](chapters/ch08-post-training.md) |
| Многоэтапные задачи и обучение вызовам инструментов | `references/source-book/chapter8.md:611`, `references/source-book/chapter8.md:635` | [ch08](chapters/ch08-post-training.md) |
| Вознаграждение: источники, момент, ограничения пути (RLVP) | `references/source-book/chapter8.md:673`, `references/source-book/chapter8.md:685`, `references/source-book/chapter8.md:705` | [ch08](chapters/ch08-post-training.md) |
| Дистилляция | `references/source-book/chapter8.md:734` | [ch08](chapters/ch08-post-training.md) |
| От проблемных случаев к обучению: преждевременное завершение, сбои редактирования | `references/source-book/chapter8.md:811`, `references/source-book/chapter8.md:828`, `references/source-book/chapter8.md:866` | [ch08](chapters/ch08-post-training.md) |
| Одиннадцать практических проверок | `references/source-book/chapter8.md:884` | [ch08](chapters/ch08-post-training.md) |

### Непрерывная эволюция

| Тема | Раздел книги | Конспект |
|---|---|---|
| Маршрут сопровождения запущенного агента | `references/source-book/introduction.md:64` | [ch00](chapters/ch00-preface.md) |
| Сигналы из траекторий: результат, процесс, качество | `references/source-book/chapter9.md:21` | [ch09](chapters/ch09-continual-evolution.md) |
| Четыре носителя: знания, инструкции, программа, параметры | `references/source-book/chapter9.md:65`, `references/source-book/chapter9.md:84`, `references/source-book/chapter9.md:122`, `references/source-book/chapter9.md:188`, `references/source-book/chapter9.md:263` | [ch09](chapters/ch09-continual-evolution.md) |
| Когда чинить метод обновления, а не запись | `references/source-book/chapter9.md:273` | [ch09](chapters/ch09-continual-evolution.md) |
| Онлайн- и офлайн-циклы, метрики таблицы 9-3 | `references/source-book/chapter9.md:311` | [ch09](chapters/ch09-continual-evolution.md) |
| Открытые задачи; границы безопасности эволюции | `references/source-book/chapter9.md:358`, `references/source-book/chapter9.md:377` | [ch09](chapters/ch09-continual-evolution.md) |
| Обучение во сне | `references/source-book/chapter9.md:387` | [ch09](chapters/ch09-continual-evolution.md) |
| Где чинить: знания, промпт или Skill, программа, параметры | `references/source-book/chapter9.md:440` | [ch09](chapters/ch09-continual-evolution.md) |

### Асинхронность, голос и Computer Use

| Тема | Раздел книги | Конспект |
|---|---|---|
| Модальности и моменты срабатывания | `references/source-book/chapter6.md:9` | [ch06](chapters/ch06-interaction.md) |
| Зачем асинхронность; инструменты событий и общения | `references/source-book/chapter6.md:38`, `references/source-book/chapter6.md:77`, `references/source-book/chapter6.md:93` | [ch06](chapters/ch06-interaction.md) |
| Виртуальная идентичность и изолированная среда | `references/source-book/chapter6.md:111` | [ch06](chapters/ch06-interaction.md) |
| Уровень приёма: конверт, потоки, дедупликация, подтверждение | `references/source-book/chapter6.md:135` | [ch06](chapters/ch06-interaction.md) |
| Обработка событий: безопасная точка, основная сессия и сессии выполнения | `references/source-book/chapter6.md:221` | [ch06](chapters/ch06-interaction.md) |
| Почтовый цикл; совместимость без нативной асинхронности; нативная асинхронность | `references/source-book/chapter6.md:259`, `references/source-book/chapter6.md:288`, `references/source-book/chapter6.md:339` | [ch06](chapters/ch06-interaction.md) |
| Надёжная обработка асинхронных задач | `references/source-book/chapter6.md:353` | [ch06](chapters/ch06-interaction.md) |
| Голос: три парадигмы, каскад, потоковое восприятие, полный дуплекс | `references/source-book/chapter6.md:389`, `references/source-book/chapter6.md:403`, `references/source-book/chapter6.md:434`, `references/source-book/chapter6.md:473` | [ch06](chapters/ch06-interaction.md) |
| Кто вызывает инструменты голосового агента | `references/source-book/chapter6.md:488` | [ch06](chapters/ch06-interaction.md) |
| Быстрое и медленное мышление, заменяемость фоновой модели | `references/source-book/chapter6.md:519`, `references/source-book/chapter6.md:525`, `references/source-book/chapter6.md:557` | [ch06](chapters/ch06-interaction.md) |
| Синтез речи | `references/source-book/chapter6.md:569` | [ch06](chapters/ch06-interaction.md) |
| Computer Use: действия, локализация, анимация, модель мира, мобильные | `references/source-book/chapter6.md:585`, `references/source-book/chapter6.md:615`, `references/source-book/chapter6.md:672`, `references/source-book/chapter6.md:688`, `references/source-book/chapter6.md:710` | [ch06](chapters/ch06-interaction.md) |
| Управление роботами | `references/source-book/chapter6.md:722` | [ch06](chapters/ch06-interaction.md) |
| Перебивание и момент выполнения | `references/source-book/chapter6.md:860` | [ch06](chapters/ch06-interaction.md) |
| Две тучи: поспевать за средой, накапливать опыт | `references/source-book/afterword.md:17` | [ch11](chapters/ch11-afterword.md) |

### Несколько агентов

| Тема | Раздел книги | Конспект |
|---|---|---|
| Экономика контекста; два решения: общий ли контекст, кто назначает следующий шаг | `references/source-book/chapter10.md:7` | [ch10](chapters/ch10-multi-agent.md) |
| Когда несколько агентов лучше одного: прирост информации, одиночная базовая линия | `references/source-book/chapter10.md:25` | [ch10](chapters/ch10-multi-agent.md) |
| Зависимости между задачами; роли и полномочия, одно- и многоуровневое делегирование | `references/source-book/chapter10.md:51`, `references/source-book/chapter10.md:59`, `references/source-book/chapter10.md:362` | [ch10](chapters/ch10-multi-agent.md) |
| Форма участия: разовое поручение, временный и постоянный участник | `references/source-book/chapter10.md:69` | [ch10](chapters/ch10-multi-agent.md) |
| Что передавать и какой записи доверять: адресное сообщение, рассылка, доска объявлений с версиями | `references/source-book/chapter10.md:89` | [ch10](chapters/ch10-multi-agent.md) |
| Общий контекст: смена роли или загрузка Skill | `references/source-book/chapter10.md:103` | [ch10](chapters/ch10-multi-agent.md) |
| Независимые контексты: файловая система, сообщения, состояние подзадач | `references/source-book/chapter10.md:130`, `references/source-book/chapter10.md:159`, `references/source-book/chapter10.md:190` | [ch10](chapters/ch10-multi-agent.md) |
| Модели взаимодействия; одноранговая работа, предлагающий — проверяющий, дискуссия | `references/source-book/chapter10.md:212`, `references/source-book/chapter10.md:216`, `references/source-book/chapter10.md:222`, `references/source-book/chapter10.md:261` | [ch10](chapters/ch10-multi-agent.md) |
| Модель управляющего; децентрализованный режим, пакет задачи | `references/source-book/chapter10.md:291`, `references/source-book/chapter10.md:424` | [ch10](chapters/ch10-multi-agent.md) |
| Приёмка по версии, восстановление по карточке задачи; инженерия циклов | `references/source-book/chapter10.md:462`, `references/source-book/chapter10.md:468` | [ch10](chapters/ch10-multi-agent.md) |
| Завершение параллельных ветвей, отмена по дереву подзадач | `references/source-book/chapter10.md:500` | [ch10](chapters/ch10-multi-agent.md) |
| Бюджет шагов и резерв на проверку | `references/source-book/chapter10.md:533` | [ch10](chapters/ch10-multi-agent.md) |
| Режимы отказа: аварийный и византийский | `references/source-book/chapter10.md:545` | [ch10](chapters/ch10-multi-agent.md) |
| Шесть режимов отказа | `references/source-book/chapter10.md:559`, `references/source-book/chapter10.md:571`, `references/source-book/chapter10.md:577`, `references/source-book/chapter10.md:585`, `references/source-book/chapter10.md:593`, `references/source-book/chapter10.md:605` | [ch10](chapters/ch10-multi-agent.md) |
| Бриф для субагента | `references/source-book/chapter4.md:465` | [ch04](chapters/ch04-tools.md) |
| Собственные цели участников; протокол A2A | `references/source-book/chapter10.md:613`, `references/source-book/chapter10.md:617` | [ch10](chapters/ch10-multi-agent.md) |
| Общество агентов | `references/source-book/chapter10.md:650` | [ch10](chapters/ch10-multi-agent.md) |
| Итоги: сравнение команды с одиночным агентом — по возможности на одинаковых свидетельствах, задаче и критериях приёмки | `references/source-book/chapter10.md:761` | [ch10](chapters/ch10-multi-agent.md) |

## Пометки «Уточнение русского издания»

В издании 3.1 их девять: в этих местах русское издание намеренно отступает от смысла автора, с пояснением и источником. Остальной текст переводит автора, но в переводе возможны неточности по сравнению с оригиналом; при сомнении сверяй с оригиналом по пину upstream (коммит `b8cdc9c0` выше).
В конспектах пометка оформляется двумя цитатами с подписями "У автора" и "русское издание уточняет".

| № | Пометка | Раздел | У автора | Что уточняет издание |
|---|---|---|---|---|
| 1 | `references/source-book/chapter5.md:510` | `references/source-book/chapter5.md:430` | Сервер решает об отмене билета по фактам: класс, страховка, время бронирования, статус рейса | Демонстрационный код проверяет наличие страховки, но не причину отмены; по правилам τ-bench страховка даёт право на отмену, только если покрывает её причину |
| 2 | `references/source-book/chapter6.md:511` (сноска) | `references/source-book/chapter6.md:488` | В эксперименте 6-7 вопрос о погоде ни разу не остался без ответа | По таблице 4 результатов — 39 ответов из 40, в схеме, где рейсы ищет передняя модель, — 9 из 10; результат поиска рейсов после ответа о погоде озвучен один раз |
| 3 | `references/source-book/chapter7.md:801` | `references/source-book/chapter7.md:793` | Флаг отображения прогресса: если сервис распределения по группам не отвечает, запуститься с последней локально кэшированной конфигурацией, срок которой не истёк | Срок кэша и актуальность запрета — разные вещи: если флаг управляет доступом, сохранённое разрешение может быть уже отозвано; это рекомендация издания, а не описание OpenClaw |
| 4 | `references/source-book/chapter8.md:254` | `references/source-book/chapter8.md:240` | Эксперимент 8-3 (MiniMind, QK Norm + Muon): сходимость примерно втрое быстрее | В отчёте восемь RTX 4090, около 6 ч предобучения и 8 ч SFT; порог потерь 3 достигнут за 12 шагов вместо 36 — втрое меньше шагов до порога, а не втрое меньше времени всего обучения |
| 5 | `references/source-book/chapter8.md:272` | `references/source-book/chapter8.md:240` | При ограниченном бюджете сначала сравнить алгоритмические и архитектурные улучшения, потом решать о масштабе | Преимущество перед увеличением масштаба в этом опыте не измерялось; слепая оценка — восемь сравнений: семь в пользу QK Norm с Muon, одна ничья |
| 6 | `references/source-book/chapter8.md:485` | `references/source-book/chapter8.md:423` | Эксперимент 8-11 GeneralPoints — однораундовое RL на карточной задаче | Одна задача не означает одну попытку: допускаются последовательные ответы после проверки — это важно при сравнении бюджетов вычислений |
| 7 | `references/source-book/chapter8.md:627` | `references/source-book/chapter8.md:611` | В V-IRL (эксперимент 8-12) RL превосходит SFT в обоих видах тестов вне распределения | Перенос при смене правил и при смене визуальной среды оценивается в отдельных условиях; совместная смена города, изображений и правил не разделила бы эффекты |
| 8 | `references/source-book/chapter8.md:633` | `references/source-book/chapter8.md:611` | SimpleVLA-RL (эксперимент 8-13): успех растёт с 17,3 до 91,7 %, появляется действие «толкнуть и разрезать» | Рост относится к LIBERO-Long, а поведение pushcut наблюдалось в другом наборе — RoboTwin2.0 |
| 9 | `references/source-book/chapter8.md:655` | `references/source-book/chapter8.md:635` | ReTool: точность на AIME 2024 выросла примерно с 25 до 67,0 % | Для Qwen2.5-32B-Instruct в статье три точки: 26,7 % исходная модель, 40,9 % после SFT, 67,0 % после 400 шагов RL; это не AIME 2025 |

Пометки 1–3 меняют правила для агента: право проверяют по факту, который его даёт, а не по наличию признака (1); утверждение текста сверяют с таблицей результатов (2); сохранённое разрешение не равно действующему (3).
Пометки 4–9 уточняют числа экспериментов главы 8 и важны, только если эти числа цитируются.
Пометка 2 оформлена сноской `[^…]: **Уточнение русского издания.**`; валидатор узнаёт и этот вид, поэтому на неё ссылаются так же, как на остальные пометки.
Счётчики пометок по файлам записаны в `SOURCE.json` (`editorial_corrections`).

## Как обновить скилл при новой редакции книги

Команды запускаются из корня репозитория; `<скилл>` — каталог `plugins/developing-ai-agents/skills/developing-ai-agents`, `<перевод>` — клон репозитория перевода, `<коммит>` и `<каталог>` — коммит и каталог нового издания в нём.

1. Выбрать в репозитории перевода новый `<коммит>` и `<каталог>` и узнать коммит оригинала, на котором построено издание (для 3.1 — поле `upstream` в `updates/v3.1/verification/edition.json`). Сохранить список изменённых строк книги: `git -C <перевод> diff -U0 --word-diff=plain <старый коммит> <коммит> -- '<каталог>/*.md'`, где старый коммит — `TRANSLATION_COMMIT` в `scripts/build_source_lock.py`.
2. Заменить 13 файлов `<скилл>/references/source-book/` файлами нового каталога побайтно, по одному: `git -C <перевод> show <коммит>:<каталог>/chapter1.md > <скилл>/references/source-book/chapter1.md`. Сверить sha256 каждого файла с выводом `git -C <перевод> show <коммит>:<каталог>/<файл> | sha256sum`. Если набор файлов изменился, обновить и его перечни: `REQUIRED_PATHS` в `scripts/validate.py`, `bundled_sources.files` в обоих `SOURCE.json`, таблицу файлов в начале этой карты.
3. Обновить пины: `UPSTREAM_COMMIT`, `TRANSLATION_COMMIT` и `TRANSLATION_DIRECTORY` в `scripts/build_source_lock.py`; `SOURCE.json` и `NOTICE` в корне и в `plugins/developing-ai-agents/`; короткие коммиты и каталог в `README.md`; раздел "Откуда книга" этой карты; ожидаемые значения в `tests/test_build_source_lock.py`. Путь `counted_in` из `SOURCE.json` должен существовать на новом коммите: `git -C <перевод> cat-file -e <коммит>:<путь>`. Валидатор требует, чтобы `NOTICE`, `SOURCE.json` и `README.md` называли те же коммиты и каталог, что `build_source_lock.py` (ошибка `missing attribution`). Номер издания заменить в поле `edition` обоих `SOURCE.json` и во всех местах, которые находит `grep -rnE '(издани[еяюи]|книги) 3\.1' --exclude-dir=source-book --exclude-dir=.git --exclude-dir=.tmp .`: SKILL.md, README.md, `NOTICE`, справочники, строка "Источник" 13 конспектов `<скилл>/references/chapters/` и фикстуры `tests/fixtures/minimal-skill/references/chapters/ch07-evaluation.md`. Версию оригинала (например, post-v3.1) и пути каталога издания ищет `grep -rn 'v3\.1' --exclude-dir=source-book --exclude-dir=.git --exclude-dir=.tmp .`: `NOTICE`, `original_work.version` обоих `SOURCE.json`, README, начало этой карты, комментарий в `scripts/build_source_lock.py`.
4. До пересборки lock запустить `python3 scripts/validate.py`. Ошибки `anchor drift` перечисляют якоря, чья строка в книге изменилась или сдвинулась, — это список мест для пересмотра.
5. Для каждого такого якоря найти раздел в новой редакции и исправить номер строки во всех файлах скилла: SKILL.md, конспекты, плейбуки, шаблоны, справочники, а также фикстура `tests/fixtures/minimal-skill/references/chapters/ch07-evaluation.md`. Если раздел изменился по смыслу, пересмотреть само утверждение, а не только номер.
6. Пересобрать lock: `python3 scripts/build_source_lock.py`. Diff файла `<скилл>/references/source-map.lock.json` показывает каждый якорь, чья строка изменилась; его смотрят на ревью.
7. Снова запустить `python3 scripts/validate.py`. Что он ловит после пересборки:
   - `anchor is not a heading` — якорь указывает не на заголовок и не на строку пометки;
   - `quote not found in anchor section` — цитаты конспекта больше нет дословно в разделе по ссылке;
   - `section title mismatch` — заголовок записи конспекта не совпадает с заголовком книги на строке "Раздел";
   - `source anchor out of range` — номер строки за концом файла;
   - `anchor kind mismatch`, `anchor missing from lock` — lock не пересобран после правки ссылок.

   Цитату, которой больше нет, заменить новым текстом того же раздела — в конспекте и в копии ch07 фикстуры.
8. Пересмотреть смысл по списку из шага 1. Валидатор видит только якоря (заголовки и строки пометок) и строки-цитаты конспектов; правку внутри раздела, на которую опирается пересказ, и цитаты в кавычках-ёлочках вне строк-цитат он не проверяет. Для каждой изменённой строки найти её раздел (ближайший заголовок выше) и все места скилла, которые ссылаются на этот раздел или пересказывают строку: конспекты, SKILL.md, плейбуки, шаблоны, справочники. Тезис, "Границы", шаги и гейты не должны быть сильнее или слабее нового текста: "рекомендует" и "предпочитает", "следует" и "можно", "только если" и "если" — разные утверждения. Если перевод сменил термин, сменить его во всём скилле и в glossary; то же слово в другом значении, которое книга сохранила, не трогать.
9. Сверить пометки: `grep -n 'Уточнение русского издания' <скилл>/references/source-book/*.md`; обновить таблицу пометок в этом файле, счётчики `editorial_corrections` в обоих `SOURCE.json` и записи "русское издание уточняет" в конспектах.
10. Прогнать `python3 -m unittest discover -s tests`, `claude plugin validate . --strict` и `claude plugin validate plugins/developing-ai-agents --strict`.
