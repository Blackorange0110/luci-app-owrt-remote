# luci-app-owrt-remote — самостоятельная линия Blackorange0110 (v201)

Ветка `codex/v130-independent`. Здесь лежит линия **OWRT Hub v201**, перенесённая из
принятой работы PR #50. Репозиторий больше не зависит от апстрима
[kzolotarev95/luci-app-owrt-remote](https://github.com/kzolotarev95/luci-app-owrt-remote):
установка, самообновление панели, релизы и пакеты читают файлы из
`Blackorange0110/luci-app-owrt-remote`.

| Параметр | Значение |
|---|---|
| Версия панели | **v201** (`vps/owrt-remote-hub.py`, `appBannerVersion`) |
| Ревизия пакета роутера | `201 2` (`files/usr/share/owrt-remote/panel-version`) |
| Пакет OpenWrt | `PKG_VERSION:=201`, `PKG_RELEASE:=2` (`package/luci-app-owrt-remote/Makefile`) |
| Android | `0.3.15-v126` (`android/app/build.gradle`) |
| Лицензия | MIT, авторство апстрима сохранено — [LICENSE](LICENSE) |

Исторический апстримный README сохранён без изменений как
[UPSTREAM-README.md](UPSTREAM-README.md) — в нём остались ссылки на релизы апстрима,
это исторический документ, а не источник установки.

## Состав репозитория

| Слой | Где | Назначение |
|---|---|---|
| Агент и панель роутера | `files/` | 25 путей подписанного инвентаря: `usr/sbin/owrt-remote`, `usr/lib/owrt-remote/*`, LuCI, rpcd ACL, `panel-version` |
| Пакет OpenWrt | `package/luci-app-owrt-remote/` | Рецепт IPK/APK, зависимости, install/uninstall-хуки |
| VPS Hub | `vps/` | `owrt-remote-hub.py`, установщик `install.sh` (+ совместимый вход `install-vps.sh`, `enable-https.sh`, `uninstall-vps.sh`), systemd-юниты, статика |
| Android | `android/` | Приложение OWRT Hub и готовые APK в `android/apk/` |
| Сборка и релиз | `scripts/` | Сборка пакетов, инвентарь и подпись манифеста, релизные и диагностические скрипты |
| Тесты | `tests/` | Регрессия агента, Hub, пакетов, установки и CI |
| Документация | `docs/` | Установка, релизы, обновления, диагностика (часть файлов описывает исторические релизы апстрима) |
| Инвентарь обновления | `router-update.manifest`, `router-update.manifest.sig` | Подписанный список файлов и режимов для обновления панели роутера |
| Камуфляж | `camouflage/` | Статический сайт-прикрытие для `TLS_MODE=sni-mux`, разворачивается установщиком VPS |
| Установка/удаление | `install.sh`, `install-agent.sh`, `uninstall.sh`, `upgrade-agent.sh` | Установка агента, установка по токену Hub, удаление; `upgrade-agent.sh` теперь только объясняет разовую миграцию с v125 и отказывается работать |

## Независимость от апстрима

Рабочие (runtime) источники, которые читают файлы из этого репозитория:

- `install.sh` — `RAW_URL` (установка агента на роутер);
- `install-agent.sh` — `OWRT_INSTALL_BASE` (установка агента по токену панели);
- `files/usr/lib/owrt-remote/panel-update.sh` — `RAW` и `API` (самообновление панели по коммитам `main`);
- `vps/install.sh` — `RAW_BASE` (единственный установщик Hub: порты, режимы TLS, камуфляж);
- `vps/install-vps.sh` — совместимый вход для уже опубликованных команд, только
  передаёт управление `vps/install.sh` (своего кода установки не содержит);
- `vps/owrt-remote-hub.py` — `RAW_REPO_BASE` (команды установки в UI) и `RELEASE_SOURCE` (самообновление Hub через `releases/latest/download`);
- `vps/hub_release.py`, `vps/hub_legacy_bridge.py` — источник подписанных компонентов Hub;
- `scripts/openwrt_package.py`, `scripts/bridge-update-diagnostics.py`, `package/luci-app-owrt-remote/Makefile` — URL пакета, `URL:` и метаданные IPK/APK;
- `.github/workflows/openwrt-packages.yml` — GitHub API сборок и релизов;
- `android/.../NativeSettingsActivity.java` — ссылка «Исходный код на GitHub».

Сознательно оставлены ссылки на апстрим там, где объект физически существует только в
его истории:

- `scripts/run-fleet-ci.py` — закреплённый коммит с опубликованными v125-фикстурами (скачивание сверяется с SHA-256);
- `docs/LEGACY-125-MIGRATION.md` — разовая миграция `125 1/2/3` скриптом апстрима
  (`kzolotarev95/…@b8a35d9`, `upgrade-agent.sh`, SHA-256 в документе): локально
  подписанное дерево не поставляется, `upgrade-agent.sh` в этой ветке только
  отказывается и объясняет маршрут, без сетевых запросов;
- `LICENSE`, `PKG_MAINTAINER`, `Maintainer:` в метаданных пакета — атрибуция автора кода, а не источник загрузки;
- `UPSTREAM-README.md` и часть `docs/` — исторические релизные ссылки апстрима.

## Установка

Состояние ветки: релизы этого репозитория ещё не опубликованы, поэтому команды ниже
берут файлы из ветки `main` после её слияния, а APK — из `android/apk/`.

### VPS: Hub, Xray, firewall и HTTPS одной командой

```sh
curl -fsSL "https://raw.githubusercontent.com/Blackorange0110/luci-app-owrt-remote/main/vps/install.sh?v=$(date +%s)" | sudo sh -s -- install
```

Установщик один: `vps/install.sh`. Он спрашивает режим TLS
(`managed` / `sni-mux` / `external` / `none`), домен или IP панели и порты, до
записи конфигов проверяет занятость портов и складывает результат в единый
`/etc/owrt-remote/hub.env`. Прежняя команда через `vps/install-vps.sh` продолжает
работать: этот файл только передаёт управление `vps/install.sh`.

В конце установщик печатает логин и сгенерированный пароль:

```text
login:    admin
password: <случайный пароль из вывода установщика>
```

Если HTTPS не включился автоматически, установщик печатает готовую команду
`/opt/owrt-remote/enable-https.sh <домен> [домен-камуфляжа]`.

### Роутер OpenWrt: агент и панель

```sh
wget -O - "https://raw.githubusercontent.com/Blackorange0110/luci-app-owrt-remote/main/install.sh?v=$(date +%s)" | sh
```

Проверка на роутере:

```sh
owrt-remote doctor
owrt-remote status
```

### Android

Приложение для Android 8.0+: `android/apk/OWRT-Hub-Android-0.3.15-v126.apk`
(контрольные суммы — `android/apk/SHA256SUMS`). Пакет
`luci-app-owrt-remote_201-r2_openwrt-25.12_noarch.apk` — для роутера, не для телефона.

## Обновления и подпись

- Панель роутера обновляется по подписанному инвентарю: `router-update.manifest`
  перечисляет SHA-256, режим и путь каждого из 25 файлов, `router-update.manifest.sig`
  содержит подпись Ed25519.
- Доверенный якорь — `files/etc/owrt-remote/panel-update-public-key.pem`
  (SHA-256 `bd6259df2cc1ae12261ac4e8e43e2da9ee59800ab0a8d41445df95ee8902d91e`).
  Приватный ключ канала в репозитории не хранится: подпись выполняется вне дерева.
- Инвентарь пересобирается командой `python scripts/router-update-manifest.py`,
  проверяется командой `python scripts/router-update-manifest.py --check`.
  После изменения файлов роутера манифест нужно пересобрать и заново подписать
  релизным ключом — без подписи обновление панели не пройдёт.
- Hub обновляется из релизов этого репозитория (`releases/latest/download`) и
  сверяет подпись и хеши компонентов.

## Документация

- [docs/ROUTER_PANEL_UPDATE.md](docs/ROUTER_PANEL_UPDATE.md) — как устроено обновление панели роутера;
- [docs/OPENWRT_PACKAGES.md](docs/OPENWRT_PACKAGES.md) — пакеты OpenWrt и релизы;
- [docs/V130-HUB-REALITY.md](docs/V130-HUB-REALITY.md) — Reality/TLS-транспорт;
- [docs/V125-MIGRATION.md](docs/V125-MIGRATION.md) — переход с v125 (исторический маршрут);
- [docs/LEGACY-125-MIGRATION.md](docs/LEGACY-125-MIGRATION.md) — разовая миграция `125 1/2/3` и переход на апдейтер этой линии;
- [docs/RELEASE-v201-r2.md](docs/RELEASE-v201-r2.md) — релизная форма линии 201-2;
- [docs/FIRMWARE-NOT-IN-RELEASE.md](docs/FIRMWARE-NOT-IN-RELEASE.md) — почему прошивочного прототипа нет в релизе;
- [docs/OWRT-USER-UPGRADE-GUIDE.ru.md](docs/OWRT-USER-UPGRADE-GUIDE.ru.md) — руководство пользователя;
- [UPSTREAM-README.md](UPSTREAM-README.md) — апстримный README со старыми ссылками.

## Тесты

```sh
python -m unittest tests.test_router_panel_update tests.test_openwrt_package
python scripts/check-security-publication.py
```

CI: `.github/workflows/` (сборка пакетов, подписанный релиз Hub, проверка TLS-дефолтов,
сохранность установки). Часть скриптов в `scripts/` и часть `docs/` описывают
исторические релизы апстрима и оставлены как архив.
