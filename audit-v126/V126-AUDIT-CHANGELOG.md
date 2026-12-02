# v126 — патч для разработчика: что меняется и как накладывать

Готовые артефакты (все в `audit-v126/`):

| Файл | Что это |
|------|---------|
| `v126-audit.patch` | unified diff (6 hunks), накладывается `patch` |
| `apply-v126-audit.py` | идемпотентный скрипт-патч, делает то же + py_compile + проверка SyntaxWarning |
| `owrt-remote-hub.ORIGINAL.py` | реконструированный оригинал (до правок), для сверки/диффа |
| `owrt-remote-hub.py` | уже пропатченная копия (результат применения) |

---

## Список изменений по пунктам

### п.1 — `signed_component()` реально сверяет подпись

- Добавлена функция `_installed_release_manifest()`: читает `STATE_DIR/hub-release.json` +
  `hub-release.sig` + `APP_DIR/update-public-key.pem` и возвращает `signed_release_module().verify(...)`
  (тот же верификатор, что и у обновления панели). Если пары нет — `ValueError("Подписанный манифест не установлен")`.
- `signed_component(name)` теперь читает файл `APP_DIR/(name+'.py')`, берёт ожидаемый sha256 из
  `manifest['files'][name + '.py']['sha256']` и сверяет с `hashlib.sha256(data)`. При несовпадении —
  `ValueError('Компонент ... не совпадает с подписанным манифестом')`.
- **Важно:** ключи манифеста идут с суффиксом `.py` (в `hub_release.FILES` — `hub_import.py` и т.д.),
  а `name` приходит без суффикса. Без `+ '.py'` было бы `None.get('sha256')` → `AttributeError`.

### п.1a — сохранение манифеста при установке (`run_hub_update_worker`)

- В начале функции добавлены `prior_manifest = None`, `prior_signature = None`, `manifest_written = False`.
- После `hub_update_write(target, data, 0o755)` / `changed = True` — атомарная запись
  `STATE_DIR/hub-release.json` (манифест) и `hub-release.sig` (подпись) через существующий
  `hub_update_write(...)`; прежняя пара читается в `prior_manifest`/`prior_signature` до перезаписи.
- В ветке отката (`except Exception`) — если `manifest_written`, прежняя пара восстанавливается,
  а если её не было — оба файла удаляются.

### п.2 — `prepare_ssh_askpass()`: пароль не в env

- Пароль пишется в отдельный файл `askpass_dir/password` (0600), askpass читает его через
  `cat "$(dirname "$0")/password"`. Строка `env["OWRT_REMOTE_SSH_PASSWORD"] = password` удалена.
- Очистка в `finally` (`run_router_ssh_script`) не менялась — она удаляет все файлы каталога,
  включая `password`.

### п.3 — `ssh_exec_args()`: комментарий про host key

- Добавлен комментарий, что набор только для reverse-туннеля к `root@127.0.0.1`, и
  закомментированный `assert destination == "root@127.0.0.1"` как защита на будущее.

### п.4 — `SyntaxWarning: invalid escape sequence '\s'`

- Единственное проблемное место: в `normalizeRouterNotes(value).trim().replace(/\s+/g, ' ')`
  удвоен обратный слэш → `replace(/\\s+/g, ' ')`. Остальные `\s` в файле — в raw-строках, их не трогали.

---

## Как накладывать

**Способ 1 — patch (рекомендуется для ревью):**

```bash
cd /usr/lib/owrt-remote
cp owrt-remote-hub.py owrt-remote-hub.py.pre-v126-audit
patch -p0 < /path/to/v126-audit.patch
python3 -W error::SyntaxWarning -m py_compile owrt-remote-hub.py
systemctl restart owrt-remote
```

**Способ 2 — скрипт (идемпотентный, сам делает бэкап и проверку):**

```bash
python3 /path/to/apply-v126-audit.py /usr/lib/owrt-remote/owrt-remote-hub.py
```

Сначала можно прогнать в режиме просмотра: `python3 apply-v126-audit.py <path> --check`.

## Критично перед выкладкой на уже работающий сервер

`STATE_DIR/hub-release.json` + `hub-release.sig` на нём отсутствуют. После выкладки этого кода
`signed_component()` начнёт требовать манифест и упадёт с `ValueError("Подписанный манифест не установлен")`,
пока не сделать одно из:

1. скопировать `panel-update/release.json` → `STATE_DIR/hub-release.json` и
   `panel-update/release.sig` → `STATE_DIR/hub-release.sig`; **или**
2. прогнать штатное обновление релиза (теперь оно само сохраняет манифест в `STATE_DIR`).

Порядок применения: п.2 → п.4 → п.3 → п.1+1a с прогоном обновления на тестовом сервере
и проверкой, что `hub_import`/`hub_fleet_*` грузятся.
