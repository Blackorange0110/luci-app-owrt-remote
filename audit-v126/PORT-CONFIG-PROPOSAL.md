# OWRT Hub — кастомные порты и выбор reverse-proxy при установке

Дата: 2026-12-01. Статус: предложение для реализации.
Контекст: запрос пользователей панели (VPS, где уже стоят x-ui и Nginx Proxy Manager).
Основано на наработках прод-инсталляции `hub.example.com` (vps-host).

---

## 0. Что уже построено в проде (наша наработка)

На `hub.example.com` (VPS vps-host `203.0.113.10`, Ubuntu 24.04.5) задача
«развести несколько сервисов по своим портам и не пускать Hub наружу голым» уже
решена вручную. Это готовый референс для установщика:

| Порт | Роль |
|---|---|
| `443/tcp` | nginx `stream` + `ssl_preread` — SNI-mux: один публичный порт на всех |
| `80/tcp` | ACME HTTP-01 + редирект на https |
| `8443/tcp` | Xray VLESS-Reality reverse (loopback, наружу ufw не открывает) |
| `8444/tcp` | nginx TLS-терминатор панели → Hub `8088` (loopback) |
| `9443/tcp` | nginx камуфляжный сайт `status.example.com` (loopback, для Reality dest) |
| `8088/tcp` | Hub (loopback) |
| `18080–18107` | entry-порты туннелей на узел (per-node) |
| `19080–19107` | ssh-порты туннелей на узел (per-node) |

SNI-маршрут (`/etc/nginx/stream.d/owrt-remote.conf`):

```nginx
stream {
    map $ssl_preread_server_name $owrt_backend {
        status.example.com  127.0.0.1:8443;   # Xray Reality (selfSNI)
        hub.example.com     127.0.0.1:8444;   # панель -> :8088
        default                127.0.0.1:8443;   # Reality fallback (камуфляж)
    }
    server {
        listen 443;
        listen [::]:443;
        proxy_pass $owrt_backend;
        ssl_preread on;
    }
}
```

Ключевые решения, которые и надо превратить в установщик:

1. **Всё слушает на loopback**, наружу — только `80/443` через nginx. Ни Xray, ни
   панель, ни камуфляж не торчат в интернет напрямую.
2. **Reality вместо VLESS+TLS** (`patches/apply-reality.py`): туннель прячется под
   TLS-хендшейк реального сайта, DPI-проба получает обычную страницу с `9443`.
3. **Параметры Reality уже в env** — патч добавил `OWRT_REMOTE_REALITY_*`
   (см. ниже). Значит ядро уже умеет это конфигурировать, осталось только
   выставить значения из единого файла.
4. **Сертификаты LE на два имени** (`hub.` и `status.`), deploy-hook
   перезагружает nginx+Xray после renew.

Итог: пользователи просят «выбор портов + не ставить свой nginx» — в проде это
уже существует как ручная схема. Предложение ниже делает её **режимом
установщика**, а не набором ручных патчей.

---

## 1. Проблема

На «чистом» VPS установщик делает всё сам (ставит nginx, получает Let's Encrypt,
поднимает Xray и панель). На VPS с соседями возникает конфликт:

- `80`/`443` заняты Nginx Proxy Manager (или caddy/traefik);
- `8443` занят Xray от x-ui (в апстриме Hub vless-порт по умолчанию `8445`, в
  проде — `8443` на loopback);
- пользователь вручную правит скрипт «через нейронку», отключает системный
  nginx, переиспользует чужой бинарник Xray, прячет панель за свой proxy.

Нужно: установщик **сам** спрашивает порты и режим, а не заставляет править код.

---

## 2. Что уже параметризовано в ядре (env)

Ядро Hub читает переменные окружения (`os.environ.get(...)`); их только не умеет
выставлять установщик. Плюс Reality-патч добавил свои:

