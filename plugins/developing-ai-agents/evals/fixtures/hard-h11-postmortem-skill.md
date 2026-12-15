---
name: postmortem-writer
description: Use when the user asks to write, draft or finish a postmortem (incident review, RCA document) for a resolved production incident; builds the timeline from alerts and chat, separates root cause from triggers, lists action items with owners. Not for live incident coordination or status-page updates.
---

# Постмортем инцидента

1. Найди инцидент в трекере по номеру INC-…: время начала и окончания, затронутые сервисы, severity.
2. Собери таймлайн из алертов (`alerts.search`) и канала инцидента; каждое событие — время UTC, источник, что произошло.
3. Раздели: триггер (что запустило), первопричина (почему это стало возможным), факторы, усилившие ущерб.
4. Оцени влияние: длительность, доля затронутых запросов, деньги, клиенты — только по метрикам и логам, без оценок «на глаз».
5. Action items: для каждого — владелец, срок, как проверить выполнение. Не больше 7.
6. Сохрани черновик в `docs/incidents/INC-….md` по шаблону `templates/postmortem.md` и пришли ссылку.
7. Перед отправкой проверь: у каждого пункта таймлайна есть источник, у каждого action item — владелец.
