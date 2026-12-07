<p align="center">
  <img src="vps/static/blackorangehub-mark.svg" width="92" height="92" alt="Знак BlackorangeHUB">
</p>

<h1 align="center">BlackorangeHUB</h1>

<p align="center">Центр управления OpenWrt на вашем VPS</p>

<p align="center">
  <a href="#быстрый-старт">Установка</a> ·
  <a href="#интерфейсы">Интерфейсы</a> ·
  <a href="#android">Android</a> ·
  <a href="https://github.com/Blackorange0110/luci-app-owrt-remote/releases">Релизы</a> ·
  <a href="#документация">Документация</a>
</p>

BlackorangeHUB объединяет роутеры OpenWrt в одной веб-панели. Агент
сам подключается к вашему VPS. Из Hub можно проверять состояние устройств
и открывать LuCI и SSH без проброса этих портов на роутере.

## Возможности

| Раздел | Что можно делать |
| --- | --- |
| **Дашборд** | Смотреть карту подключений, онлайн-статусы по heartbeat, доступность за сутки, состояние Xray и ресурсы VPS. |
| **Роутеры и группы** | Искать, группировать и упорядочивать устройства, открывать карточки моделей, добавлять заметки и фотографии. |
| **Удалённый доступ** | Открывать LuCI, Tachyon и SSH-терминалы через Hub. Запускать Wake-on-LAN для поддерживаемых устройств. |
| **Диагностика** | Проверять состояние агента и туннеля, смотреть результаты команд и управлять Xray через heartbeat. |
| **Обслуживание** | Обновлять Hub и панели роутеров с проверкой подписей, запускать выборочные обновления и перезапуски, экспортировать резервные копии. |
| **Управление доступом** | Настраивать пользователей, права и TOTP, просматривать активные сессии и уведомления. |

## Интерфейсы

Скриншоты сделаны на демонстрационных данных. Нажмите на изображение, чтобы открыть его в полном размере.

### Веб-панель Hub

[![Дашборд BlackorangeHUB с показателями и картой подключений](assets/screenshots/blackorangehub/hub.png)](assets/screenshots/blackorangehub/hub.png)

### Панель роутера OpenWrt

[![Панель OpenWrt со статусами агента и схемой подключения](assets/screenshots/blackorangehub/router.png)](assets/screenshots/blackorangehub/router.png)

### Приложение Android

Экраны версии `0.3.17-v201`, до переименования приложения в BOH.

<p align="center">
  <a href="assets/screenshots/blackorangehub/android-dashboard.png"><img src="assets/screenshots/blackorangehub/android-dashboard.png" width="310" alt="Дашборд BlackorangeHUB на Android"></a>
  <a href="assets/screenshots/blackorangehub/android-routers.png"><img src="assets/screenshots/blackorangehub/android-routers.png" width="310" alt="Список и показатели роутеров в BlackorangeHUB на Android"></a>
</p>

## Быстрый старт

**1. Установите Hub на VPS.**

```sh
curl -fsSL "https://raw.githubusercontent.com/Blackorange0110/luci-app-owrt-remote/main/vps/install.sh" | sudo sh -s -- install
```

Для первой установки нажмите Enter, чтобы выбрать HTTPS на этом VPS. Укажите
домен панели или используйте публичный IP. Направьте DNS-записи домена на VPS
и откройте в firewall провайдера TCP 80 и 443 для панели и TCP 8445 для
роутеров. Мастер подставит стандартные порты. Для Reality выберите режим 2,
укажите два домена и откройте TCP 80 и 443.
Сохраните пароль пользователя `admin`. Конфигурация Hub хранится в `/etc/owrt-remote/hub.env`.
Для настройки транспорта см. [руководство по TLS и Reality](docs/V130-HUB-REALITY.md).

**2. Установите агент на OpenWrt.**

```sh
wget -O - "https://raw.githubusercontent.com/Blackorange0110/luci-app-owrt-remote/main/install.sh" | sh
```

Войдите в Hub, нажмите **Добавить роутер** и откройте **OpenWrt config** в
карточке. Выполните весь блок команд на роутере по SSH. В Hub нажмите
**Обновить Xray CFG**. На OpenWrt проверьте `owrt-remote doctor` и
`owrt-remote heartbeat`, затем откройте LuCI из карточки Hub для проверки туннеля.
Для действующей установки сначала сверяйте маршрут с
[руководством по обновлению](docs/OWRT-USER-UPGRADE-GUIDE.ru.md).

## Android

Нативное приложение **BOH** для Android 8.0+ подключается к вашему
HTTPS Hub. В приложении доступны дашборд, карта, группы и карточки роутеров,
уведомления, SSH-консоль, заметки и Wake-on-LAN. LuCI открывается во встроенном
браузере инструментов.

[Скачать Android APK 0.3.18-v201 (тестовая сборка)](android/apk/BOH-Android-0.3.18-v201-debug.apk?raw=true) ·
[Контрольные суммы](android/apk/SHA256SUMS) ·
[Возможности и сборка приложения](android/README.md)

![Фирменный знак, Android-иконка и экран запуска BlackorangeHUB](branding/preview.png)

## Документация

- [Обновление и откат панели роутера](docs/ROUTER_PANEL_UPDATE.md)
- [Пакеты для OpenWrt](docs/OPENWRT_PACKAGES.md)
- [TLS, SNI-MUX и Reality](docs/V130-HUB-REALITY.md)
- [Маршрут обновления старых установок v125](docs/LEGACY-125-MIGRATION.md)
- [Палитра, шрифты и генератор Brand Core](branding/README.md)

<details>
<summary>Структура проекта и источники обновлений</summary>

| Путь | Назначение |
| --- | --- |
| `vps/` | Hub, установщик и службы systemd |
| `files/`, `package/` | Агент, LuCI, панель и рецепт пакета OpenWrt |
| `android/` | Исходники Android, инструкции и архив APK |
| `scripts/`, `tests/` | Сборка, подпись, диагностика и регрессия |
| `router-update.manifest` | Подписанный инвентарь файлов панели роутера |

Подписанные сборки Hub публикуются в релизах этого репозитория.
Панель роутера проверяет подпись и хеши файлов из подписанного инвентаря.
Ссылки на прежние выпуски в архивной документации сохранены для истории
и миграции.

</details>

## Лицензия

[MIT](LICENSE). Авторство исходного проекта сохранено.
[Исторический README](UPSTREAM-README.md).
