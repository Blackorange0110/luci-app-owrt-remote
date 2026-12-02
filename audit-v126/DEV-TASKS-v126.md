# OWRT Hub v126 — задачи для разработчика (по результатам аудита)

Дата: 2026-12-01. Всё обезличено. Порядок — по приоритету.
Стиль правок: минимально инвазивный, каждый пункт можно применять отдельно.

---

## 0. Уже сделано на сервере (от вас не требуется)

Панель слушала `0.0.0.0:8088`, порт был открыт наружу — логин и session-cookie могли идти голым HTTP.
Исправлено на месте: bind `127.0.0.1` (systemd drop-in `bind.conf`), порты `8088` и `8443` закрыты в firewall.
Если пересоздаёте unit или переустанавливаете HTTPS через `enable-https.sh` — не забудьте снова поставить
`Environment=OWRT_REMOTE_BIND=127.0.0.1` и не открывать 8088/8443 наружу.

---

## 1. `signed_component()` — реальная проверка подписи загружаемых модулей

**Где:** `owrt-remote-hub.py`, функция `signed_component(name)` (ищется по `def signed_component`).

**Проблема:** функция называется «signed», но загружает файлы (`hub_import.py`, `hub_fleet_*.py`) через
`exec_module` без какой-либо проверки. Файлы верифицируются только в момент установки релиза
(`hub_release.verify_files`), а после этого при загрузке не сверяются — подмена файла (при наличии
root-доступа или баге обновления) исполняется молча.

**Текущий код:**
```python
def signed_component(name):
    import importlib.util
    if name not in {'hub_import','hub_fleet_migration','hub_fleet_api','hub_fleet_driver','hub_fleet_bootstrap'}:
        raise ValueError('Unknown signed component')
    path=APP_DIR/(name+'.py')
    spec=importlib.util.spec_from_file_location('owrt_'+name,path)
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module
```

**Предлагаемый код** (сверка sha256 файла с подписанным манифестом, сохранённым при установке):
```python
import hashlib

def _installed_release_manifest():
    """Подписанный манифест, сохранённый в момент установки релиза.
    Сохраняйте его в STATE_DIR при вызове hub_release.download()/verify_files().
    """
    import json
    manifest_path = STATE_DIR / "hub-release.json"   # см. п.1a ниже
    signature_path = STATE_DIR / "hub-release.sig"
    public_key = APP_DIR / "update-public-key.pem"
    if not (manifest_path.is_file() and signature_path.is_file() and public_key.is_file()):
        raise ValueError("Подписанный манифест не установлен")
    # hub_release.verify уже умеет проверять подпись и структуру манифеста:
    from hub_release import verify
    return verify(manifest_path.read_bytes(), signature_path.read_bytes(), public_key)

def signed_component(name):
    import importlib.util
    if name not in {'hub_import','hub_fleet_migration','hub_fleet_api','hub_fleet_driver','hub_fleet_bootstrap'}:
        raise ValueError('Unknown signed component')
    path = APP_DIR / (name + '.py')
    data = path.read_bytes()
    manifest = _installed_release_manifest()
    expected = manifest.get('files', {}).get(name, {}).get('sha256')
    if not expected or hashlib.sha256(data).hexdigest() != expected:
        raise ValueError(f'Компонент {name} не совпадает с подписанным манифестом')
    spec = importlib.util.spec_from_file_location('owrt_' + name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module
```

**1a. Сохранение манифеста при установке.** В точке, где вызывается `hub_release.download(...)`
(он возвращает `files, manifest, signature, info`), дописать атомарную запись:
```python
# files, manifest, signature, info = hub_release.download(...)
_write_atomic(STATE_DIR / "hub-release.json", manifest)
_write_atomic(STATE_DIR / "hub-release.sig", signature)
```
Если подписанный манифест не сохраняется при установке — как минимум замените `exec_module` на
проверку sha256 против констант, зашитых в `hub.py` рядом со списком разрешённых имён.

---

## 2. `prepare_ssh_askpass()` — не держать пароль SSH в переменной окружения

**Где:** `owrt-remote-hub.py`, функция `prepare_ssh_askpass(self, env, ssh_password)`.

**Проблема:** пароль кладётся в `env["OWRT_REMOTE_SSH_PASSWORD"]` и читается askpass-скриптом из
окружения. Значение видно в `/proc/<pid>/environ` любому процессу с тем же (root) UID на всё время
жизни SSH-вызова.

**Текущий код:**
```python
askpass_script.write_text(
    "#!/bin/sh\nprintf '%s\\n' \"$OWRT_REMOTE_SSH_PASSWORD\"\n",
    encoding="utf-8",
)
os.chmod(askpass_script, 0o700)
env["SSH_ASKPASS"] = str(askpass_script)
env["SSH_ASKPASS_REQUIRE"] = "force"
env["DISPLAY"] = env.get("DISPLAY") or "owrt-remote:0"
env["OWRT_REMOTE_SSH_PASSWORD"] = password
```