| Переменная | Дефолт | Что делает |
|---|---|---|
| `OWRT_REMOTE_PORT` | `8088` | порт веб-панели (внутренний HTTP) |
| `OWRT_REMOTE_BIND` | `0.0.0.0` | адрес, на котором слушает веб |
| `OWRT_REMOTE_EXTRA_PORTS` | `` | доп. порты веб (HTTP) |
| `OWRT_REMOTE_TLS_PORTS` | `` | порты, где веб сам держит TLS |
| `OWRT_REMOTE_TLS_CERT` / `_KEY` | `` | сертификат для этих TLS-портов |
| `OWRT_REMOTE_VLESS_PORT` | `8445` (апстрим) / `8443` (прод) | порт Xray reverse (vless) |
| `OWRT_REMOTE_REVERSE_TLS_CERT/KEY/SERVER_NAME` | `` | TLS для reverse-туннеля |
| `OWRT_REMOTE_REALITY_SNI` | `status.example.com` | Reality selfSNI |
| `OWRT_REMOTE_REALITY_PRIVATE_KEY` | * | Reality private key |
| `OWRT_REMOTE_REALITY_PUBLIC_KEY` | * | Reality public key (роутерам) |
| `OWRT_REMOTE_REALITY_SHORT_ID` | * | Reality shortId |
| `OWRT_REMOTE_REALITY_FINGERPRINT` | `firefox` | fingerprint хендшейка |
| `OWRT_REMOTE_REALITY_TARGET` | `127.0.0.1:9443` | куда сливать не-Reality пробу |
| `OWRT_REMOTE_XRAY_CONFIG` | `/etc/xray/owrt-remote.json` | путь к конфигу Xray |
| `OWRT_REMOTE_XRAY_SERVICE` | `owrt-remote-xray` | имя systemd-службы Xray |
| `OWRT_REMOTE_PUBLIC_URL` | `` | как панель видна снаружи (VAPID/redirect) |
| `OWRT_REMOTE_STATE_DIR` | `/var/lib/owrt-remote` | рабочая директория |

Ядро уже параметризовано. Зашиты в **скриптах установки**, а не в ядре:

- `enable-https.sh` безусловно ставит nginx и certbot, слушает `80/443`, а
  `proxy_pass` жёстко пишет `127.0.0.1:8088` (в 3 местах + проверка `/health`).
- Xray-порт и базы туннельных портов прописаны без единой точки входа.
- Нет режима «у меня уже есть reverse proxy, nginx не ставь» и нет режима
  «собери SNI-mux + Reality как на vps-host».

---

## 3. Принцип решения

Один источник правды — `/etc/owrt-remote/hub.env`. Установщик читает его и
**генерирует** из него всё остальное (systemd drop-in, конфиг Xray, nginx-сайты
или сниппет для внешнего proxy). Порты больше нигде не зашиваются.

```
hub.env ──► установщик (install.sh / enable-https.sh / configure)
               ├── /etc/systemd/system/owrt-remote.service.d/hub.env.conf   (Environment=…)
               ├── /etc/systemd/system/owrt-remote-xray.service.d/…         (бинарник/конфиг)
               ├── /etc/xray/owrt-remote.json                                (vless + Reality)
               ├── /etc/nginx/stream.d/owrt-remote.conf                      (managed/sni-mux)
               ├── /etc/nginx/conf.d/owrt-remote.conf                        (managed/sni-mux)
               ├── /etc/nginx/conf.d/status-camouflage.conf                  (sni-mux)
               └── /etc/owrt-remote/reverse-proxy-snippet.conf               (external)
```

Преимущества:

- существующие установки не ломаются: дефолты = текущим значениям;
- порт меняется в одном месте, а не в трёх копиях `127.0.0.1:8088`;
- режим (свой nginx / SNI-mux+Reality / чужой proxy / без TLS) — флаг, а не правка;
- префлайт ловит занятые порты **до** установки и предлагает поменять.

---

## 4. Схема `hub.env`

