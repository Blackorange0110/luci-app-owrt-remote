# OWRT Hub v201-r2

Релизная форма самостоятельной линии `Blackorange0110/luci-app-owrt-remote`.
Нумерация этой линии начинается с **201-2**, чтобы обновление не путалось с
апстримными v125/v126/v130: панель и агент роутера сравнивают версии как кортеж
`(version, release)`, а не как строку.

## Нумерация

| Параметр | Значение | Где |
|---|---|---|
| Версия панели | `v201` | `vps/owrt-remote-hub.py`, оба маркера `appBannerVersion` |
| Ревизия пакета роутера | `201 2` | `files/usr/share/owrt-remote/panel-version` |
| Пакет OpenWrt | `PKG_VERSION:=201`, `PKG_RELEASE:=2` | `package/luci-app-owrt-remote/Makefile` |
| Ревизия Hub | `HUB_PACKAGE_RELEASE = 2` | `vps/owrt-remote-hub.py` |
| Подписанный sequence | `2010002` | `vps/hub-release-sequence` |
| Манифест роутера | `version 201`, `release 2` | `router-update.manifest` |

`scripts/check-security-publication.py` требует `sequence >= version*10000+release`,
то есть не ниже `2010002`. Порядок версий закреплён тестом
`tests/test_release_numbering.py`: `(201, 2) > (130, 2)` и `(201, 2) > (201, 1)`,
поэтому установленная панель `130 2` принимает `201 2` как обновление, а откат
`201 2 → 201 1` по-прежнему запрещён.

Длина версии и ревизии ограничена шестью цифрами (`files/usr/lib/owrt-remote/panel-update.sh`),
для трёхзначной версии запас сохраняется.

## Что изменено в этой ревизии

- **Установщик VPS снова один:** `vps/install.sh` — единый вход (порты, режимы
  TLS, камуфляж), `vps/install-vps.sh` стал тонкой обёрткой для уже
  опубликованных команд. Единый `/etc/owrt-remote/hub.env` создаётся
  установщиком; `TLS_MODE=managed|sni-mux|external|none`, `XRAY_MODE=reuse`,
  префлайт занятых портов, автогенерация Reality-ключей, сниппет внешнего
  reverse-proxy.
- **Камуфляжный сайт** `camouflage/` возвращён и разворачивается установщиком в
  `/var/www/owrt-remote-status` для `sni-mux`.
- **Агентский установщик** `install-agent.sh` возвращён: `OWRT_HUB_TOKEN`,
  `OWRT_ROUTER_ID`, `OWRT_ROUTER_NAME`, `OWRT_HUB_URL`, UCI и генерация
  `/etc/owrt-remote/web.key`.
- **Автоматический переход с v125 снят.** `upgrade-agent.sh` больше не ходит в
  сеть: он объясняет разовую миграцию и выходит с кодом 2. Полная инструкция —
  [LEGACY-125-MIGRATION.md](LEGACY-125-MIGRATION.md).
- **Прошивочный прототип (ASU/owut) не входит в релиз:** серверной половины нет,
  агентский режим `firmware-control-worker` удалён —
  [FIRMWARE-NOT-IN-RELEASE.md](FIRMWARE-NOT-IN-RELEASE.md).
- Персональные Windows-пути в документации и тестах заменены нейтральными
  (`C:\Users\developer\…`); авторство кода и метаданные пакета сохранены.

## Что ещё не выполнено

- `router-update.manifest` пересобран, но `router-update.manifest.sig` остаётся от
  предыдущей ревизии: подпись выполняется вне дерева штатным ключом канала. До
  подписи `python scripts/router-update-manifest.py --check` падает на
  `InvalidSignature`, и обновление панели роутера по манифесту не пройдёт.
  Штатный якорь доверия `files/etc/owrt-remote/panel-update-public-key.pem` не
  подменяется.
- Релизы этой линии ещё не опубликованы: теги `v201`, `v201-r2` не создавались,
  установка идёт из ветки `main` после слияния.
- Прошивка через панель появится отдельным релизом вместе с серверной половиной.
