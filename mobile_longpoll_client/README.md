# Mobile LongPoll Client (токен официального приложения)

Лёгкий альтернативный демон рядом с `longpoll_client/`: без браузера и без
эмулятора в рантайме. Берёт access token официального Android-приложения VK,
запрашивает креды через `messages.getDiff` (LP v21), крутит `a_check` POST-формой
на `server_lp` (`mode=746`, `version=21`), события новых сообщений
(LP v2 `4`, LP v21 `10004`) и typing превращает в Bark-пуши по тем же правилам
фильтрации, дедупликации и подавления правок, что у вебового клиента. Если
`getDiff` недоступен, остаётся fallback на `messages.getLongPollServer` + GET
`a_check` v2.

## Приближение к официальному приложению VK 8.205 (61462)

По статике APK и живому перехвату на тестовом аккаунте:
- методы API вызываются `POST` формой `application/x-www-form-urlencoded`, а не
  GET-query; `v=5.291`, `https=1`, `lang`, `device_id`, токен — в
  `Authorization: Bearer` (в query/тело не добавляется);
- заголовки: официальный `User-Agent` (`VKAndroidApp/8.205-61462 ...`),
  `X-VK-Android-Client: new`, `Accept: image/webp`; `Client-Agent` передаётся,
  если он задан в `VK_CLIENT_AGENT`;
- креды LongPoll — `messages.getDiff` (`lp_version=21`,
  `supported_events=2,4,5,6,7,18,20,21`, `nested_limit=2`,
  `conversations_limit=20`, `supported_types=...`), затем `POST`
  `https://<server_lp>` с формой `act=a_check&key=...&ts=...&wait=25&mode=746&version=21`
  без `Authorization`;
- `auth.refreshTokens` — `POST` с `v=5.291`, `lang`, `device_id`,
  опциональным `external_device_id` (`VK_EXTERNAL_DEVICE_ID`) и без
  `Authorization`.

Опциональные переменные для совпадения с устройством, на котором получен токен:
`VK_DEVICE_ID`, `VK_LANG` (по умолчанию `en`), `VK_USER_AGENT`,
`VK_CLIENT_AGENT`, `VK_EXTERNAL_DEVICE_ID`. Полностью повторить TLS/HTTP
стек okhttp, `Client-Agent`-подпись и поведение Android-приложения из Python
нельзя; это лишь снижение отличий в запросах, а не гарантия от заморозки.

## Откуда токен

По приоритету: `VK_APP_TOKEN`/`VK_ACCESS_TOKEN` (env или `.env`) →
`account.json` официального приложения (`files/account.json`, поле
`accessToken.S`; путь — `VK_ACCOUNT_JSON`, по умолчанию
`research/android-vk/work/private-pull/account.json`).

Токен нигде не логируется: в логах только длина, вид (`vk1.`) и хост сервера.

## Запуск

```bash
python3 -m mobile_longpoll_client.notifier_daemon --check   # проверка токена и кредов, без значений
python3 -m mobile_longpoll_client.notifier_daemon --once    # одна a_check-итерация, только типы апдейтов
python3 -m mobile_longpoll_client.notifier_daemon           # демон (нужен BARK_KEY в .env)
```

## Диагностика задержек (`[TIMING]`)

На каждое событие с пушем демон пишет строку только с числами (без текста
сообщений и имён):

```
[TIMING] vk_age=2.0s resolve=0.21s bark=1.35s ok=True
```

- `vk_age` — возраст события по timestamp VK на момент прихода в обработчик
  (задержка на стороне VK/a_check, точность — секунды);
- `resolve` — время резолва имени собеседника/чата через VK API;
- `bark` — длительность HTTP-запроса в Bark до ответа;
- `ok` — принят ли пуш Bark'ом (HTTP 200 ⇒ дальше начинается зона APNs/iOS);
- `rchk` — проверка прочитанности: `1` — сообщение уже прочитано в другом
  клиенте (`msg_id <= in_read_cmid` диалога; `in_read` — другой id-space и не используется), пуш подавлен (строка `[ПРОЧИТАНО]`);
  `0` — проверено, ещё непрочитано; `-` — не проверялось/не удалось (fail-open,
  пуш уходит как раньше).
- `wait` — сколько ждали grace-окно (`PUSH_GRACE_SEC`, 3 с от timestamp
  сообщения) перед повторной проверкой `in_read_cmid`: официальное приложение
  помечает сообщение прочитанным на несколько секунд позже прихода события
  к нам, поэтому пуш уходит только если к концу окна сообщение всё ещё
  непрочитано. Ожидание идёт в отдельном потоке, поллинг не блокируется.

