# OWRT Hub — расширенная инструкция по установке

Развёртывание форка Blackorange поверх VPS и роутеров OpenWrt. Ориентир —
установка строго с закреплённого коммита `a11ebe4f8a4a2fcf247852fa3a44ed64ecdc310e`
(см. `UPSTREAM-README.md`). Инструкция воспроизводит прод-схему: Hub на VPS,
nginx SNI-mux на 443, Xray VLESS+Reality reverse на 8443, агент на роутерах.

## 0. Архитектура (кратко)

```
интернет ──443──▶ nginx stream (ssl_preread, SNI-mux)
                    ├─ SNI status.* ─▶ 127.0.0.1:8443  (xray VLESS+Reality)
                    ├─ SNI hub.*     ─▶ 127.0.0.1:8444  (nginx TLS → Hub 8088)
                    └─ default        ─▶ 127.0.0.1:8443  (Reality fallback → камуфляж)
```

Порты VPS: `443` наружу; `8443` xray Reality (loopback); `8444` TLS-терминатор
панели; `9443` камуфляжный сайт (loopback, Reality `dest`); `8088` Hub (loopback).
Домены — см. [DOMAINS.md](DOMAINS.md).

## 1. Предпосылки

- **VPS** Ubuntu 24.04 (Debian-совместимо), root/sudo, порт 443 свободен.
- **Зона DNS** в Cloudflare (`example.com` или своя). Понадобятся записи:
  `hub.*` (proxied), `status.*` (**proxied=false**, обязателен для Reality).
- **Роутеры** OpenWrt (aarch64/x86_64), доступ по SSH.
- **Xray** на VPS ставится установщиком; на роутерах агент качает его сам с
  `yichya/openwrt-xray` (при заблокированном release-CDN — протолкнуть бинарь
  вручную, см. §8).

## 2. Клонирование и пин

```sh
git clone git@github.com:Blackorange0110/luci-app-owrt-remote.git
cd luci-app-owrt-remote
git checkout a11ebe4f8a4a2fcf247852fa3a44ed64ecdc310e
```

Все пути ниже — от корня этого клона.

## 3. VPS: установка Hub (база апстрима)

```sh
cd vps
sudo HUB_LOGIN=admin HUB_PASSWORD='<сильный пароль>' \
     OWRT_REMOTE_STATE_DIR=/var/lib/owrt-remote \
     RAW_URL="https://raw.githubusercontent.com/Blackorange0110/luci-app-owrt-remote/a11ebe4f8a4a2fcf247852fa3a44ed64ecdc310e" \
     ./install-vps.sh
```

Установщик поставит зависимости, Xray (XTLS `install-release.sh`) и Hub в
`/opt/owrt-remote/`, создаст systemd-юнит. Пароль задаётся здесь; после установки
он хранится в `/var/lib/owrt-remote/hub-auth.json` (PBKDF2-HMAC-SHA256) и в git
не попадает.

## 4. VPS: Reality-ключи

Генерация пары ключей (перевыпуск при необходимости):

```sh
xray x25519        # → privateKey / publicKey
openssl rand -hex 8   # → shortId
```

- `publicKey` + `shortId` уходят роутерам (клиентская сторона Reality).
- `privateKey` остаётся только на VPS.

Патчи `patches/apply-reality*.py` ожидают ключи в env:
`OWRT_REMOTE_REALITY_PRIVATE_KEY` / `_PUBLIC_KEY` / `_SHORT_ID`. В файлах репозитория
стоят плейсхолдеры `<REALITY_*>` — подставь значения из хранилища секретов.

## 5. VPS: применение патчей

Файлы `patches/*.py` идемпотентны (точная строка + счётчик, abort при дрейфе) и
делают бэкап `*.pre-*` перед изменением.

```sh
cd patches

# 1. VLESS+Reality (selfSNI) — сервер
sudo python3 apply-reality.py            # v125-ядро
#   либо для ядра v126:
sudo python3 apply-reality-v126.py

# 2. Харденинг: убрать admin-бэкдор legacy_admin_ok
sudo python3 apply-hardening.py

# 3. Подавить ложный индикатор «Доступно обновление»
sudo python3 apply-update-suppress.py

# 4. Аудит v126 (подпись компонентов, пароль SSH не в env, чистка SyntaxWarning)
sudo python3 ../audit-v126/apply-v126-audit.py /opt/owrt-remote/owrt-remote-hub.py
```

После каждого — перегенерировать xray-конфиг и перезапустить:

```sh
sudo python3 /opt/owrt-remote/owrt-remote-hub.py render-xray --out /etc/xray/owrt-remote.json
sudo systemctl restart owrt-remote-xray owrt-remote
```

> Примечание для v126: после `apply-v126-audit.py` `signed_component()` требует
> `STATE_DIR/hub-release.json` + `hub-release.sig`; пока их нет — прогнать штатное
> обновление релиза или скопировать `panel-update/release.json`/`release.sig` в
> `STATE_DIR/` (подробно в `audit-v126/V126-AUDIT-CHANGELOG.md`).

## 6. VPS: nginx SNI-mux и камуфляж

Конфиги — в `nginx/`:

- `stream.conf` — stream-блок SNI-mux (ssl_preread) на 443:
  `status.*` → 8443, `hub.*` → 8444, `default` → 8443.
- `http-hub.conf` — TLS-терминатор панели (8444 → 8088) + редирект 80→443.
- `status-camouflage.conf` — камуфляжный сайт на loopback 9443.