**Предлагаемый код** (пароль — только в отдельном 0600-файле рядом с askpass, не в env):
```python
pw_file = askpass_dir / "password"
pw_file.write_text(password, encoding="utf-8")
os.chmod(pw_file, 0o600)
askpass_script.write_text(
    "#!/bin/sh\ncat \"$(dirname \"$0\")/password\"\n",
    encoding="utf-8",
)
os.chmod(askpass_script, 0o700)
env["SSH_ASKPASS"] = str(askpass_script)
env["SSH_ASKPASS_REQUIRE"] = "force"
env["DISPLAY"] = env.get("DISPLAY") or "owrt-remote:0"
# env["OWRT_REMOTE_SSH_PASSWORD"] = password   # <-- удалить
```
`askpass_dir` уже удаляется в `finally` (через `shutil.rmtree(askpass_dir, ignore_errors=True)`),
поэтому файл с паролем живёт только на время вызова. Желательно также создавать каталог в tmpfs
(`/dev/shm` или `tempfile.TemporaryDirectory`) и выставлять `umask 077` на время записи.

---

## 3. `ssh_exec_args()` — задокументировать отключение проверки host key

**Где:** `owrt-remote-hub.py`, функция `ssh_exec_args(self, port, allow_password=False)`.

**Что:** `StrictHostKeyChecking=no` + `UserKnownHostsFile=/dev/null` + `GlobalKnownHostsFile=/dev/null`.
Для подключения к `root@127.0.0.1` через reverse-туннель это осознанно (loopback, host key меняется
при переустановке роутера). Риск MITM на loopback минимален.

**Действие:** ничего не менять, но добавить поясняющий комментарий и защиту от случайного
расширения на прямые подключения:
```python
def ssh_exec_args(self, port, allow_password=False):
    # Только reverse-туннель на 127.0.0.1: host key роутера меняется при переустановке,
    # поэтому проверка отключена. НЕ используйте этот набор для подключений к внешним хостам.
    ...
    # защита на будущее:
    # assert target_host == "127.0.0.1", "ssh_exec_args только для loopback reverse"
```

---

## 4. `SyntaxWarning: invalid escape sequence '\s'` при запуске

**Где:** `owrt-remote-hub.py`, JS-регулярки внутри обычных (не raw) Python-строк, встроенных в HTML.
Примеры (номера строк приблизительные, ищите по тексту):
```python
# строка вида:
const kb = memory.match(/(\d+)\s*\/\s*(\d+)\s*kB/i);
# и аналогичные с одиночным \s в не-raw строке:
.replace(/\s*°?\s*C$/i, '')
```
В Python обычная строка трактует `\s` как недопустимый escape → `SyntaxWarning` (сам `\s` при этом
молча превращается в `\s`, поведение JS не ломается, но предупреждение шумит при каждом запуске).

**Фикс:** удвоить обратный слэш в этих местах (`\s` → `\\s`), либо перевести весь HTML-литерал в
raw-строку. Локально найти все проблемные места:
```
grep -n '[^\\]\\s' owrt-remote-hub.py   # найти одиночный \s вне raw-строк
```
Осторожно: не трогайте `r'...'` / `rb'...'` строки (там `\s` корректен) и уже экранированные `\\s`.

---

## 5. Наблюдения (по желанию, не блокеры)

### 5.1 Второй `xray.service` с пустым конфигом
На сервере работает `xray.service` (`/usr/local/bin/xray run -config /usr/local/etc/xray/config.json`),
а `config.json` пустой (`{}`). К Hub это не относится — вероятно leftover. Если не используется:
```bash
systemctl disable --now xray.service
# убедиться, что Hub-reverse остался: systemctl is-active owrt-remote-xray
```

### 5.2 Удалённые записи роутеров в БД не вычищаются
После `delete` запись остаётся (`deleted_at != 0`, uuid очищены). Не баг, но можно добавить фоновую
очистку: периодически удалять строки с `deleted_at != 0` старше N дней + `VACUUM` (или
`PRAGMA wal_checkpoint`/`incremental_vacuum`), чтобы БД не росла бесконечно.

---

## Порядок применения (сводно)

1. Применить п.2 (`prepare_ssh_askpass`) — безопасно, локально, без внешних зависимостей.
2. Применить п.4 (`\s`) — косметика, чистит логи запуска.
3. Применить п.3 (комментарий) — документация.
4. Применить п.1 (`signed_component`) — требует сохранения манифеста при установке; делать вместе с
   п.1a, прогнать обновление релиза на тестовом сервере и убедиться, что модули грузятся.
5. Разобраться с п.5.1/5.2 по желанию.
