# luci-app-owrt-remote — форк Blackorange

**Версия: 2.0 beta**

Форк [kzolotarev95/luci-app-owrt-remote](https://github.com/kzolotarev95/luci-app-owrt-remote),
закреплённый на коммите `a11ebe4f8a4a2fcf247852fa3a44ed64ecdc310e` (2026-11-27).
Оригинальный README сохранён как [UPSTREAM-README.md](UPSTREAM-README.md).

Репозиторий содержит исходники апстрима плюс слой изменений Blackorange:
патчи транспорта/безопасности, аудит v126, конфиги nginx/systemd, камуфляжный
сайт и документацию. Установка — строго с закреплённого коммита, а не с ветки
`main` апстрима.

## Что добавлено поверх апстрима

| Каталог/файл | Назначение |
|---|---|
| `patches/` | Идемпотентные патчи hub/агента (Reality, TLS, харденинг, подавление ложного апдейта) |
| `audit-v126/` | Аудит v126: patch + report + ТЗ для разработчика + пропатченный hub |
| `_agent_v126/owrt-remote` | Пропатченный агент OpenWrt (Reality-транспорт) |
| `install-agent.sh` | Инсталлер агента для конечного пользователя (Reality, без секретов) |
| `nginx/` | SNI-mux, TLS-терминатор панели, камуфляжный сайт |
| `systemd/owrt-remote.service` | Харденинг + пин self-update |
| `camouflage/` | Статические файлы камуфляжного сайта |
| `docs/DOMAINS.md` | Все домены зоны example.com и их назначение |
| `docs/INSTALL-EXTENDED.md` | Расширенная инструкция по установке |
| `docs/ERROR-REVIEW.md` | Работа над ошибками развёртывания VPS + агент |
| `docs/UPSTREAM-NOTES.md` | Отчёт для разработчика апстрима: что изменено и предложения |

## Главные изменения

1. **Транспорт reverse-туннеля → VLESS+Reality (selfSNI).** Штатный `security:none`
   шейпится по DPI; Reality прячет туннель под TLS-хендшейк реального сайта.
2. **Убран постоянный admin-бэкдор** (`legacy_admin_ok` → `False`).
3. **Systemd-харденинг** Hub (`NoNewPrivileges`, `ProtectHome`, …) и **пин self-update**.
4. **Подавление ложного «Доступно обновление»** (sha кандидата против sha базовой
   ревизии, а не пропатченного файла).
5. **Аудит v126** — проверка подписи компонентов, пароль SSH не в env, чистка
   `SyntaxWarning` и т.д. (подробно в `audit-v126/`).

## Секреты

Ключи, пароли и токены в этот репозиторий **не кладутся** — в `patches/` вместо
Reality-ключей стоят плейсхолдеры `<REALITY_*_KEY>`. Реальные значения — в
KeePass / env. Перечень того, где что лежит, — в `docs/INSTALL-EXTENDED.md`.

## Установка агента (конечный пользователь)

На роутере OpenWrt под root, без клонирования репозитория:

```sh
curl -fsSL https://raw.githubusercontent.com/Blackorange0110/luci-app-owrt-remote/main/install-agent.sh -o /tmp/install-agent.sh

OWRT_ROUTER_ID=my-router \
OWRT_HUB_URL=https://hub.example.com \
OWRT_HUB_TOKEN=... \
OWRT_VPS_HOST=status.example.com \
OWRT_VLESS_UUID=... \
OWRT_SSH_VLESS_UUID=... \
OWRT_REALITY_PUBLIC_KEY=... \
OWRT_REALITY_SHORT_ID=... \
sh /tmp/install-agent.sh
```

Значения `OWRT_HUB_TOKEN`, `OWRT_VLESS_UUID`, `OWRT_SSH_VLESS_UUID`,
`OWRT_REALITY_PUBLIC_KEY`, `OWRT_REALITY_SHORT_ID` выдаёт оператор Hub / панель.
Секреты в скрипт не вшиты и передаются только через переменные окружения.
Скрипт идемпотентен, ставит Reality-агента, xray (по архитектуре/пакету
автоматически) и стартует сервис. Разбор ошибок развёртывания —
[docs/ERROR-REVIEW.md](docs/ERROR-REVIEW.md).

## Быстрый старт

См. [docs/INSTALL-EXTENDED.md](docs/INSTALL-EXTENDED.md). Коротко:

```sh
git clone --recurse-submodules git@github.com:Blackorange0110/luci-app-owrt-remote.git
git -C luci-app-owrt-remote checkout a11ebe4f8a4a2fcf247852fa3a44ed64ecdc310e
```

Дальше — установка VPS и агентов по расширенной инструкции.
