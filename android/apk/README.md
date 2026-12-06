# BlackorangeHUB для Android

[Скачать 0.3.16-v201 (debug APK)](BlackorangeHUB-Android-0.3.16-v201-debug.apk?raw=true) · [SHA-256](SHA256SUMS) · [Документация Android](../README.md)

Тестовая сборка с фирменным значком и экраном запуска BlackorangeHUB. Android 8.0+, пакет `ru.owrthub.app`. Укажите адрес своего HTTPS Hub после установки.

Сертификат debug-сборки отличается от сертификата архивной версии 0.3.15. Для проверки используйте отдельное устройство или чистый профиль Android. Обновление поверх APK с другим сертификатом Android отклоняет.

## Архив 0.3.15-v126

Предыдущая сборка: **OWRT-Hub-Android-0.3.15-v126.apk**, Android 8.0+.

[Скачать Android APK](https://github.com/kzolotarev95/luci-app-owrt-remote/releases/download/v126-r10/OWRT-Hub-Android-0.3.15-v126.apk) · [Изменения 0.3.15](../CHANGES-0.3.15.md) · [Выпуск v126](https://github.com/kzolotarev95/luci-app-owrt-remote/releases/tag/v126-r10)

Нативное приложение для своего HTTPS Hub v126. Установите поверх предыдущей
0.3.14: имя пакета, прежняя подпись и формат сохранённой сессии совместимы.
Сервер заранее не задан — укажите свой HTTPS-адрес и учётную запись Hub.

Сохранены дашборд, карта и история доступности, карточки и фотографии моделей,
управление Xray, построчная SSH-консоль, заметки, Wake-on-LAN, уведомления,
защита приложения и зашифрованное хранение сессии. Веб-интерфейсы устройств
открываются отдельным встроенным браузером инструментов.

APK Android и пакет APK для OpenWrt 25.12 — разные форматы. На телефон нужен
файл с именем `OWRT-Hub-Android-...apk`.

Это существующая тестовая линия с прежним локальным debug-ключом, не выпуск
Google Play. Ключ подписи в GitHub не публикуется. Контрольные суммы — в
[SHA256SUMS](SHA256SUMS); [0.3.14-v125](OWRT-Hub-Android-0.3.14-v125.apk)
сохраняется для отката.

```powershell
Get-FileHash .\OWRT-Hub-Android-0.3.15-v126.apk -Algorithm SHA256
```

Сборка, команды установки и ограничения — в [README Android](../README.md).
