#!/usr/bin/env python3
"""Идемпотентный патч owrt-remote-hub.py по аудиту v126.

Применяет правки из DEV-TASKS-v126.md (п.1, 1a, 2, 3, 4) к серверному
файлу owrt-remote-hub.py. Каждую правку применяет ровно один раз; повторный
запуск ничего не меняет (идемпотентность).

Использование:
    python3 apply-v126-audit.py [PATH] [--check]

  PATH      путь к owrt-remote-hub.py (по умолчанию /usr/lib/owrt-remote/owrt-remote-hub.py)
  --check   ничего не писать: показать unified diff, который будет применён
            (или сообщить, что файл уже пропатчен).

После записи файл проверяется: py_compile и отсутствие SyntaxWarning.
"""

import difflib
import pathlib
import subprocess
import sys

DEFAULT_PATH = "/usr/lib/owrt-remote/owrt-remote-hub.py"

# ---------------------------------------------------------------------------
# Правки. Каждая: (метка, маркер_уже_применено, старый_фрагмент, новый_фрагмент)
# Замена идёт по точному вхождению (str.replace с проверкой "ровно 1 вхождение").
# ---------------------------------------------------------------------------

# п.1: signed_component() + _installed_release_manifest()
OLD_SIGNED_COMPONENT = """\
def signed_component(name):
    import importlib.util
    if name not in {'hub_import','hub_fleet_migration','hub_fleet_api','hub_fleet_driver','hub_fleet_bootstrap'}:
        raise ValueError('Unknown signed component')
    path=APP_DIR/(name+'.py')
    spec=importlib.util.spec_from_file_location('owrt_'+name,path)
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module
"""

NEW_SIGNED_COMPONENT = """\
def _installed_release_manifest():
    \"\"\"Подписанный манифест релиза, сохранённый в момент установки.\"\"\"
    manifest_path = STATE_DIR / "hub-release.json"
    signature_path = STATE_DIR / "hub-release.sig"
    public_key = APP_DIR / "update-public-key.pem"
    if not (manifest_path.is_file() and signature_path.is_file() and public_key.is_file()):
        raise ValueError("Подписанный манифест не установлен")
    return signed_release_module().verify(
        manifest_path.read_bytes(), signature_path.read_bytes(), public_key)


def signed_component(name):
    \"\"\"Load only the root-installed components whose sha256 matches the signed release manifest.\"\"\"
    import importlib.util
    if name not in {'hub_import','hub_fleet_migration','hub_fleet_api','hub_fleet_driver','hub_fleet_bootstrap'}:
        raise ValueError('Unknown signed component')
    path = APP_DIR / (name + '.py')
    data = path.read_bytes()
    manifest = _installed_release_manifest()
    expected = manifest.get('files', {}).get(name + '.py', {}).get('sha256')
    if not expected or hashlib.sha256(data).hexdigest() != expected:
        raise ValueError(f'Компонент {name} не совпадает с подписанным манифестом')
    spec = importlib.util.spec_from_file_location('owrt_' + name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module
"""

# п.2: prepare_ssh_askpass() — пароль в файл, не в env
OLD_ASKPASS = """\
            askpass_script.write_text(
                "#!/bin/sh\\nprintf '%s\\\\n' \\"$OWRT_REMOTE_SSH_PASSWORD\\"\\n",
                encoding="utf-8",
            )
            os.chmod(askpass_script, 0o700)
            env["SSH_ASKPASS"] = str(askpass_script)
            env["SSH_ASKPASS_REQUIRE"] = "force"
            env["DISPLAY"] = env.get("DISPLAY") or "owrt-remote:0"
            env["OWRT_REMOTE_SSH_PASSWORD"] = password
"""

NEW_ASKPASS = """\
            pw_file = askpass_dir / "password"
            pw_file.write_text(password, encoding="utf-8")
            os.chmod(pw_file, 0o600)
            askpass_script.write_text(
                "#!/bin/sh\\ncat \\"$(dirname \\"$0\\")/password\\"\\n",
                encoding="utf-8",
            )
            os.chmod(askpass_script, 0o700)
            env["SSH_ASKPASS"] = str(askpass_script)
            env["SSH_ASKPASS_REQUIRE"] = "force"
            env["DISPLAY"] = env.get("DISPLAY") or "owrt-remote:0"
"""

# п.3: ssh_exec_args() — комментарий про отключение host key
OLD_SSH_EXEC = """\
    def ssh_exec_args(self, port, allow_password=False):
        env = os.environ.copy()
"""

NEW_SSH_EXEC = """\
    def ssh_exec_args(self, port, allow_password=False):
        # Только reverse-туннель к root@127.0.0.1: host key роутера меняется при
        # переустановке, поэтому проверка host key осознанно отключена. Не использовать
        # этот набор аргументов для подключений к внешним хостам.
        # assert destination == "root@127.0.0.1", "ssh_exec_args только для loopback reverse"
        env = os.environ.copy()
"""

# п.4: SyntaxWarning invalid escape sequence '\s'
OLD_SINGLE_BS = "normalizeRouterNotes(value).trim().replace(/\\s+/g, ' ')"
NEW_SINGLE_BS = "normalizeRouterNotes(value).trim().replace(/\\\\s+/g, ' ')"

# п.1a (объявление переменных): run_hub_update_worker()
OLD_WORKER_VARS = """\
        previous_mobile = None
        mobile_changed = False
        mobile_target = target.with_name('mobile_api.py')
"""

NEW_WORKER_VARS = """\
        previous_mobile = None
        mobile_changed = False
        prior_manifest = None
        prior_signature = None
        manifest_written = False
        mobile_target = target.with_name('mobile_api.py')
"""