```bash
# /etc/owrt-remote/hub.env — единый конфиг установки
# Все значения необязательны; ниже — дефолты.

# ---- Веб-панель ----
OWRT_REMOTE_BIND=127.0.0.1          # 0.0.0.0 — напрямую; 127.0.0.1 — за reverse proxy
OWRT_REMOTE_PORT=8088

# ---- Xray reverse transport ----
OWRT_REMOTE_VLESS_PORT=8443         # прод-дефолт (loopback); апстрим — 8445
OWRT_REMOTE_XRAY_LISTEN=127.0.0.1   # loopback, наружу только через nginx

# ---- Туннели (entry-*/ssh-*) ----
OWRT_REMOTE_TUNNEL_BASE=18080       # база entry-портов (прод: 18080–18107)
OWRT_REMOTE_TUNNEL_SSH_BASE=19080   # база ssh-портов  (прод: 19080–19107)

# ---- Reality (selfSNI) ----
OWRT_REMOTE_REALITY_SNI=status.example.com
OWRT_REMOTE_REALITY_PRIVATE_KEY=…
OWRT_REMOTE_REALITY_PUBLIC_KEY=…
OWRT_REMOTE_REALITY_SHORT_ID=…
OWRT_REMOTE_REALITY_FINGERPRINT=firefox
OWRT_REMOTE_REALITY_TARGET=127.0.0.1:9443
OWRT_REMOTE_REALITY_CAMO_PORT=9443  # камуфляжный сайт

# ---- Xray: свой бинарник или чужой ----
OWRT_REMOTE_XRAY_MODE=managed       # managed | reuse
OWRT_REMOTE_XRAY_BIN=               # при reuse: путь, напр. /usr/local/x-ui/bin/xray-linux-amd64
OWRT_REMOTE_XRAY_CONFIG=/etc/xray/owrt-remote.json
OWRT_REMOTE_XRAY_SERVICE=owrt-remote-xray

# ---- TLS / reverse proxy ----
# managed  = Hub ставит nginx+certbot, панель на 443 напрямую (как апстрим)
# sni-mux  = прод-схема: nginx stream SNI-mux на 443 + Reality + камуфляж (vps-host)
# external = nginx НЕ ставим, 80/443 НЕ трогаем; отдаём сниппет для NPM/caddy/traefik
# none     = без TLS (LAN/тест); панель на HTTP, либо сам на OWRT_REMOTE_TLS_PORTS
OWRT_REMOTE_TLS_MODE=managed
OWRT_REMOTE_DOMAIN=                 # домен панели
OWRT_REMOTE_CAMO_DOMAIN=            # для sni-mux: домен камуфляжа (Reality selfSNI)
OWRT_REMOTE_HTTP_PORT=80            # managed/sni-mux: ACME + redirect
OWRT_REMOTE_HTTPS_PORT=443          # managed/sni-mux: публичный HTTPS
OWRT_REMOTE_PANEL_TLS_PORT=8444     # sni-mux: loopback-терминатор панели
OWRT_REMOTE_ACME_EMAIL=

# Для external: готовый сертификат reverse-туннеля (можно тот же, что у NPM/LE)
OWRT_REMOTE_REVERSE_TLS_CERT=
OWRT_REMOTE_REVERSE_TLS_KEY=

OWRT_REMOTE_PUBLIC_URL=             # https://hub.example.com — как снаружи
```

---

## 5. Четыре режима TLS / reverse proxy

### 5.1 `managed` (апстрим, поведение как сейчас)

Установщик ставит nginx + certbot, слушает `HTTP_PORT`/`HTTPS_PORT`, получает
Let's Encrypt (webroot), при неудаче падает на самоподписанный. Логика не
меняется, кроме подстановки портов из `hub.env` в шаблон.

### 5.2 `sni-mux` (прод-наработка, новая как режим)

Генерализует то, что уже собрано на vps-host:

- nginx `stream` + `ssl_preread` на публичном `HTTPS_PORT` (443), маршрут по SNI:
  - `CAMO_DOMAIN` → `127.0.0.1:VLESS_PORT` (Xray Reality);
  - `DOMAIN` → `127.0.0.1:PANEL_TLS_PORT` (TLS-терминатор панели → `PORT`);
  - `default` → `127.0.0.1:VLESS_PORT` (Reality fallback).
- Камуфляжный сайт на loopback `CAMO_PORT` (`status-camouflage.conf`).
- Reality-константы — из `hub.env`, `render-xray` пишет их в `/etc/xray/owrt-remote.json`.
- Всё на loopback; наружу ufw открывает только `HTTP_PORT`/`HTTPS_PORT` (+ssh).
- Сертификаты LE на два имени: `DOMAIN` и `CAMO_DOMAIN`.

