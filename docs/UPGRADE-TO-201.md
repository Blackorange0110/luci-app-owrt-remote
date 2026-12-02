# Переход действующих роутеров на 2.0.1-beta

Версия 2.0.1-beta (внутренний номер панели `201-1`) живёт в публичном репозитории
`Blackorange0110/luci-app-owrt-remote`. Действующие роутеры сейчас обновляются из
старого репозитория `kzolotarev95/luci-app-owrt-remote` и держат в
`/usr/lib/owrt-remote/panel-update.sh` старый список из 16 файлов. Поэтому прямой
прыжок на новый репозиторий невозможен — нужен один из двух путей ниже.

## Путь A — ручная миграция (рекомендуется, полный набор файлов)

На каждом роутере выполнить (через reverse-SSH / консоль):

```sh
curl -fsSL "https://raw.githubusercontent.com/Blackorange0110/luci-app-owrt-remote/main/upgrade-agent.sh" | sh
```

Что делает `upgrade-agent.sh`:

- сохраняет резервную копию в `/etc/owrt-remote/backup/pre-upgrade-<время>/`
  (файлы агента + `owrtremote.conf` + `web.key`);
- обновляет все 20 файлов агента на 2.0.1-beta (Reality-агент + подписанный
  каталог Xray + `panel-update.sh` с новым списком и новым источником);
- **не трогает** `/etc/config/owrtremote`, `web.key` и маркер `control/stopped`;
- готовит Xray, перезапускает сервис, шлёт heartbeat.

После этого роутер на новой версии, а его `panel-update.sh` уже указывает на
`Blackorange0110` — дальше обновляется через панель как обычно.

## Путь B — бридж-релиз (самообновление через панель, без входа на роутер)

Если входа на роутеры нет, а хочется, чтобы они переехали кнопкой «Проверить
обновление» в панели, публикуем **один** бридж-релиз в старый репозиторий
`kzolotarev95/luci-app-owrt-remote`:

1. Взять старый манифест `router-update.manifest` (16 строк-файлов) из старого
   репозитория.
2. Заменить в нём **только** строку файла `usr/lib/owrt-remote/panel-update.sh`
   на хеш НОВОГО `files/usr/lib/owrt-remote/panel-update.sh` (20-файловый список,
   источник `Blackorange0110`).
3. Поднять версию в шапке манифеста до `126` / `release 1`.
4. В `files/usr/lib/owrt-remote/panel-update.sh` старого репозитория положить
   новый файл.
5. Закоммитить. Роутеры на 125.4 увидят `126` → обновятся → их `panel-update.sh`
   станет новым (20 файлов, источник `Blackorange0110`).
6. После этого роутеры сами проверяют `Blackorange0110`, видят `201-1` и получают
   полный новый набор (включая Reality-агент и каталог Xray).

Бридж меняет только `panel-update.sh` — минимальный риск, остальные файлы не
трогаются до следующего обновления уже с нового репозитория.

## Проверка после миграции

```sh
owrt-remote status
cat /usr/share/owrt-remote/panel-version   # ожидается: 201 1
grep -c 'Blackorange0110' /usr/lib/owrt-remote/panel-update.sh   # ожидается: 2
owrt-remote heartbeat
```

## Откат

Восстановить файлы из `/etc/owrt-remote/backup/pre-upgrade-<время>/files/` и
перезапустить `/etc/init.d/owrt-remote`.
