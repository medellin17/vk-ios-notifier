# BACKLOG — vk-ios-notifier: Android-альтернатива сессии

Цель: попробовать иной, нежели веб-Playwright, способ держать сессию VK и получать
события сообщений для пушей в Bark, чтобы обойти эвристики антифрода, которые
морозят веб-сессию (см. `SYSTEM_INVARIANTS.md` п. 1, 12–16). Реверс официального
Android-клиента VK — только исследование на своём/тестовом аккаунте.

## Ограничения и среда

- Телефон: Galaxy A50, без рута, лагающий — годится для `adb pull` APK, запуска и `logcat`; приватные данные приложения и системный CA без рута недоступны.
- Виртуалка — максимум по динамике: rootable AVD x86_64 (VK 8.205 — только arm/native, x86_64-либ нет: трансляция/медленно, риск детекта эмулятора).
- Локальная модель (Strata/Qwen4) — только механические карточки, поочерёдно с виртуалкой, не одновременно (RAM/VRAM/CPU). Её выводы проверяются по evidence.
- Инструменты и артефакты — в `research/android-vk/`; тяжёлое в `.gitignore`, в репозиторий не попадает.

## Сейчас

- [x] 2026-12-14 Клон проекта, инвентаризация репозитория по теме банов: в открытом виде есть выводы в `SYSTEM_INVARIANTS.md`/`README.md`; детальные `.context/FREEZE_HYPOTHESES.md` и `WEB_REVERSE_ENGINEERING.md` в GitHub отсутствуют (`.context/` в `.gitignore`).
- [x] 2026-12-14 Скачан VK 8.205 (61630) XAPK (armeabi-v7a вариант), SHA-256 совпал с опубликованным; подпись APK сверена по блоку v2/v3 (SHA-1 совпал с опубликованным отпечатком). Отчёт: `.context/vk-android-static-report.md`.
- [x] 2026-12-14 Поставлены инструменты в `research/android-vk/tools/`: jadx 1.5.7, apktool 3.0.3, bundletool 1.18.3, platform-tools (adb 37.0.3), jadx-headless-mcp 0.7.1 для rea (SHA-256 совпал с требуемым rea).
- [x] 2026-12-14 Статика-1: манифест (211/76/58/104), `network_security_config` без pin-set, jadx частичный (57169/105036 классов, 65353 java), структура `com.vk.im.engine.internal.longpoll` (socket/sse/messages/channels).
- [x] 2026-12-14 `rea`: ELF-зависимости `libverify`/`libvkcore`/`libplain`; Ghidra-декомпиляция `libvkcore` (180 ф.) и `libplain` (96 ф.); JNI-bindings по всем dex (у `Plain` — 6 нативных методов). Находка: `libvkcore` при провале проверки либ/подписи — `_exit(1)` + `error! verify new libraries in application!` (требует трассировки вызывающего кода).
- [ ] Докачать arm64-бандл 8.205 — источники не отдают автоматом: apk.gold (HTML), APKMirror (Cloudflare на curl, вариант 61630 есть), APKPure CDN для universal APK (403). Варианты: браузерная выкачка с APKMirror или `adb pull` с A50, если VK там стоит.
- [x] 2026-12-14 Статика замкнута: креды из `messages.getDiff` (ключи `key/ts/server_lp/lp_server_unavailable`), дальше `MessagesLongPollCredentials` → `a_check v21`. Открыто только: channels-креды, пара google/Pixelbook в libvkcore.
- [x] 2026-12-14 Динамика-0: SDK в `research/android-vk/android-sdk`, AVD `vk35` (Android 35, google_apis x86_64, 4 ГБ/4 ядра) boot ~38 с; native bridge `libndk_translation` есть. Armeabi-бандл не ставится (`NO_MATCHING_ABIS`); universal APK 8.205 (61462) скачан через браузер с APKMirror, подпись сверена, установлен и запущен на эмуляторе до экрана логина, `libvkcore` грузится без ошибок проверки (`work/emu-launch.png`). Эмулятор остановлен.
- [x] 2026-12-14 Динамика-1: вход в аккаунт выполнен (оконный эмулятор, `hw.keyboard=yes` починил ввод). Logcat после логина вызовов не содержит. Перехват через mitmproxy (CA в системный + apex стор, `--ssl-insecure`) не расшифровал VK-трафик: клиент не доверяет mitm-сертификату для `internal.api.r.vk.com` (пининг/свой trust), пока прокси включён — `Loading error` в приложении. Прокси снят (`http_proxy :0`), сеть и лента восстановлены; эмулятор с `-writable-system` дважды сегфолтился — не использовать.
- [x] 2026-12-14 Динамика-2: root-pull приватного хранилища сделан (структура/имена ключей, без значений: `push_subscriber__token`, `userSessionId`, `MultiAccountCache`, cookie storage; явного API-токена в префах нет). Frida: arm64-server attach отклоняет (jailed), **x86_64-server работает** (attach к arm64-app под трансляцией, Java-бридж собран). Хук `LongPollCall` подтвердил вживую: `api.vk.com`, POST, query len=96, timeout=2000, пересоздание регулярное. Стокового okhttp3 нет (платформенный `com.android.okhttp` + `com.vk.media.ok`), имена `xsna.*` между билдами 61630/61462 различаются. Эмулятор с `-writable-system` сегфолтится — не использовать; после отката снапшота frida-server в госте переустанавливается.
- [x] 2026-12-14 Динамика-3: в runtime 61462 найден исполнитель getDiff — `xsna.elb0` (+парсер `elb0$c`, результат `elb0$a`); spawn-хук Frida снял живые креды (`ts` есть, key len=48, server_lp len=24, lpUnavailable=false; значения не сохранялись). Эмулятор после этого сегфолтнулся, поднят обратно обычным способом, логин в снапшоте цел.
- [x] 2026-12-15 Динамика-4: сессия найдена в `files/account.json` (`accessToken`, значение не извлекалось в отчёты). Токен работает вне приложения с хоста: `utils.getServerTime` ок, `messages.getLongPollServer` ок (key len=48), три итерации a_check — стабильно, ~25 с/итерацию, без failed. Ворота пройдены для прототипа. `com.vk.api.sdk.a.a` по имени в рантайме не нашёлся — публичные методы работают напрямую, слой запроса для прототипа не нужен.
- [x] 2026-12-15 Динамика-5 (прототип): модуль `mobile_longpoll_client/` собран (config/client/parsing/daemon/README), тесты 9/9, живые `--check`/`--once` ок; capture на 8 итераций поймал живой type 4 (тестовое сообщение), плюс служебные 80/507/116, failed не было.
- [x] 2026-12-15 Динамика-6: полный демон на живом сообщении дошёл до Bark-пуша (лог: событие → пуш за ~1,5 с, получение подтверждено пользователем). Попутно исправлен фолбэк конфига (чтение `.env` без aiohttp).
- [x] 2026-12-15 Динамика-7: развёрнут на vps2 — сервис `mobile-vk-notifier` active (enabled, ~25 МиБ RAM), токен внесён в серверный `.env` как `VK_APP_TOKEN` без печати значений; живой тестовый пуш с серверного демона подтверждён (журнал: 1 событие / 1 пуш / 0 ошибок, получение на iPhone подтверждено пользователем).
- [ ] Динамика-8: долгая работа на vps2 — срок жизни/обновление токена вне приложения, поведение при failed/auth на серверном IP, решение о статусе модуля относительно `longpoll_client` (инвариант 9: ядро не подменять без явного решения). Подзадача диагностики задержек пушей: на сервере развёрну `[TIMING]`-лог (коммит `4543c3e`) — строки `vk_age/resolve/bark` без текста; по факту следующей задержки определить сегмент (VK / резолв / Bark HTTP / APNs после HTTP 200). Также исправлен резолв названий бесед (коммит `149cc2b`): сингулярный `getConversationById` с токеном приложения даёт ошибку 3 и отравлял кэш фолбэком «Чат <peer_id>»; теперь плюральный метод как в `longpoll_client/`, обе серверные беседы резолвятся в реальные названия. И подавление пушей по прочитанным сообщениям (коммит `e268c48`): перед пушем сверка `msg_id` с `in_read` диалога, уже прочитанное не пушится (`[ПРОЧИТАНО]`, `rchk=1`), при ошибке API — fail-open; причина дублей — поздняя доставка a_check (`vk_age` >5 с у ~44% событий). Эксперимент доставки (коммит `aa995d9`): `[POLL]`-лог пачек + обновление кредов каждые 10 мин вместо часового `failed` — поздние пачки приходили через 44–52 мин жизни ключа; первое таймерное обновление на vps2 подтверждено вживую, наблюдать, исчезнут ли пачки при малом `key_age`. Попутно найден и исправлен баг отступов (коммит `b99e11a`): read-check `in_read` из-за сломанного replace-all работал только для новых диалогов, для существующих пуши шли без проверки (`rchk=-`, `[ПРОЧИТАНО]` за всё время 0); теперь общий `push_or_skip_read()` в обеих ветках + регрессионные тесты (19/19), на vps2 active.
- [x] 2026-12-14 jadx по dex 11/13/14 отдельно (7170/6009/3923 java). LongPoll-классов там нет; основной `LongPollSyncManager` не найден (обфусцирован), транспорт смотреть по smali classes3: socket-задачи = EventHub-модель (TaskSocketLiveImplEventHub, channel/queue/big_channel/new offset), ApplyDiffLpTask/getDiff.
- [x] 2026-12-14 Merged APK (base+split) + `rea inspect-android-jni-bindings`: `Plain` — 6/6 matched в `libplain.so`; `NativeCore` — 0 (динамическая регистрация).
- [x] 2026-12-14 Grep-1 + trust-стек по smali: pinning в NSC нет; `Ultimate/Platform/StandaloneTrustManager` + `TlsTrustSslFactoryProvider` (classes21), маршруты SYSTEM/CUSTOM_PLATFORM/CUSTOM_STANDALONE/REJECTED, у Standalone строгий собственный валидатор (EdDSA, отказ слабым сигнатурам SHA1/MD5, мин. длина ключа). Pin-строк (`sha256/...`, CertificatePinner) в trust-smali нет — классического пининга не обнаружено. CronetEngine в api/im/auth не найден; `api_sig`/sign-secret строк в `api/internal`+`auth` нет.
- [x] 2026-12-14 Трассировка `libvkcore` замкнута (IDA через rea, 0x55c4): поток из `JNI_OnLoad` аттачит JNIEnv, зовёт проверку 0x139e4 (подпись GET_SIGNATURES hex vs `.rodata`; `nativeLibraryDir` opendir-сверка либ), провал → `_exit(1)` + `error! verify new libraries...`. Ghidra-seed не сработал (function-seed — ARM-мусор на Thumb, code-seed функцию не создал). Пара `google`/`Google Pixelbook` в той же функции — назначение неизвестно.
- [x] 2026-12-14 Креды и исполнение longpoll: `LongPollApiCmd` собирает `https://<server>` + `act=a_check&key=&ts=&wait=&mode=&version=21` (POST, OkHttp); креды — `MessagesLongPollCredentials(sync(pts,ts), key, server, lpServerUnavailable)`, парсер `LongPollResponseParser`, менеджер `LongPollSyncThread` ведёт LongPoll/Socket/SSE. Остался только первоисточник кредов (имя API-метода и JSON-ключи парсера) в классах, которые jadx не отдал.

## Ворота

- [ ] После статики: мобильный транспорт повторим вне приложения или упирается в подпись/аттестацию/проверку целостности? Если второе — стоп и пересмотр (альтернатива: A50 как notification-relay без рута).
- [ ] Динамика на VM — только после отдельного подтверждения; тестовый аккаунт, снапшот, локальная модель выключена.

## Потом (если ворота пройдены)

- [ ] Прототип read-only листенера событий в стиле `longpoll_client`, проверка на тестовом аккаунте, наблюдение заморозок.
- [ ] Docs/memory delta в проекте по итогам фазы.

## Сделано

- 2026-12-14 Проект заведён локально (`/mnt/disk-e/vibecoding/Projects/vk-ios-notifier`), начата статическая фаза.
- 2026-12-14 Фаза 0 (статика-1 + rea по трём либам) — см. `.context/vk-android-static-report.md`.