Это решение для тех, кому важен **анти-DPI камуфляж** реверса, а не только
удобство портов. Для обычных VPS достаточно `managed`/`external`.

### 5.3 `external` (NPM / caddy / traefik)

- nginx и certbot **не ставятся**; `80`/`443` **не трогаются**.
- Веб слушает `127.0.0.1:PORT`.
- Xray reverse transport слушает `VLESS_PORT`, TLS — из `REVERSE_TLS_CERT/KEY`
  либо самоподписанный (только транспорт).
- Установщик пишет готовый сниппет `/etc/owrt-remote/reverse-proxy-snippet.conf`
  и выводит его в консоль.

Сниппет для NPM / обычного nginx:

```nginx
location / {
    proxy_pass http://127.0.0.1:8088;
    proxy_http_version 1.1;
    proxy_set_header Host              $host;
    proxy_set_header X-Real-IP         $remote_addr;
    proxy_set_header X-Forwarded-For   $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto https;
    proxy_set_header X-Forwarded-Host  $host;
    proxy_set_header Upgrade           $http_upgrade;
    proxy_set_header Connection        "upgrade";
    proxy_read_timeout 3600s;
    proxy_send_timeout 3600s;
}
```

Caddy:

```caddy
hub.example.com {
    reverse_proxy 127.0.0.1:8088
}
```

WebSocket и long-poll (`/api/notifications/wait`, `/api/ssh-session/…/read`) идут
через этот же upstream — `Upgrade`/таймауты в сниппете обязательны.

### 5.4 `none`

Без TLS: панель на `http://IP:PORT` (LAN/тест). Xray reverse — без TLS. Вариант
«без nginx, но с HTTPS»: `TLS_MODE=none` + `OWRT_REMOTE_TLS_PORTS=8443` + свой
сертификат — Hub терминирует TLS сам (ядро это уже умеет).

---

## 6. Изменения в установщике

### 6.1 Префлайт портов (до записи чего-либо)

```sh
check_port() { # $1=порт $2=кому принадлежит
  if ss -lntH "sport = :$1" 2>/dev/null | grep -q .; then
    printf '  [занят] :%s (%s)\n' "$1" "$2"; return 1
  fi
  printf '  [свободен] :%s (%s)\n' "$1" "$2"; return 0
}

preflight() {
  ok=1
  case "$OWRT_REMOTE_TLS_MODE" in
    managed|sni-mux)
      check_port "$OWRT_REMOTE_HTTP_PORT"  "ACME/redirect" || ok=0
      check_port "$OWRT_REMOTE_HTTPS_PORT" "HTTPS/SNI-mux" || ok=0 ;;
    external|none) : ;;
  esac
  check_port "$OWRT_REMOTE_PORT"       "веб-панель" || ok=0
  check_port "$OWRT_REMOTE_VLESS_PORT" "Xray vless" || ok=0
  [ "$ok" = 1 ] || die "Занятые порты выше. Поменяй в hub.env (или через configure) и повтори."
}
```

Плюс детект окружения: если уже крутится nginx/caddy/traefik/NPM, установщик
**подсказывает** `external` или `sni-mux` вместо молчаливого конфликта.

### 6.2 Интерактивный мастер `owrt-remote configure`

```text
$ sudo owrt-remote configure
Веб-панель: порт [8088]: 9090
Xray (vless): порт [8443]: 8443
Туннели: база entry [18080]: 20000 | база ssh [19080]: 21000
TLS / reverse proxy:
  1) managed  — поставить nginx+certbot (80/443), панель напрямую
  2) sni-mux  — nginx stream SNI-mux + Reality + камуфляж (как hub.example.com)
  3) external — у меня свой reverse proxy (NPM/caddy/traefik)
  4) none     — без TLS
Выбор [1]: 2
Домен панели: hub.example.com
Домен камуфляжа (Reality selfSNI): status.example.com
Готово. Перезапускаю службы…
```

Мастер только читает/пишет `hub.env` и вызывает генератор — одна кодовая база
для интерактивного и неинтерактивного (`HUB_CONFIRM=1 owrt-remote configure`).