Статика камуфляжа — каталог `camouflage/` (index.html, favicon.*, robots.txt,
sitemap.xml, 404.html, history.html). Класть в `/var/www/status.*/`.

```sh
sudo cp nginx/*.conf /etc/nginx/conf.d/      # и/или stream.d/ — по схеме nginx
sudo mkdir -p /var/www/status.<домен>
sudo cp camouflage/* /var/www/status.<домен>/
sudo nginx -t && sudo systemctl reload nginx
```

LE-сертификаты — для `hub.*` и `status.*`. Включить авто-renew; deploy-hook должен
перезагружать nginx и xray после обновления сертификата.

## 7. VPS: systemd-харденинг и пин self-update

Заменить юнит Hub на `systemd/owrt-remote.service` (добавляет `NoNewPrivileges`,
`ProtectHome`, `ProtectKernelTunables`, `ProtectControlGroups` и `RAW_REPO_BASE`,
запиненный на коммит `a11ebe4f`, вместо ветки `main`):

```sh
sudo cp systemd/owrt-remote.service /etc/systemd/system/owrt-remote.service
sudo systemctl daemon-reload && sudo systemctl restart owrt-remote
```

Пин критичен: без него Hub сам себя обновляет на последний `main` апстрима и
сбивает патчи.

## 8. Роутер: установка агента

Агент — `_agent_v126/owrt-remote` (пропатченный, Reality). Ставить поверх штатного
`/usr/sbin/owrt-remote`:

```sh
scp _agent_v126/owrt-remote root@<router>:/tmp/owrt-remote.new
ssh root@<router> '
  [ -f /usr/sbin/owrt-remote.reality-bak ] || cp -p /usr/sbin/owrt-remote /usr/sbin/owrt-remote.reality-bak
  mv -f /tmp/owrt-remote.new /usr/sbin/owrt-remote && chmod 755 /usr/sbin/owrt-remote
  uci set owrtremote.main.transport_security=reality
  uci set owrtremote.main.reality_server_name=status.<домен>
  uci set owrtremote.main.reality_public_key=<publicKey>
  uci set owrtremote.main.reality_short_id=<shortId>
  uci set owrtremote.main.reality_fingerprint=firefox
  uci set owrtremote.main.reality_spider_x=/
  uci commit owrtremote
  owrt-remote render-client && /etc/init.d/owrt-remote restart
'
```

Если release-CDN `github.com` режется на сети роутера (бинарь xray не качается),
скачать `xray` с рабочего роутера (`/tmp/owrt-xray/xray`, aarch64) и протолкнуть
на проблемный с последующим `chmod 755` (иначе `Permission denied`).

## 9. Регистрация роутера в панели

На VPS:

```sh
cd /opt/owrt-remote
python3 owrt-remote-hub.py add-router \
  --id <name> --name "<name>" --entry-port <N> \
  --vps-host status.<домен> --vless-port 443 \
  --admin-host 127.0.0.1 --admin-port 80 --ssh-host 127.0.0.1 --ssh-port 22
python3 owrt-remote-hub.py print-openwrt-config \
  --id <name> --hub-url https://hub.<домен>
python3 owrt-remote-hub.py render-xray --out /etc/xray/owrt-remote.json \
  && systemctl restart owrt-remote-xray
```

`add-router` — upsert: UUID сохраняются при повторном вызове без `--vless-uuid`.

## 10. Проверка

```sh
# VPS
systemctl status owrt-remote owrt-remote-xray nginx
ss -lntp | grep -E ':(80|443|8443|8444|9443|8088)'
xray run -test -config /etc/xray/owrt-remote.json
curl -sS http://127.0.0.1:8088/health

# Reality-хендшейк жив (active reverse-каналы)
ss -tnp | grep ':8443' | grep -c ESTAB

# Роутер
owrt-remote status
owrt-remote heartbeat
```

Признак рабочего Reality: в логе xray `accepted tcp:127.0.0.1:22 [...]` и рост
числа ESTAB на 8443. Предупреждение `Xray ... REALITY: Listening on non-443
ports ...` — ожидаемо (xray слушает 8443 за nginx, наружу открыт только 443).

## 11. Откат

Каждый патч делает бэкап `*.pre-*`. Откат Reality на роутере:

```sh
ssh root@<router> '
  mv -f /usr/sbin/owrt-remote.reality-bak /usr/sbin/owrt-remote
  uci set owrtremote.main.transport_security=tls
  uci delete owrtremote.main.reality_server_name
  uci delete owrtremote.main.reality_public_key
  uci delete owrtremote.main.reality_short_id
  uci delete owrtremote.main.reality_fingerprint
  uci delete owrtremote.main.reality_spider_x
  uci commit owrtremote
  owrt-remote render-client && /etc/init.d/owrt-remote restart
'
```

На VPS — восстановить hub.py и xray-конфиг из бэкапов и перезапустить сервисы.

## 12. Где лежат секреты (в git — ничего)

| Секрет | Где |
|---|---|
| Пароль панели | `/var/lib/owrt-remote/hub-auth.json` (0600) |
| hub_token, VLESS-UUID | `/etc/config/owrtremote` (роутер), `/var/lib/owrt-remote/hub.db` (VPS) |
| Reality privateKey | env `OWRT_REMOTE_REALITY_PRIVATE_KEY` на VPS |
| Cloudflare токен | `/root/.secrets/cloudflare.ini` на vps-host |

В `patches/` вместо ключей — плейсхолдеры `<REALITY_*>`; реальные значения берутся
из env/KeePass и в коммит не попадают.
