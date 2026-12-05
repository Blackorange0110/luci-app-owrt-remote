# OWRT Hub v130

> **Исторический документ.** Описывает релиз v130 апстрима
> `kzolotarev95/luci-app-owrt-remote` до переезда на самостоятельную линию
> `Blackorange0110/luci-app-owrt-remote`. Текущая нумерация этой линии — **201-2**,
> см. [RELEASE-v201-r2.md](RELEASE-v201-r2.md). Функциональность Reality, описанная
> ниже, входит в линию 201 без изменений.

Агент роутера получает транспорт VLESS Reality в дополнение к прежнему TLS. Reality использует публичный сертификат и парольный ключ без собственного сертификата; сообщение «none» в owrt-remote означает «поддерживает TLS или Reality». Прежние TLS-подключения, ключи и сетевые настройки сохраняются.

## Изменения

- VLESS Reality транспорт в owrt-remote: поля `reality_*` в UCI и `realitySettings` в клиенте Xray.
- Версия интерфейса и панели — v130, ревизия пакета — 1.
- Hub: версия v130, пин манифеста роутера обновлён под пересобранный router-update.manifest (25 файлов).
- Синхронизированы проверки версий и TLS-по-умолчанию.

## Установка и обновление

VPS:

```sh
curl -fsSL "https://raw.githubusercontent.com/kzolotarev95/luci-app-owrt-remote/main/vps/install-vps.sh?v=$(date +%s)" | sudo env RESET_LOGIN=0 sh
```

Роутер OpenWrt, в его SSH:

```sh
wget -O - "https://raw.githubusercontent.com/kzolotarev95/luci-app-owrt-remote/main/install.sh?v=$(date +%s)" | sh
```

Готовые пакеты IPK (OpenWrt 23.05/24.10) и APK (OpenWrt 25.12) публикуются в Releases вместе с подписанными компонентами Hub и контрольными суммами.

## Проверки

Локально подтверждены: пересобранный манифест (version 130 / release 1, 25 файлов), совпадение SHA256 манифеста с пином Hub, синхронизация версий (panel-version «130 1», PKG_VERSION 130, PKG_RELEASE 1, HUB_LOADED_VERSION v130) и тесты TLS-по-умолчанию. Полная проверка перехода 127-1→130-1 на WBR (current, heartbeat, reverse-SSH, LuCI, прежний TLS) и сценарий Reality выполняются отдельно перед публикацией.