На каждый поллинг пишется строка `[POLL]` (только числа/коды): длительность
итерации, возраст ключа кредов, `failed`, число и типы апдейтов и возраст
самого старого type-4 события в пачке (`oldest`). Она разделяет задержку на
стороне VK (пачка приходит уже старой) от локальной очереди. Креды LongPoll
проактивно обновляются каждые 10 минут (`CREDENTIAL_REFRESH_SEC`), а не по
часовому `failed`: большие поздние пачки наблюдались через 44–52 минуты
жизни ключа, эксперимент проверяет эту гипотезу.

## Автообновление access token (`auth.refreshTokens`)

Access token живёт 3 суток (`expiresInSec=259200`). Демон сам обновляет его без
эмулятора: при `VKAuthError` code 5 (и на старте, если `utils.getServerTime`
не проходит) вызывается `auth.refreshTokens` с:

- `VK_EXCHANGE_TOKEN` — exchange token из `auth.getExchangeToken` (нужен
  действующий access token) → `users_exchange_tokens[0].common_token`;
- `VK_CLIENT_SECRET` — `api_secret` Android-приложения VK из манифеста;
- `VK_CLIENT_ID` — опционально, по умолчанию `2274003`.

`exchange_tokens` передаётся **сырой строкой** (JSON-массив отвергается с
`Exchange token is invalid`), `scope=all`, `initiator=expired_token`,
`active_index=0`, `v=5.291`. При успехе новый `VK_APP_TOKEN` обновляется в
памяти и атомарно пишется в `.env` (права 0600); в лог идут только длина и
`expires_in`, значения секретов не логируются. Старый access token остаётся
валидным. Если refresh-креды не заданы или запрос не удался — прежний фолбэк:
`_reload_token()` из env/`.env`/`account.json` + ретрай раз в 5 с (на старте —
выход с ошибкой). Один exchange token выдержал несколько refresh-запросов
подряд; срок его жизни за пределами истечения access token эмпирически не
проверялся (по коду приложения он для этого и предназначен). Первая реальная
проверка на vps2 после истечения access token — 20.12 ~21:00 MSK (записано в
`BACKLOG.md`): если `VK_EXCHANGE_TOKEN` переживёт истечение access token,
автообновление подтверждено на полный цикл; если нет — нужен свежий exchange
token (получается через `auth.getExchangeToken` с действующим access token).

## Известные риски

- Срок жизни токена официального приложения — 3 суток (`expiresInSec=259200`,
  `tokenCreatedMs` в `account.json`). Подтверждено 2026-12-17: токен создан
  14.12 17:49, истёк 17.12 17:49; VK API отвечал error 5 «User authorization
  failed: access_token has expired.»; после истечения демон без refresh-кредов
  пишет `Токен отклонён (5). Перечитываю токен из источника...` каждые 5 с и
  пуши не доставляются. Проактивное обновление LongPoll-кредов
  (`CREDENTIAL_REFRESH_SEC`) access token не продлевает. С заданными
  `VK_EXCHANGE_TOKEN`/`VK_CLIENT_SECRET` токен обновляется автоматически (см.
  раздел выше); без них нужен свежий токен из приложения (перезапуск/вход в
  официальном приложении на устройстве/эмуляторе → свежий `account.json` или
  `VK_APP_TOKEN` → рестарт сервиса). Официальное приложение VK само обновляет
  токен при запуске (подтверждено 2026-12-17 на AVD-снапшоте: новый токен
  создан 20:42:01, срок снова 3 суток, `messages.getLongPollServer` отвечает
  OK; ручной перелогин не потребовался) — запуск приложения из снапшота и
  `adb pull account.json` занимает меньше минуты.
- Токен принят с серверного IP и живой пуш с vps2 подтверждён (декабрь 2026);
  демон стабильно проработал до истечения токена (~3 суток), поведение при
  `failed`-кодах (кроме auth) на серверном IP ещё не исследовано — см.
  `BACKLOG.md` (динамика-8).
- Токен из основного аккаунта — это фактически ключи от аккаунта: файл
  `account.json` с ним хранить как секрет (0600), в git не коммитить.
- Заморозка/бан аккаунта: при `VK error 18` или явном `banned/deactivated/frozen`
  демон сразу шлёт Bark-пуш «VK: аккаунт заморожен» и останавливается; при
  устойчивом `error 5` после `auth.refreshTokens` — после 3 попыток (backoff
  5/10 с), с тем же пушем и остановкой. Нужна разблокировка страницы VK и
  новый вход/токен.

## Фильтр замьюченных чатов (`VK_SKIP_MUTED`)

По умолчанию выключен: пуши из чатов/каналов с выключенными уведомлениями
приходят как раньше. `VK_SKIP_MUTED=1` в env или `.env` включает подавление:
демон раз в 10 минут читает `messages.getConversations` и смотрит
`push_settings` (`disabled_forever` / `disabled_until`); подавленные события
логируются как `[МУТ] пуш подавлен peer_id=...`. Ошибка API — fail-open.