# п.1a (сохранение манифеста): run_hub_update_worker()
OLD_WORKER_SAVE = """\
            hub_update_write(target, data, 0o755)
            changed = True
            report('restarting', 'Панель перезапускается; ожидается проверка новой сборки…')
"""

NEW_WORKER_SAVE = """\
            hub_update_write(target, data, 0o755)
            changed = True
            # Сохраняем подписанный манифест установленного релиза, чтобы signed_component()
            # сверял загружаемые модули с ним. Откат ниже восстанавливает прежнюю пару.
            release_manifest_path = STATE_DIR / 'hub-release.json'
            release_signature_path = STATE_DIR / 'hub-release.sig'
            if release_manifest_path.is_file():
                prior_manifest = release_manifest_path.read_bytes()
                prior_signature = release_signature_path.read_bytes() if release_signature_path.is_file() else None
            hub_update_write(release_manifest_path, manifest_bytes, 0o644)
            hub_update_write(release_signature_path, signature_bytes, 0o644)
            manifest_written = True
            report('restarting', 'Панель перезапускается; ожидается проверка новой сборки…')
"""

# п.1a (откат манифеста): run_hub_update_worker() -> except
OLD_WORKER_ROLLBACK = """\
                    if mobile_changed:
                        if previous_mobile is None:
                            mobile_target.unlink(missing_ok=True)
                        else:
                            hub_update_write(mobile_target, previous_mobile, 0o644)
                    subprocess.run(['systemctl', 'restart', 'owrt-remote'], check=True, capture_output=True, timeout=35)
"""

NEW_WORKER_ROLLBACK = """\
                    if mobile_changed:
                        if previous_mobile is None:
                            mobile_target.unlink(missing_ok=True)
                        else:
                            hub_update_write(mobile_target, previous_mobile, 0o644)
                    if manifest_written:
                        if prior_manifest is not None:
                            hub_update_write(STATE_DIR / 'hub-release.json', prior_manifest, 0o644)
                            if prior_signature is not None:
                                hub_update_write(STATE_DIR / 'hub-release.sig', prior_signature, 0o644)
                        else:
                            (STATE_DIR / 'hub-release.json').unlink(missing_ok=True)
                            (STATE_DIR / 'hub-release.sig').unlink(missing_ok=True)
                    subprocess.run(['systemctl', 'restart', 'owrt-remote'], check=True, capture_output=True, timeout=35)
"""

EDITS = [
    ("п.1  signed_component + _installed_release_manifest",
     "def _installed_release_manifest():", OLD_SIGNED_COMPONENT, NEW_SIGNED_COMPONENT),
    ("п.2  prepare_ssh_askpass (пароль в файл)",
     'pw_file = askpass_dir / "password"', OLD_ASKPASS, NEW_ASKPASS),
    ("п.3  ssh_exec_args (комментарий)",
     '# assert destination == "root@127.0.0.1"', OLD_SSH_EXEC, NEW_SSH_EXEC),
    ("п.4  SyntaxWarning '\\s'",
     r"replace(/\\s+/g, ' ').slice(0, 220)", OLD_SINGLE_BS, NEW_SINGLE_BS),
    ("п.1a run_hub_update_worker (переменные)",
     "prior_manifest = None", OLD_WORKER_VARS, NEW_WORKER_VARS),
    ("п.1a run_hub_update_worker (сохранение манифеста)",
     "release_manifest_path = STATE_DIR / 'hub-release.json'", OLD_WORKER_SAVE, NEW_WORKER_SAVE),
    ("п.1a run_hub_update_worker (откат)",
     "if manifest_written:", OLD_WORKER_ROLLBACK, NEW_WORKER_ROLLBACK),
]


def apply_edits(text):
    """Возвращает (новый_текст, список_применённых_меток)."""
    applied = []
    for label, marker, old, new in EDITS:
        if marker in text:
            continue  # уже применено
        count = text.count(old)
        if count == 0:
            raise SystemExit("НЕ НАЙДЕН фрагмент для правки: " + label)
        if count != 1:
            raise SystemExit("Фрагмент встречается %d раз, ожидался 1: %s" % (count, label))
        text = text.replace(old, new, 1)
        applied.append(label)
    return text, applied


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    check_only = "--check" in sys.argv[1:]
    path = pathlib.Path(args[0]) if args else pathlib.Path(DEFAULT_PATH)

    text = path.read_text(encoding="utf-8")
    new_text, applied = apply_edits(text)

    if not applied:
        print("Файл уже содержит все правки v126: " + str(path))
        return 0

    if check_only:
        print("Будут применены правки:\n  " + "\n  ".join(applied))
        print("\n--- unified diff (a=текущий, b=после патча) ---")
        for line in difflib.unified_diff(
            text.splitlines(), new_text.splitlines(),
            fromfile=str(path), tofile=str(path) + ".patched", lineterm="",
        ):
            print(line)
        return 0

    backup = path.with_suffix(path.suffix + ".pre-v126-audit")
    if not backup.exists():
        backup.write_bytes(path.read_bytes())
        print("Бэкап создан: " + str(backup))

    path.write_text(new_text, encoding="utf-8")

    # Проверка компиляции без SyntaxWarning.
    proc = subprocess.run(
        [sys.executable, "-W", "error::SyntaxWarning", "-m", "py_compile", str(path)],
        capture_output=True, text=True,
    )
    if proc.returncode != 0:
        print("ОШИБКА после патча:\n" + (proc.stderr or proc.stdout))
        print("Откат на бэкап: " + str(backup))
        path.write_bytes(backup.read_bytes())
        return 1

    print("Патч применён (" + ", ".join(applied) + ").")
    print("py_compile + SyntaxWarning: OK.")
    print("Не забудьте: бэкап манифеста в STATE_DIR на уже работающем сервере (см. DEV-TASKS п.1a).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
