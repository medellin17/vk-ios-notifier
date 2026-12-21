# vk-ios-notifier — правила для агентов

## Стек
- Язык: Python 3.10+ — `requirements.txt`
- Веб-режим (`src/`): Playwright (Google Chrome `--headless=new` + `playwright-stealth`), Requests (HTTP API сервиса Bark).
- Web LongPoll (`longpoll_client/`): aiohttp, ~20 МБ RAM без постоянного браузера.
- Mobile LongPoll (`mobile_longpoll_client/`): только стандартная библиотека Python, токен официального приложения VK; развёрнут на vps2 отдельным сервисом `mobile-vk-notifier`.

## Команды
- Установка зависимостей: `pip install -r requirements.txt && playwright install chromium`
- Запуск тестов (E2E и интеграционные): `pytest`; офлайн-юниты мобильного клиента: `pytest tests/test_mobile_longpoll.py`
- Первичная авторизация (QR, веб-режим): `python3 src/qr_auth.py`
- Ручной запуск мониторинга (Playwright): `python3 src/web_notifier.py`
- Ручной запуск мониторинга (LongPoll ~20 МБ): `python3 -m longpoll_client.notifier_daemon`
- Мобильный демон: `python3 -m mobile_longpoll_client.notifier_daemon` (флаги: `--check` — проверка токена/кредов без значения, `--once` — одна a_check-итерация)
- Управление systemd: `systemctl status|restart|stop|start vk-notifier` (веб) / `mobile-vk-notifier` (мобильный)
- Просмотр логов сервиса: `journalctl -u <имя-сервиса> -f`

## Структура
- `src/` — веб-режим: `stealth_browser.py` — единый модуль антидетекта (спуфинг Windows 10, WebGL NVIDIA, таймзоны Europe/Moscow, поддержка `VK_PROXY`), `web_notifier.py` — основной сервис мониторинга диалогов VK Web (MutationObserver, детект истечения сессии, пуши в Bark), `qr_auth.py` — CLI генерации QR и сохранения сессии в `session.json`, `human_activity.py`, `inspect_chat.py`.
- `longpoll_client/` — альтернативный легковесный модуль Web LongPoll (aiohttp ~20 МБ RAM без постоянного браузера).
- `mobile_longpoll_client/` — демон на токене официального приложения VK (stdlib-only): `messages.getDiff` → `a_check` v21, fallback `getLongPollServer`/v2; боевой на vps2.
- `tests/` — E2E и интеграционные тесты (прокси, гео-чекер IP, Bark шлюз, живая сессия Playwright, дедупликация кэша, day-break, расписание сна, мобильный longpoll).
- `vk-notifier.service.example`, `mobile-vk-notifier.service.example` — шаблоны unit-файлов systemd.
- `.env.example` — шаблон конфигурации окружения: `BARK_KEY`, `VK_PROXY`, ночной сон/day-break, ротация сессии, токен мобильного клиента (`VK_APP_TOKEN`, `VK_EXCHANGE_TOKEN`, `VK_CLIENT_SECRET`, `VK_CLIENT_ID`, `VK_ACCOUNT_JSON`), устройство (`VK_DEVICE_ID`, `VK_LANG`, `VK_USER_AGENT`, `VK_CLIENT_AGENT`, `VK_EXTERNAL_DEVICE_ID`), `VK_SKIP_MUTED`.

## Правила и ограничения проекта
- Запрещено удалять из `.gitignore` или коммитить `session.json`, `seen_cache.json`, `.env`, `*.png`.
- Любой запуск Chromium (`qr_auth.py`, `web_notifier.py`) обязан использовать `create_stealth_browser_and_context` из `src/stealth_browser.py` для сохранения единого фингерпринта.
- Не переводить ядро проекта на библиотеку `vk_api`: сторонние токены VK блокируются сервером (`Flood Control: code 9`). Подробнее: [SYSTEM_INVARIANTS.md](SYSTEM_INVARIANTS.md).
- Все изменения в логике парсинга сообщений должны сохранять фильтрацию таймштампов, эмодзи и кулдаун статуса «печатает».
- Три режима сосуществуют изолированно (инвариант 9): `src/` — стабильный эталон; два лёгких клиента не подменяют ядро без явного решения; одновременный запуск без явного решения даёт дубли пушей и двойную нагрузку на сессию.

## Документация проекта: см. [INDEX.md](INDEX.md)