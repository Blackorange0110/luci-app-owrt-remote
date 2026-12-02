# Работа над ошибками — развёртывание VPS (mos) + агент TR3000

Дата: 2026-12-02. Охватывает перенос Hub на VPS `mos` (203.0.113.40),
домены зоны `example.com`, перевод агента `cudy-tr3000` на VLESS+Reality
и подготовку инсталлера для конечного пользователя.

Формат каждой записи: симптом → причина → что сделано.

## 1. Cloudflare отдавал HTTP 403

**Симптом.** При обращении к доменам панели/Reality возвращался
`Код состояния отклика не указывает на успешное выполнение: 403 (Forbidden)`.

**Причина.** Домены были в режиме Proxied (оранжевое облако Cloudflare).
Reality требует прямой TLS-хендшейк (TLS passthrough): Cloudflare на прокси
перехватывает TLS, ломает Reality и мешает выпуску сертификатов Let's Encrypt.

**Исправление.** Переведены в DNS-only (`proxied=false`):
`mos-hub.example.com` (панель) и `mos-status.example.com`
(Reality selfSNI + камуфляж). Правило: домены под Reality всегда серым облаком.

## 2. SSH: Host key verification failed

**Симптом.** `Host key verification failed` при подключении к свежему хосту.

**Причина.** Host key изменился (переустановка VPS/роутера) либо ещё не был
записан в `known_hosts`.

**Исправление.** В `~/.ssh/config` для парка роутеров и VPS стоит
`StrictHostKeyChecking accept-new` + явный `IdentityFile` + `IdentitiesOnly yes`.
При осознанной смене хоста — удалить устаревшую строку `known_hosts` и сверить
отпечаток вручную.

## 3. Агент держал устаревшие endpoint'ы (test-wrtbag / mos.example.com)

**Симптом.** После пересоздания VPS xray на роутере не `running`,
reverse-туннель не поднимается, heartbeat не доходит.

**Причина.** Роутер держал старые `vps_host`, `hub_url`, `public_url` и
`vless_uuid`/`ssh_vless_uuid`/`hub_token`, которые не совпадали с новой БД hub.

**Исправление.** Переведено на новые значения (uci `owrtremote.main`):
`vps_host` + `reality_server_name` → `mos-status.example.com`;
`hub_url` + `public_url` → `https://mos-hub.example.com`; выданы свежие
`vless_uuid`/`ssh_vless_uuid` из `hub.db` и `hub_token` из `agent.token`.
Затем `owrt-remote render-client && /etc/init.d/owrt-remote restart`.

## 4. hub_token не лежит в hub.db — это agent.token

**Причина.** В таблице `routers` базы `hub.db` колонки `hub_token` нет.
Эндпоинт `/api/heartbeat` хаба проверяет заголовок
`Authorization: Bearer <token>` против `agent_token`, который читается из
`/var/lib/owrt-remote/agent.token` (или `OWRT_REMOTE_AGENT_TOKEN`).

**Исправление.** `hub_token` агента берётся из `agent.token` на VPS, а не из
`hub.db`. В инсталлере это параметр `OWRT_HUB_TOKEN`.

## 5. sqlite3 отсутствует на VPS

**Симптом.** `sqlite3: command not found` при попытке читать `hub.db`.

**Исправление.** Использовать `python3` (stdlib `sqlite3`). Скрипт передавать
через stdin (`python3 -`), а не как inline `-c`.

## 6. Inline python/ssh ломается из-за вложенных кавычек

**Симптом.** `ParserError` / `SyntaxError` при передаче `python3 -c "…"` через
двойные кавычки PowerShell и `ssh`.

**Исправление.** Передавать код python как here-string/heredoc по stdin:
`$py | ssh host "python3 -"`. Никаких экранированных кавычек.

## 7. scp не работает на dropbear (нет sftp-server)

**Симптом.** `ash: /usr/libexec/sftp-server: not found`, `Connection closed`.

**Причина.** Роутер использует dropbear без подсистемы sftp.

**Исправление.** Файлы переносить через `base64 <файл>` по ssh с последующей
расшифровкой, либо `ssh host "cat файл" > локальный_файл` (байт-в-байт).

## 8. Репо files/ был неполным: нет verify-xray.sh и trust-якорей

**Симптом.** Агент `_agent_v126/owrt-remote` жёстко требует
`/usr/lib/owrt-remote/verify-xray.sh`, а также каталог подписи
`/etc/owrt-remote/xray-trusted-catalog` (+ `.sig`) и
`/etc/owrt-remote/xray-update-public-key.pem`. В репо их не было — установленный
с репозитория агент падал бы на этапе установки xray
(«signature verifier missing»).

**Причина.** `files/` был старой версией дерева агента; свежие файлы
подтягивались на флот через панель, а не из репозитория.

**Исправление.** В `files/` добавлены `verify-xray.sh`, `xray-trusted-catalog`,
`xray-trusted-catalog.sig` и `xray-update-public-key.pem`. Все четыре —
публичные данные (публичный ключ Ed25519, список sha256-релизов и подпись),
секретов не содержат. Модель доверия соблюдается: trust-якоря приходят из
доверенного репозитория оператора, а бинарник xray — из внешнего зеркала
`yichya/openwrt-xray` и сверяется по каталогу.

## 9. Устаревший шаблон /etc/config/owrtremote

**Причина.** `files/etc/config/owrtremote` не содержал reality-ключей и имел
`vps_port 8443` (у reality-агента дефолт 8445, у mos — 443).

**Исправление.** Инсталлер пишет конфиг явно через `uci set` (все ключи,
включая `transport_security=reality`, `reality_*`, `vps_port=443`), а не
полагается на шаблон из репозитория.

## Итог

Все перечисленные ошибки закрыты. Роутер `cudy-tr3000` работает на
`mos-hub.example.com` (Reality, entry 18080/19080), heartbeat свежий,
reverse-туннель ESTAB. Для конечного пользователя подготовлен `install-agent.sh`,
который автоматизирует установку агента и исключает ошибки 3, 8 и 9.
