# Mobile LongPoll Client (токен официального приложения)

Лёгкий альтернативный демон рядом с `longpoll_client/`: без браузера и без
эмулятора в рантайме. Берёт access token официального Android-приложения VK,
спрашивает `messages.getLongPollServer` и крутит классический `a_check`
(lp_version=2), события (4/61/62) превращает в Bark-пуши по тем же правилам
фильтрации, дедупликации и подавления правок, что у вебового клиента.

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
- `ok` — принят ли пуш Bark'ом (HTTP 200 ⇒ дальше начинается зона APNs/iOS).

## Известные риски

- Срок жизни токена вне приложения и его обновление не исследованы
  (`expiresInSec` лежит в том же `account.json`).
- Токен принят с серверного IP и живой пуш с vps2 подтверждён (декабрь 2026);
  поведение при долгой службе (часы/дни) и при failed/auth-ошибках на
  серверном IP ещё не исследовано — см. `BACKLOG.md` (динамика-8).
- Токен из основного аккаунта — это фактически ключи от аккаунта: файл
  `account.json` с ним хранить как секрет (0600), в git не коммитить.
