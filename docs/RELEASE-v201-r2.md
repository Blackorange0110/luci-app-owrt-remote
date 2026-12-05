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

## Что ещё не выполнено

- `router-update.manifest` пересобран, но `router-update.manifest.sig` остаётся от
  предыдущей ревизии: подпись выполняется вне дерева штатным ключом канала. До
  подписи `python scripts/router-update-manifest.py --check` падает на
  `InvalidSignature`, и обновление панели роутера по манифесту не пройдёт.
  Штатный якорь доверия `files/etc/owrt-remote/panel-update-public-key.pem` не
  подменяется.
- Релизы этой линии ещё не опубликованы: теги `v201`, `v201-r2` не создавались,
  установка идёт из ветки `main` после слияния.
