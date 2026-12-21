# VK to iOS Push Notifier 📲

[![Python](https://img.shields.io/badge/Python-3.10+-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![Playwright](https://img.shields.io/badge/Playwright-Headless_Chromium-2EAD33?logo=playwright&logoColor=white)](https://playwright.dev/)
[![iOS Bark](https://img.shields.io/badge/Push-iOS_Bark_(APNs)-000000?logo=apple&logoColor=white)](https://github.com/Finb/Bark)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

Сервис доставки Push-уведомлений о личных сообщениях и беседах ВКонтакте на iPhone через Apple Push Notification service ([Bark](https://github.com/Finb/Bark)). В проекте три независимых режима сбора событий — от тяжёлого браузерного до лёгкого клиентского без браузера; все шлют пуши в один и тот же Bark.

| Режим | Каталог | Источник событий | Зависимости в рантайме | Статус |
|---|---|---|---|---|
| Веб (основной) | `src/` | Веб-версия `vk.ru/im` в headless Chromium (Playwright) | Playwright + Chromium | Стабильный эталон |
| Web LongPoll | `longpoll_client/` | Веб-токен (app_id 6287487), `a_check` v3 | aiohttp | Альтернативный лёгкий модуль |
| Mobile LongPoll | `mobile_longpoll_client/` | Токен официального приложения VK, `messages.getDiff` + `a_check` v21 (fallback v2) | только стандартная библиотека Python | Прототип, развёрнут на vps2 отдельным сервисом |

> **Одновременный запуск нескольких режимов без осознанного решения не рекомендуется:** они шлют пуши об одних и тех же событиях (дубли) и одновременно нагружают сессию аккаунта. Статусы и правила сосуществования — в `SYSTEM_INVARIANTS.md` (п. 9).

---

## 💡 Зачем этот проект?

Официальные и сторонние пути к личным сообщениям через VK API для этого сценария ненадёжны — по наблюдениям проекта:

- сторонние токены приложений (Kate Mobile, VFeed и др.) упираются в `Flood Control (code: 9)`;
- токены VK Admin привязаны к IP и короткоживущи (`code: 1130`);
- веб-сессия в браузере при круглосуточном удержании без активности со временем замораживается антифродом VK Protect.

Поэтому проект обходит публичный API-bots сценарий тремя способами: полноценный браузерный клиент (`src/`), лёгкий веб-longpoll на сессионном токене (`longpoll_client/`) и мобильный longpoll на токене официального приложения (`mobile_longpoll_client/`). Подробнее о причинах и инвариантах — в `SYSTEM_INVARIANTS.md`.

---

## ⚡️ Возможности

Общие для режимов (реализация различается, правила фильтрации, дедупликации и подавления правок опечаток сохранены):

- 💬 **Мгновенные уведомления о ЛС и беседах** — имя собеседника / название чата и превью сообщения.
- ✍️ **Статус «печатает...»** — отдельный пуш с кулдауном 3 минуты на диалог (в веб-longpoll по умолчанию выключен, см. его README).
- 🧹 **Дедупликация (`seen_cache*.json`)** — повторные пуши при перезапуске подавляются по паре `(msg_id, snippet)`, быстрые правки опечаток (<25 с, сходство ≥80%) пуш не вызывают.
- 🚫 **Игнорирование исходящих** — собственные отправленные сообщения уведомлений не порождают.
- 🔔 **Bark-пуши с приоритетом `timeSensitive`** — доставка через APNs даже при заблокированном экране iOS.

Веб-режим (`src/`) дополнительно:

- ⚡️ **Нативное отслеживание DOM (`MutationObserver`)** с опросом каждые 600 мс и страховочным опросом раз в 2 с, асинхронная отправка пушей через `ThreadPoolExecutor` и keep-alive сессия к Bark.
- 🛡 **Stealth-режим браузера** — десктопный фингерпринт Windows 10 x64/Win32, спуфинг WebGL (ANGLE/NVIDIA), таймзона `Europe/Moscow`, скрытие серверного рендерера.
- 🌐 **Прокси (`VK_PROXY`)** — маршрутизация через российские IPv4/резидентские прокси; на резидентном прокси наблюдалась непрерывная работа сессии 106+ часов (подробности и оговорки — инварианты 12–13).
- 🌙 **Ночной сон и дневной перерыв** — Chromium полностью закрывается ночью (по умолчанию 02:00–07:30 MSK) и на 15 минут в окне 17:00–19:00 MSK, чтобы не накапливать признаки круглосуточной сессии.
- 🔄 **Мягкая ротация сессии** — перезапуск браузерного инстанса по таймеру `SESSION_MAX_LIFETIME_SEC` (по умолчанию 8 часов) с паузами 15–45 с.
- 🖼 **Эмодзи и вложения** — парсинг `alt`-тегов эмодзи, стикеров, фото, голосовых и других вложений в превью.
- ⏱ **Фильтрация времени** — относительные плашки (`только что`, `· 2м`) отсекаются как ложные триггеры.
- 🚨 **Сторож сессии** — пуш в Bark при заморозке аккаунта или сбросе авторизации (редирект `/?u=2`).

---

## 🏗 Архитектура

```mermaid
flowchart LR
    VKWeb["VK Web (vk.ru/im)"] <-->|"Headless Chromium (Playwright)"| WebDaemon["src/web_notifier"]
    VKApi["VK API / LongPoll (api.vk.ru)"] <-->|"aiohttp, веб-токен"| LpDaemon["longpoll_client"]
    VKApi2["VK API: messages.getDiff / a_check v21"] <-->|"токен приложения, stdlib"| MobDaemon["mobile_longpoll_client"]
    WebDaemon --> BarkAPI
    LpDaemon --> BarkAPI
    MobDaemon --> BarkAPI["Bark Server (api.day.app)"]
    BarkAPI -->|"Apple APNs"| iPhone["iPhone (iOS Bark Push)"]
```

---

## 📋 Системные требования

- **ОС:** Linux (Ubuntu 20.04+, Debian 11+), macOS или любая машина с Python и (для веб-режима) Chromium.
- **Python:** 3.10 или новее. Мобильный режим работает на чистом stdlib и проверен на Python 3.10 (Ubuntu 22.04).
- **iPhone:** iOS с установленным бесплатным приложением [Bark](https://apps.apple.com/app/id1403753865) из App Store.
- **Сервер:** для веб-режима — машина с поддержкой headless Chromium и (при необходимости) российские корневые сертификаты для доменов VK; для мобильных режимов браузер не нужен.

---

## 🚀 Быстрый старт — веб-режим (`src/`)

### 1. Клонирование и установка зависимостей

```bash
git clone https://github.com/medellin17/vk-ios-notifier.git
cd vk-ios-notifier

# Рекомендуется виртуальное окружение
python3 -m venv .venv && source .venv/bin/activate

pip install -r requirements.txt
playwright install chromium
# Системные библиотеки Chromium (нужен sudo):
sudo playwright install-deps chromium
```

> **Примечание по сертификатам (для российских серверов):** убедитесь, что установлены `ca-certificates`; при необходимости добавьте сертификаты Russian Trusted Root CA.

### 2. Настройка Bark на iPhone

1. Установите приложение **Bark** из App Store и разрешите уведомления.
2. Скопируйте персональный ключ устройства: откройте Bark — на главном экране в примерах URL вида `https://api.day.app/<ключ>/…` сегмент после домена и есть ключ. Не путайте с Device Token в настройках — это другая строка.
3. Создайте конфигурацию:

   ```bash
   cp .env.example .env
   nano .env
   ```

4. Впишите ключ и опционально прокси:

   ```env
   BARK_KEY=ваш_bark_key
   # VK_PROXY=http://username:password@ip:port
   ```

   Ключ можно сбросить на странице списка серверов в приложении Bark (например, при утечке); после сброса впишите новое значение во все `.env`, откуда шлются пуши.

### 3. Авторизация по QR-коду

```bash
python3 src/qr_auth.py
```

1. Скрипт запустит браузер и сохранит QR-код в `qr.png`.
2. Отсканируйте QR-код в мобильном приложении VK: **Сервисы ➔ Настройки (шестерёнка) ➔ QR-код ➔ Сканировать**.
3. Если включена двухфакторная аутентификация, запишите одноразовый код в файл `code.txt` в корне проекта — скрипт сам подставит его в форму и удалит файл.
4. После подтверждения авторизованная сессия сохранится в `session.json`.

### 4. Тестовый запуск

```bash
python3 src/web_notifier.py
```

Отправьте себе тестовое сообщение во ВКонтакте с другого аккаунта — на iPhone должен прийти Push. Остановка: `Ctrl + C`.

---

## 🪶 Web LongPoll (`longpoll_client/`)

Лёгкий альтернативный модуль (~20 МБ RAM): браузер запускается один раз для извлечения веб-токена (`python3 -m longpoll_client.auth --browser`), дальше мониторинг идёт по чистому `aiohttp`-сокету. Требует пакет `aiohttp` (уже есть в `requirements.txt`).

Подробнее — в [longpoll_client/README.md](longpoll_client/README.md).

---

## 📱 Mobile LongPoll (`mobile_longpoll_client/`)

Лёгкий модуль на токене официального приложения VK (Android), без браузера и эмулятора в рантайме:

- Токен: `VK_APP_TOKEN`/`VK_ACCESS_TOKEN` (env/`.env`) или поле `accessToken` в `account.json` приложения (`VK_ACCOUNT_JSON`). Значение токена нигде не логируется.
- Цикл: `messages.getDiff` (LP v21) → `POST a_check` на `server_lp` (`mode=746`, `version=21`) → события type 4/61/62 → Bark-пуши; fallback — `messages.getLongPollServer` + GET `a_check` v2.
- Запросы приближены к официальному Android 8.205 (61462): `POST`-форма, `v=5.291`, официальный `User-Agent`, `Authorization: Bearer`, `X-VK-Android-Client`, `device_id`/`lang`; опционально `VK_DEVICE_ID`, `VK_LANG`, `VK_USER_AGENT`, `VK_CLIENT_AGENT`, `VK_EXTERNAL_DEVICE_ID` (см. `mobile_longpoll_client/README.md`).
- Только стандартная библиотека Python.
- Живьём проверено (декабрь 2026): инициализация, a_check-цикл, текстовое сообщение → Bark-пуш, включая развёрнутый на vps2 сервис `mobile-vk-notifier`; стабильная работа с серверного IP ~3 суток до истечения токена. Срок жизни токена официального приложения — 3 суток (`expiresInSec=259200`); при истечении (VK error 5 `access_token has expired`) демон автоматически обновляет токен через `auth.refreshTokens`, если заданы `VK_EXCHANGE_TOKEN` и `VK_CLIENT_SECRET` (см. `mobile_longpoll_client/README.md`, `BACKLOG.md`, динамика-8).

```bash
python3 -m mobile_longpoll_client.notifier_daemon --check   # проверка токена/кредов без значений
python3 -m mobile_longpoll_client.notifier_daemon --once    # одна a_check-итерация, только типы апдейтов
python3 -m mobile_longpoll_client.notifier_daemon           # демон (нужен BARK_KEY)
```

Подробнее — в [mobile_longpoll_client/README.md](mobile_longpoll_client/README.md).

---

## 🖥 Автозапуск через systemd

Для каждого режима есть свой unit-пример:

| Сервис | Файл примера | Команда |
|---|---|---|
| `vk-notifier` (веб) | `vk-notifier.service.example` | `python3 /root/vk-ios-notifier/src/web_notifier.py` |
| `mobile-vk-notifier` (мобильный) | `mobile-vk-notifier.service.example` | `python3 -m mobile_longpoll_client.notifier_daemon` |

```bash
cp vk-notifier.service.example /etc/systemd/system/vk-notifier.service
# или: cp mobile-vk-notifier.service.example /etc/systemd/system/mobile-vk-notifier.service
nano /etc/systemd/system/<имя-сервиса>.service   # проверьте WorkingDirectory и интерпретатор (venv!)
systemctl daemon-reload
systemctl enable --now <имя-сервиса>
```

> Если зависимости стоят в venv, укажите в `ExecStart` интерпретатор из venv (например, `/root/vk-ios-notifier/.venv/bin/python`), а не системный `/usr/bin/python3`.

Полезные команды:

```bash
journalctl -u <имя-сервиса> -f
systemctl status <имя-сервиса>
systemctl restart <имя-сервиса>
```

---

## 🧪 Тестирование

- Офлайн-юниты (без сети): `pytest tests/test_mobile_longpoll.py` — парсинг апдейтов, параметры a_check, загрузка токена, отсутствие утечки токена в repr.
- Остальные тесты в `tests/` — E2E и интеграционные: ходят в сеть/Bark и живой headless-сессией на `vk.ru/im`, поэтому требуют установленный `pytest`, сеть и (для браузерных) валидную `session.json`. Полный прогон: `pytest`.

---

## 📊 Потребление ресурсов

| Режим | RAM в покое | CPU | Источник оценки |
|---|---|---|---|
| Веб (`src/`) | ~450–480 МБ (Python + headless Chromium) | ~1–2% ядра в покое, всплески при пуше | исторические замеры проекта |
| Web LongPoll (`longpoll_client/`) | ~20 МБ | минимальный (event-driven сокет) | `longpoll_client/README.md` |
| Mobile LongPoll (`mobile_longpoll_client/`) | ~25 МиБ на vps2 | минимальный (блокирующий a_check) | `systemctl show` → MemoryCurrent, декабрь 2026 |

---

## 🔒 Безопасность и приватность

- **В git не попадают:** `.env` (включая `BARK_KEY` и `VK_APP_TOKEN`), `session.json`, `seen_cache*.json`, скриншоты и исследовательские артефакты в `research/android-vk/` (тяжёлое — по его `.gitignore`). Проверяйте `git status` перед коммитом.
- **Токен мобильного режима — это ключ от аккаунта.** Файл с ним держать с правами 0600, не логировать: в логах допустимы только длина, вид (`vk1.`) и хост сервера. При утечке токена его нужно отозвать из приложения/мобильной сессии и вписать новый.
- **Пароль при QR-входе нигде не сохраняется** — авторизация веб-режима держится в `session.json`.
- Содержимое сообщений передаётся напрямую между вашим сервером, шлюзом Bark/APNs и вашим iPhone; пуш включает превью текста и имя собеседника — учитывайте это при выборе Bark-сервера.

---

## 📄 Лицензия

Распространяется под лицензией [MIT](LICENSE).
