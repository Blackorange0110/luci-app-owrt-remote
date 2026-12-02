# OWRT Hub: VLESS+Reality reverse-транспорт (2026-12-02) — обезличенная версия

Перевод reverse-туннелей OWRT Hub с `VLESS+TLS` на `VLESS+Reality` (selfSNI,
порт 443, полная маскировка). Это повторение схемы, которая уже работала на
предыдущей версии Hub, но для ядра v126.

> Все чувствительные значения (домены, IP, ключи, имена узлов) заменены
> плейсхолдерами `<...>`. Реальные значения — только в закрытой рабочей копии.

## Причина перехода

TLS-транспорт был фактически сломан для большинства роутеров:

- роутеры ходили `vps_host=<CAMOUFLAGE_DOMAIN>` и `tlsSettings.serverName=<CAMOUFLAGE_DOMAIN>`;
- xray на VPS слушал `8443` и отдавал сертификат `<HUB_DOMAIN>` (`hub.env` → `OWRT_REMOTE_REVERSE_TLS_CERT`);
- SNI камуфляжа против сертификата панели → `certificate verify failed` (`allowInsecure: false`) → VLESS reverse не поднимался.

Reality убирает проверку сертификата: вместо неё пара `publicKey` + `shortId`.
Внешне рукопожатие выглядит как обычный TLS к камуфляжному сайту
`<CAMOUFLAGE_DOMAIN>` (selfSNI), поэтому DPI не отличает его от легитимного
HTTPS.

## Архитектура (VPS, `<VPS_IP>`)

```
интернет ──443──▶ nginx stream (SNI-mux, ssl_preread)
                    ├─ SNI <CAMOUFLAGE_DOMAIN> ─▶ 127.0.0.1:8443  (xray VLESS+Reality)
                    ├─ SNI <HUB_DOMAIN>         ─▶ 127.0.0.1:8444  (панель → :8088)
                    └─ default                  ─▶ 127.0.0.1:8443  (Reality fallback)

xray inbound 8443 (reality):
  dest        = 127.0.0.1:9443   # не-Reality проба → камуфляж
  serverNames = [<CAMOUFLAGE_DOMAIN>]
  privateKey  = (на VPS, см. ниже)
  shortIds    = [<SHORT_ID>]

nginx http 9443 = камуфляжный сайт <CAMOUFLAGE_DOMAIN> (LE-сертификат камуфляжа)
```

Порты:

- `443/tcp`  — наружу, nginx SNI-mux (несколько назначений).
- `8443/tcp` — xray Reality inbound (слушает `0.0.0.0`, наружу ufw не открывает).
- `8444/tcp` — nginx TLS-терминатор панели Hub (loopback).
- `9443/tcp` — nginx камуфляж `<CAMOUFLAGE_DOMAIN>` (loopback, Reality dest).

## Reality-параметры

| Параметр | Значение | Где используется |
|---|---|---|
| SNI (selfSNI) | `<CAMOUFLAGE_DOMAIN>` | server `serverNames[]`, client `serverName` |
| publicKey | `<REALITY_PUBLIC_KEY>` | клиент (роутер) |
| shortId | `<SHORT_ID>` | сервер `shortIds[]`, клиент `shortId` |
| fingerprint | `firefox` | клиент |
| spiderX | `/` | клиент |
| dest | `127.0.0.1:9443` | сервер `realitySettings.dest` |

`privateKey` (сервер) хранится только на VPS:
`/opt/owrt-remote/owrt-remote-hub.py` → `REALITY_PRIVATE_KEY` (переопределяется
через env `OWRT_REMOTE_REALITY_PRIVATE_KEY`). Секрет — в git не добавлять.

Генерация пары ключей (для перевыпуска): `xray x25519` (privateKey → publicKey),
`openssl rand -hex 8` (shortId).

## Изменённые файлы

### VPS

- `/opt/owrt-remote/owrt-remote-hub.py` — патч `patches/apply-reality-v126.py`:
  - `DEFAULT_VLESS_PORT` default `8445` → `8443`;
  - добавлены константы `REALITY_*` (env-overridable);
  - `server_transport_settings()` / `client_transport_settings()` — ветка `reality`;
  - `make_server_xray_config()` — inbound listen берёт `--listen-port` (8443),
    а не per-router `vless_port` (443, клиентский порт за nginx);
  - `build_openwrt_config_payload()` / `build_openwrt_config_lines()` — поля
    `reality_server_name/public_key/short_id/fingerprint/spider_x` в UCI.
  - Бэкап: `/opt/owrt-remote/owrt-remote-hub.py.pre-reality-v126`.
