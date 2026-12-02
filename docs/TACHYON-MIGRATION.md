# Переход парка с Podkop (sing-box) на Tachyon

Цель — заменить связку `podkop` + `sing-box` (+ опционально `dnsproxy`) на
[Tachyon](https://github.com/Dushnilin/tachyon) там, где на роутере не хватает
места в overlay. Tachyon использует нативное Rust-ядро `tachyon-core`
(~4.2 MiB RAM в простое) вместо тяжёлого бинаря `sing-box` (~86 МБ у сборки
1.13.21 aarch64), поэтому высвобождает десятки мегабайт overlay.

## Признак, что роутер под переход

- `df -h /` показывает overlay, заполненный на 80%+ (например, `68.0M / 56.2M used / 8.2M avail / 87%`);
- в `apk list --installed` присутствуют `podkop`, `sing-box`, `luci-app-podkop`;
- бинарь `sing-box` занимает десятки МБ (`du -sh /usr/bin/sing-box`).

Пилот: `my-router-nx62` (Netcore N60 Pro, `mediatek/filogic`) — переход выполнен
2026-11-30, проверен. Конфиг-результат: `deploy/nx62-pilot/tachyon-migrated.conf`.

## Требования

- OpenWrt 23.05 / 24.10 / 25.x (у нас 25.12.5);
- пакетный менеджер `apk` (или `opkg`);
- интернет на роутере на время установки (raw.githubusercontent.com / зеркала);
- RAM ≤ 256 МБ → установщик предложит `zram-swap`, активировать.

## Последовательность перехода (по фазам)

### Фаза 0 — подготовка на ПК

1. Убедиться в доступе к роутеру (headscale `100.64.0.x` или аварийный
   reverse-SSH через `base`). Ключ — `~/.ssh/codex_hystou_audit`, user `root`.
2. Завести каталог снимков `deploy/<имя-роутера>-pilot/`.

### Фаза 1 — снимок ДО (read-only)

Снять и сохранить в каталог снимков:

```sh
cat /etc/openwrt_release
df -h /
free
apk list --installed | grep -E 'podkop|sing-box|dnsproxy|tachyon'
uci export podkop > /tmp/podkop-before.conf
uci export dnsproxy > /tmp/dnsproxy-before.conf   # если dnsproxy установлен
du -sh /usr/bin/sing-box
```

`/tmp/podkop-before.conf` перекачать на ПК и положить в `deploy/<имя>-pilot/`.

### Фаза 2 — освободить место

На роутерах, где overlay заполнен (свободно < 15 МБ), перед установкой удалить
`sing-box` — это главный потребитель места:

```sh
apk del sing-box
df -h /
```

`podkop` при этом остаётся установлен (его конфиг и движок-скрипт не тронуты),
но прокси-ядро уже отсутствует — окно без туннеля держать минимальным, сразу
переходить к установке Tachyon.

**Нюанс зависимости (проверено на my-router):** у некоторых сборок podkop пакет
жёстко зависит от `sing-box` (`apk info -r sing-box` → `required by: podkop`),
тогда `apk del sing-box` блокируется (`World updated, but ... not removed due to:
sing-box: podkop luci-app-podkop`). В этом случае удалять связку вместе:
`apk del sing-box podkop luci-app-podkop luci-i18n-podkop-ru dnsproxy` (конфиг
podkop уже снят в Фазе 1). На пилотах (NX62/vit-new) зависимости не было.

### Фаза 3 — установка Tachyon

```sh
wget -O /tmp/tachyon-setup.sh https://raw.githubusercontent.com/Dushnilin/tachyon/main/install.sh && sh /tmp/tachyon-setup.sh -y
```

Если `raw.githubusercontent.com` режется на сети роутера — зеркала:

```sh
wget -O /tmp/tachyon-setup.sh https://cdn.jsdelivr.net/gh/Dushnilin/tachyon@main/install.sh && sh /tmp/tachyon-setup.sh -y
wget -O /tmp/tachyon-setup.sh https://gh-proxy.com/https://raw.githubusercontent.com/Dushnilin/tachyon/main/install.sh && sh /tmp/tachyon-setup.sh -y
```

Установщик транзакционный: бэкап в `/etc/tachyon/installer-backups/`, снимок
`apk-world`, при сбое — откат. На ≤256 МБ RAM предложит `zram-swap` — принять.

Проверить:

```sh
apk list --installed | grep tachyon
tachyon --version
```

Ожидается: `tachyon`, `luci-app-tachyon`, `tachyon-core` установлены.

### Фаза 4 — миграция конфига podkop → tachyon

Целевой файл `/etc/config/tachyon`. Схема секций (на основе
`deploy/nx62-pilot/tachyon-migrated.conf`):

| Podkop | Tachyon |
|:---|:---|
| `podkop.settings` | `config settings 'settings'` (+ `option engine 'tachyon-core'`, `config_path '/etc/tachyon-core/config.json'`) |
| `podkop.<S>.connection_type=exclusion` (`bank_direct`) | `config section 'sec_bank'` `option action 'bypass'` |
| `podkop.<S>.connection_type=proxy` + `proxy_config_type=urltest` | `config section 'sec_<S>'` `option action 'connection'` |
| `urltest_proxy_links` | `list selector_proxy_links` |
| `community_lists` | `list community_lists` |
| `user_domains_text` (строки/пробелы) | `list user_domains` (по одному на строку) |
| `user_subnets_text` | `list user_subnets` |
| `urltest_check_interval/tolerance/testing_url` | `config urltest` (`option section`, `option name`, `option check_interval`, `option tolerance`, `option testing_url`) |

Правила:

- **Порядок секций критичен.** Секция `bypass` (банки/гос) обязана идти ПЕРВОЙ,
  до секций `connection` (TH/main/YT). Правила проверяются сверху вниз, иначе
  банковский трафик перехватится туннелем.
- **Узкие секции — выше широких.** Если домен входит в несколько community-списков
  (например, YouTube есть и в `youtube`, и в `block`), то секция с узким списком
  (`sec_yt`, community `youtube`) должна стоять ВЫШЕ секции с широким списком
  (`sec_main`, community `block`). Иначе трафик перехватится широкой секцией раньше,
  чем дойдёт до узкой. Порядок по умолчанию: `sec_bank` → узкие секции (YT/TH) →
  `sec_main` (широкая). На vit-new и my-router-nx62 `sec_yt` поднята выше `sec_main`.
- Домены и подсети переносятся дословно из `uci show podkop`.
- DNS: `dns_type`, `dns_server`, `bootstrap_dns_server` из `podkop.settings`.
  На пилоте NX62 переведён на DoH (`dns_type 'doh'`, `dns_server
  'https://1.1.1.1/dns-query'`) — допускается и сохранение `udp` от podkop.

### Фаза 5 — применить и проверить

```sh
tachyon reload                 # пересборка /etc/tachyon-core/config.json из UCI и перезапуск ядра
tachyon get_tachyon_core_status   # статус ядра (running & enabled, dns_configured=1)
tachyon route_explain 192.168.1.50 sber.ru       # ожидается DIRECT (bypass)
tachyon route_explain 192.168.1.50 claude.ai     # ожидается PROXIED (через секцию)
```

**Важно:** применять правки `/etc/config/tachyon` командой `tachyon reload`
(полная пересборка `config.json` из UCI). `tachyon engine_reload` / `engine_apply`
лишь сигналят уже запущенному ядру и НЕ пересобирают `config.json` — после смены
порядка секций файл оставался старым (проверено на vit-new: mtime не менялся,
пока не выполнен `reload`).

Проверить интернет на клиенте LAN, банки без прокси, прокси-ресурсы через туннель.

### Фаза 6 — удалить podkop и dnsproxy

После подтверждения работы Tachyon:

```sh
apk del podkop luci-app-podkop luci-i18n-podkop-ru dnsproxy
killall -9 dnsproxy
df -h /
```

**Важно:** `apk del dnsproxy` удаляет пакет и init-скрипт, но НЕ убивает уже
запущенный процесс. Podkop запускает `dnsproxy --listen=127.0.0.42 --port=53`
(перехват DNS через nft), и этот процесс остаётся жить после удаления пакета,
занимая `127.0.0.42:53`. Из-за него `tachyon-core` падает при старте с
`inbounds[1]: direct: Address in use (os error 98)` — ядро не может забиндить
свой `dns-in` (`127.0.0.42:53`). Обязательно `killall -9 dnsproxy` и проверить,
что `127.0.0.42:53` освободился, затем `tachyon engine_reload`.

### Фаза 7 — снимок ПОСЛЕ и флешка

1. Сохранить `uci export tachyon` → `deploy/<имя>-pilot/tachyon-migrated.conf`.
2. Обновить `router-inventory.csv` на флешке: колонку версии движка пометить
   `tachyon <версия>` вместо `podkop <версия>`.
3. Обновить паспорт роутера в `Router_Backup/Router-Passports/`.
4. Пересобрать `SHA256-MANIFEST.txt` (`Refresh-Global-Manifest.ps1`).

## Откат

Конфиг podkop сохранён в `/tmp/podkop-before.conf` (и на ПК). Возврат:

```sh
apk add sing-box podkop luci-app-podkop
# вернуть /etc/config/podkop из бэкапа, затем:
/etc/init.d/podkop restart
```

Полный откат Tachyon: `install.sh --repair` или `uninstall.sh` (см. README проекта).

## Статус парка

| Роутер | Модель | Переход | Примечание |
|:---|:---|:---|:---|
| my-router-nx62 | Netcore N60 Pro | выполнен 2026-11-30 | пилот, tachyon 1.8.9 + core 0.6.9 |
| vit-new | Xiaomi Redmi AX6S | выполнен 2026-11-30 | overlay 87% → 39%, освобождено ~31 МБ |
| my-router | Cudy WBR3000UAX v1 | выполнен 2026-11-30 | overlay 93% → 56%; без bank_direct; YT выше main |
| paladin-router | Xiaomi AX3000T | выполнен 2026-11-30 | overlay 79% → 68%; zram-swap 116M; xray-cache 11M удалён |
| r2d2 | Xiaomi AX3000T | выполнен 2026-11-30 | overlay 77% → 91%; zram-swap 116M; bank_direct → sec_bank bypass; YT выше main |
| br-router | Xiaomi AX6S | выполнен 2026-11-30 | overlay 88% → 40% (38.7M free) |
| any-router | Xiaomi AX6S | выполнен 2026-11-30 | overlay 87% → 39% (39.0M free) |
| feelgood-2-mesh-1 | Xiaomi AX6S | выполнен 2026-11-30 | overlay 88% → 50%; bank 46+гос-доменов |
| stargaze | Cudy WBR3000UAX v1 | выполнен 2026-11-30 | overlay 85% → 41% |
| alex-pusking | Xiaomi AX6S | выполнен 2026-11-30 | overlay 85% → 48%; без bank_direct |
| sigma | Netcore N60 Pro | выполнен 2026-11-30 | overlay 82% → 38% |
| cosmos | netis NX31 | выполнен 2026-11-30 | overlay 81% → 37% |
| professor | netis NX31 | выполнен 2026-11-30 | overlay 81% → 37%; без bank_direct |
| opus | netis NX31 | выполнен 2026-11-30 | overlay 81% → 52%; без bank_direct |
| sigma1 | SNR-CPE-AX2 | выполнен 2026-11-30 | overlay 81% → 37% |
| feelgood | netis NX31 | выполнен 2026-11-30 | overlay 81% → 36%; bank 47+гос-доменов |
| sunshine | netis NX31 | выполнен 2026-11-30 | overlay 81% → 37% |
| sigma2 | SNR-CPE-AX2 | выполнен 2026-11-30 | overlay 81% → 37% |
| cupertino | SNR-CPE-AX2 | выполнен 2026-11-30 | overlay 81% → 36% |
| alien | Cudy WR3000S v1 | выполнен 2026-11-30 | overlay 7% → 53%; sing-box 42.4M удалён; zram 116M; без bank (main+YT) |
| n2-router | Xiaomi AX6S | выполнен 2026-11-30 | podkop-exp 0.8.23 + xray → tachyon; sec_bank→sec_yt→sec_main; overlay 81% → 72% |