### 6.3 Генератор (одна функция рендерит всё)

```sh
render_all() {
  mkdir -p /etc/systemd/system/owrt-remote.service.d
  cat > /etc/systemd/system/owrt-remote.service.d/hub.env.conf <<EOF
[Service]
Environment=OWRT_REMOTE_BIND=$OWRT_REMOTE_BIND
Environment=OWRT_REMOTE_PORT=$OWRT_REMOTE_PORT
Environment=OWRT_REMOTE_VLESS_PORT=$OWRT_REMOTE_VLESS_PORT
Environment=OWRT_REMOTE_TUNNEL_BASE=$OWRT_REMOTE_TUNNEL_BASE
Environment=OWRT_REMOTE_TUNNEL_SSH_BASE=$OWRT_REMOTE_TUNNEL_SSH_BASE
Environment=OWRT_REMOTE_REALITY_SNI=$OWRT_REMOTE_REALITY_SNI
Environment=OWRT_REMOTE_REALITY_PRIVATE_KEY=$OWRT_REMOTE_REALITY_PRIVATE_KEY
Environment=OWRT_REMOTE_REALITY_PUBLIC_KEY=$OWRT_REMOTE_REALITY_PUBLIC_KEY
Environment=OWRT_REMOTE_REALITY_SHORT_ID=$OWRT_REMOTE_REALITY_SHORT_ID
Environment=OWRT_REMOTE_REALITY_FINGERPRINT=$OWRT_REMOTE_REALITY_FINGERPRINT
Environment=OWRT_REMOTE_REALITY_TARGET=$OWRT_REMOTE_REALITY_TARGET
Environment=OWRT_REMOTE_TLS_PORTS=$OWRT_REMOTE_TLS_PORTS
Environment=OWRT_REMOTE_TLS_CERT=$OWRT_REMOTE_TLS_CERT
Environment=OWRT_REMOTE_TLS_KEY=$OWRT_REMOTE_TLS_KEY
Environment=OWRT_REMOTE_PUBLIC_URL=$OWRT_REMOTE_PUBLIC_URL
Environment=OWRT_REMOTE_REVERSE_TLS_CERT=$OWRT_REMOTE_REVERSE_TLS_CERT
Environment=OWRT_REMOTE_REVERSE_TLS_KEY=$OWRT_REMOTE_REVERSE_TLS_KEY
EOF

  case "$OWRT_REMOTE_XRAY_MODE" in
    reuse)  render_xray_service "$OWRT_REMOTE_XRAY_BIN" ;;
    managed) install_xray_bin ;;
  esac
  render_xray_config   # vless port + Reality + tunnel bases

  case "$OWRT_REMOTE_TLS_MODE" in
    managed)  render_nginx_managed ;;
    sni-mux)  render_nginx_stream_mux; render_nginx_panel_tls; render_camouflage ;;
    external) render_reverse_proxy_snippet ;;
    none)     : ;;
  esac

  systemctl daemon-reload
  systemctl try-restart owrt-remote owrt-remote-xray
}
```

`enable-https.sh` становится обёрткой над `render_nginx_managed` (только в
`managed`); все порты — из `hub.env`.

### 6.4 Шаблоны `sni-mux` (перенос прод-конфигов в установщик)

`render_nginx_stream_mux` пишет тот самый `stream`-блок с подстановкой портов:

```nginx
stream {
    map $ssl_preread_server_name $owrt_backend {
        ${OWRT_REMOTE_CAMO_DOMAIN}  127.0.0.1:${OWRT_REMOTE_VLESS_PORT};  # Reality
        ${OWRT_REMOTE_DOMAIN}       127.0.0.1:${OWRT_REMOTE_PANEL_TLS_PORT}; # панель
        default                     127.0.0.1:${OWRT_REMOTE_VLESS_PORT};  # fallback
    }
    server {
        listen ${OWRT_REMOTE_HTTPS_PORT};
        listen [::]:${OWRT_REMOTE_HTTPS_PORT};
        proxy_pass $owrt_backend;
        ssl_preread on;
    }
}
```