- `/etc/xray/owrt-remote.json` — перегенерирован (`render-xray --listen-port 8443`),
  inbound `security=reality`. Бэкап: `.pre-reality-v126`.
- БД `/var/lib/owrt-remote/hub.db` — `routers.transport_security='reality'` (все 29).
- Перезапущены `owrt-remote-xray` и `owrt-remote` (hub).

### Роутеры

- `/usr/sbin/owrt-remote` — добавлена ветка `reality` в `render_client_config`
  (источник: `_agent_v126/owrt-remote`, снят с образца v126 + патч). Бэкап на роутере:
  `/usr/sbin/owrt-remote.reality-bak`.
- `uci owrtremote.main` — `transport_security=reality` + `reality_*` (public_key,
  short_id, fingerprint, spider_x, server_name=<CAMOUFLAGE_DOMAIN>).

### Локальные артефакты (рабочая копия)

- `patches/apply-reality-v126.py` — патч hub.py.
- `_agent_v126/owrt-remote` — пропатченный агент v126 (reality).
- `deploy/deploy-reality-fleet.ps1` — развёртывание на флот через headscale.
- `deploy/reality-fleet-results.txt` — журнал развёртывания.

## Статус флота

- Развёрнуто на reality: **25** роутеров (образец + 24 по headscale, `REALITY_BLOCKS=2`).
- Reverse подтверждён (SSH до dropbear роутера) на 6 узлах (включая образец).
- Не развёрнуты / offline на момент работ:
  - тестовый стенд (не в флоте);
  - один роутер offline (вне headscale-подсети 100.64);
  - два роутера — headscale timeout;
  - один роутер — развёрнут (config reality, xray running), но heartbeat fail
    (`https_required`) и reverse не поднялся — отдельная сетевая проблема доступа
    к `<VPS_IP>`, не связана с транспортом.

## Как развернуть на новом/отставшем роутере

```sh
# с админ-ПК (Windows), SSH-ключ из профиля развёртывания
scp _agent_v126/owrt-remote root@<tailnet-ip>:/tmp/owrt-remote.new
ssh root@<tailnet-ip> '
  [ -f /usr/sbin/owrt-remote.reality-bak ] || cp -p /usr/sbin/owrt-remote /usr/sbin/owrt-remote.reality-bak
  mv -f /tmp/owrt-remote.new /usr/sbin/owrt-remote && chmod 755 /usr/sbin/owrt-remote
  uci set owrtremote.main.transport_security=reality
  uci set owrtremote.main.reality_server_name=<CAMOUFLAGE_DOMAIN>
  uci set owrtremote.main.reality_public_key=<REALITY_PUBLIC_KEY>
  uci set owrtremote.main.reality_short_id=<SHORT_ID>
  uci set owrtremote.main.reality_fingerprint=firefox
  uci set owrtremote.main.reality_spider_x=/
  uci commit owrtremote
  owrt-remote render-client && /etc/init.d/owrt-remote restart
'
```

Проверка: `grep -c '"security": "reality"' /etc/xray/owrt-remote-client.json` → `2`.

## Как откатить

Сервер (VPS):

```sh
cp -p /opt/owrt-remote/owrt-remote-hub.py.pre-reality-v126 /opt/owrt-remote/owrt-remote-hub.py
cp -p /etc/xray/owrt-remote.json.pre-reality-v126 /etc/xray/owrt-remote.json
# БД: update routers set transport_security='tls';
systemctl restart owrt-remote owrt-remote-xray
```

Роутер:

```sh
mv -f /usr/sbin/owrt-remote.reality-bak /usr/sbin/owrt-remote
uci set owrtremote.main.transport_security=tls
uci delete owrtremote.main.reality_server_name
uci delete owrtremote.main.reality_public_key
uci delete owrtremote.main.reality_short_id
uci delete owrtremote.main.reality_fingerprint
uci delete owrtremote.main.reality_spider_x
uci commit owrtremote
owrt-remote render-client && /etc/init.d/owrt-remote restart
```

## Проверка сервера

```sh
# inbound стал reality
python3 -c "import json;c=json.load(open('/etc/xray/owrt-remote.json'));print([i['streamSettings']['security'] for i in c['inbounds'] if i['protocol']=='vless'])"
# валидность
xray run -test -config /etc/xray/owrt-remote.json
# активные reverse-каналы (nginx → xray)
ss -tnp | grep ':8443' | grep -c ESTAB
# reverse SSH к роутеру (доходит до dropbear = reverse жив)
ssh -p 19086 -o StrictHostKeyChecking=no root@127.0.0.1
```

Примечание: `Xray ... REALITY: Listening on non-443 ports ...` — ожидаемое
предупреждение (xray слушает 8443 за nginx SNI-mux, наружу открыт только 443).
