# Домены зоны example.com

Единая зона `example.com` (DNS — Cloudflare). Домены делятся на три группы:
OWRT Hub (панель + reverse-транспорт), VPN-транспорт (конечные точки релея) и
инфраструктурные хосты. Ключи, пароли и токены сюда **не входят** — только
доменные имена и их назначение.

## Сводная таблица

| FQDN | Подсистема | Назначение | Резолвится в | Cloudflare proxied | Порты |
|---|---|---|---|---|---|
| `hub.example.com` | OWRT Hub | Веб-панель управления роутерами | 192.0.2.10 / 192.0.2.11 (CF), origin vps-host:443 | да | 443, 80 |
| `status.example.com` | OWRT Hub | Reality selfSNI + камуфляжный сайт | 203.0.113.10 (прямой) | **нет** (обязателен прямой резолв) | 443 |
| `owrt.example.com` | OWRT Hub | Устаревший reverse-SNI (не маршрутизируется) | 203.0.113.10 | нет | — |
| `example.com` | apex | Корень зоны; используется как Reality-SNI для vpn-a | — | — | — |
| `base.example.com` | VPN-транспорт | Конечная точка vpn-a VPS (reality/tls/trojan/hysteria) | 203.0.113.20 | — | 443 |
| `ruru.example.com` | VPN-транспорт | Конечная точка vpn-b VPS (reality/tls/trojan/hysteria) | 203.0.113.30 | — | 443 |
| `th.example.com` | VPN-транспорт | Конечная точка vpn-c VPS (reality/tls/hysteria) | vpn-c (ssh-хост) | — | 443 |
| `mow.example.com` | Reality-SNI | SNI, который предъявляют клиенты vpn-b-Reality | — | — | — |
| `thome.example.com` | Reality-SNI | SNI, который предъявляют клиенты vpn-c-Reality | — | — | — |
| `dev.example.com` | Инфраструктура | Сервер разработчика (dev) | 203.0.113.40 | — | 22 (ssh) |
| `router-2.duckdns.org` | Тест | Публикация тестовых артефактов аудита | — | — | — |

## OWRT Hub — подробно

### hub.example.com (панель)

- Веб-интерфейс OWRT Hub, логин `admin` (пароль задаётся при установке, хранится
  в `hub-auth.json`, в репозиторий не кладётся).
- Cloudflare-proxied: наружу резолвится в CF-адреса, origin = vps-host:443.
- Маршрут на origin (nginx SNI-mux, `nginx/stream.conf`):
  `hub.example.com` → `127.0.0.1:8444` (nginx TLS-терминатор) → `127.0.0.1:8088` (Hub).
- LE-сертификат: `/etc/letsencrypt/live/hub.example.com/`.

### status.example.com (Reality selfSNI + камуфляж)

- Двойная роль:
  1. **selfSNI** для VLESS+Reality: клиенты (роутеры) предъявляют этот SNI,
     xray принимает только Reality-рукопожатия;
  2. **камуфляж**: не-Reality проба (curl / DPI) на этот домен получает обычную
     статус-страницу, а не xray.
- `proxied=false` **обязателен**: Reality требует прямой резолв на origin
  (203.0.113.10). Проксирование через Cloudflare ломает Reality-хендшейк.
- Маршрут на origin: `status.example.com` → `127.0.0.1:8443` (xray Reality
  inbound), который `dest=127.0.0.1:9443` отдаёт камуфляжный сайт.
- LE-сертификат: `/etc/letsencrypt/live/status.example.com/`.

### owrt.example.com (устаревший)

- Исторически — reverse-SNI для TLS-транспорта. После перевода на Reality
  SNI-mux его больше не маршрутизирует, TLS-хендшейк на нём падает.
- Оставлен в DNS; для новых инсталляций не используется.

## VPN-транспорт (tachyon/podkop)

Эти домены относятся к обфусцированному релею (VLESS-Reality / TLS-WS /
Trojan-gRPC / Hysteria2) и задокументированы для полноты картины зоны:

- `base.example.com` — vpn-a VPS (203.0.113.20). Reality-SNI для него —
  `example.com` (apex).
- `ruru.example.com` — vpn-b VPS (203.0.113.30). Reality-SNI — `mow.example.com`.
- `th.example.com` — vpn-c VPS. Reality-SNI — `thome.example.com`.

Ключи и пароли этих транспортных линков (pbk/sid/пароли hysteria2) в репозиторий
не входят; они в конфигах роутеров и в хранилище секретов.

## DNS-замечания

- Зона обслуживается в Cloudflare; токен API — `/root/.secrets/cloudflare.ini`
  на vps-host (в git не кладётся).
- `status.example.com` — единственный домен OWRT Hub, которому **нельзя**
  включать Cloudflare-proxy (см. выше).
- Остальные OWRT Hub домены можно проксировать; `hub` проксируется.