`render_camouflage` пишет `status-camouflage.conf` на loopback
`OWRT_REMOTE_REALITY_CAMO_PORT`, с root под сайт-пустышку; `render_nginx_panel_tls`
пишет TLS-терминатор панели на loopback `PANEL_TLS_PORT` → `PORT`.

### 6.5 `external`-сниппет пишется автоматически

```sh
render_reverse_proxy_snippet() {
  mkdir -p /etc/owrt-remote
  cat > /etc/owrt-remote/reverse-proxy-snippet.conf <<EOF
# Вставь в NPM/caddy/nginx. Upstream — внутренний HTTP Hub.
# location / {
#     proxy_pass http://127.0.0.1:${OWRT_REMOTE_PORT};
#     proxy_http_version 1.1;
#     proxy_set_header Host \$host;
#     proxy_set_header X-Forwarded-Proto https;
#     proxy_set_header Upgrade \$http_upgrade;
#     proxy_set_header Connection "upgrade";
#     proxy_read_timeout 3600s;
#     proxy_send_timeout 3600s;
# }
EOF
  info "Внешний reverse proxy: забери конфиг из $_
        (или скопируй сниппет ниже)"
}
```

---

## 7. Сценарий «как у автора вопроса» (x-ui + NPM)

```bash
# hub.env
OWRT_REMOTE_BIND=127.0.0.1
OWRT_REMOTE_PORT=8088
OWRT_REMOTE_VLESS_PORT=8443
OWRT_REMOTE_XRAY_MODE=reuse
OWRT_REMOTE_XRAY_BIN=/usr/local/x-ui/bin/xray-linux-amd64
OWRT_REMOTE_XRAY_SERVICE=owrt-remote-xray   # отдельная служба со своим конфигом
OWRT_REMOTE_TLS_MODE=external
OWRT_REMOTE_DOMAIN=hub.example.com
```

Установщик: nginx/certbot не трогает; создаёт `owrt-remote-xray.service` на
существующем бинарнике x-ui со своим конфигом и портом; веб на `127.0.0.1:8088`,
наружу отдаёт NPM по сниппету; reverse-TLS — свой сертификат или самоподписанный.

Результат — та же ручная сборка, но без правки кода.

---

## 8. Миграция существующих установок

- Дефолты `hub.env` совпадают с текущими ⇒ апдейт ничего не меняет.
- Прод `hub.example.com`: Reality уже в env (`OWRT_REMOTE_REALITY_*`) и
  loopback-порты уже выставлены; генерация `hub.env` просто фиксирует их в одном
  файле, `TLS_MODE=sni-mux`.
- Одноразовый шаг: `owrt-remote migrate-config` генерирует `hub.env` из текущих
  systemd drop-in и патчей, чтобы дальше всё жило в одном файле.

---

## 9. Приоритеты реализации

1. `hub.env` + `render_all()` + префлайт портов (база для всего).
2. `OWRT_REMOTE_TLS_MODE=external` + сниппет (главная боль пользователей).
3. `OWRT_REMOTE_XRAY_MODE=reuse` (сценарий x-ui).
4. `OWRT_REMOTE_TLS_MODE=sni-mux` — перенос прод-конфигов vps-host в шаблоны.
5. `OWRT_REMOTE_TUNNEL_BASE` / `SSH_BASE` (кастомные порты туннелей).
6. Интерактивный `owrt-remote configure` поверх генератора.

Пункты 1–3 закрывают ~90% запроса; 4 делает прод-схему воспроизводимой; 5–6 — UX.

---

## 10. Что НЕ меняем (границы)

- Ядро уже читает `OWRT_REMOTE_*` — формат env не ломаем, только выставляем из
  `hub.env`.
- Не удаляем `enable-https.sh` — он остаётся как режим `managed`.
- Не заставляем ставить Docker — решение «голый бинарник + systemd», подходит и
  для слабых VPS.
- Не трогаем схему БД и агентские ключи.
- Reality-патчи (`patches/apply-reality.py`) остаются совместимыми: их константы
  и есть первые жильцы `hub.env`; идемпотентные патчи продолжают работать, пока
  ядро не перенесёт Reality «нативно» в `render-xray`.
