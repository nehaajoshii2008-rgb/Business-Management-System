#!/usr/bin/env python
"""
VyaparSetu Desktop Software PyInstaller Build Automator
Compiles Django project, SQLite DB, templates, static assets into VyaparSetu.exe
"""
import os
import sys
import subprocess
import shutil

def build_exe():
    print("==================================================")
    print("  Building VyaparSetu .exe  ")
    print("==================================================")

    base_dir = os.path.dirname(os.path.abspath(__file__))
    icon_path = os.path.join(base_dir, 'inventory', 'static', 'images', 'vyaparsetu_app.ico')

    # Data folders and offline demo files to include in executable
    add_data = [
        f"{os.path.join(base_dir, 'inventory', 'templates')}{os.pathsep}inventory/templates",
        f"{os.path.join(base_dir, 'inventory', 'static')}{os.pathsep}inventory/static",
        f"{os.path.join(base_dir, 'inventory', 'migrations')}{os.pathsep}inventory/migrations",
        f"{os.path.join(base_dir, 'inventory', 'services')}{os.pathsep}inventory/services",
        f"{os.path.join(base_dir, 'isbms')}{os.pathsep}isbms",
        f"{os.path.join(base_dir, 'db.sqlite3')}{os.pathsep}.",
    ]
    for demo_file in ('demo_stock_with_fantasia.csv', 'demo_barcodes_printable.pdf'):
        demo_path = os.path.join(base_dir, demo_file)
        if os.path.exists(demo_path):
            add_data.append(f"{demo_path}{os.pathsep}.")

    venv_site = os.path.join(base_dir, '.venv', 'Lib', 'site-packages')
    pyinstaller_cmd = [
        sys.executable, "-m", "PyInstaller",
        "--name=VyaparSetu",
        "--noconfirm",
        "--onedir",
        "--windowed",
        f"--icon={icon_path}",
    ]
    if os.path.isdir(venv_site):
        pyinstaller_cmd.extend(["--paths", venv_site])

    pyinstaller_cmd.extend(["--collect-all", "reportlab"])
    pyinstaller_cmd.extend(["--collect-all", "whitenoise"])

    for item in add_data:
        pyinstaller_cmd.extend(["--add-data", item])

    # Hidden imports for Django and dependencies
    hidden_imports = [
        "django",
        "django.core.management",
        "django.core.management.commands.migrate",
        "django.core.management.commands.collectstatic",
        "django.contrib.admin",
        "django.contrib.auth",
        "django.contrib.contenttypes",
        "django.contrib.sessions",
        "django.contrib.messages",
        "django.contrib.staticfiles",
        "django.template.context_processors",
        "inventory",
        "inventory.apps",
        "inventory.models",
        "inventory.views",
        "inventory.urls",
        "inventory.services",
        "inventory.services.kyc",
        "inventory.services.audit",
        "cryptography",
        "cryptography.fernet",
        "reportlab",
        "reportlab.platypus",
        "reportlab.graphics.barcode",
        "reportlab.graphics.barcode.code128",
        "reportlab.graphics.barcode.common",
        "openpyxl",
        "qrcode",
        "PIL",
        "paytmchecksum",
        "dj_database_url",
        "whitenoise",
        "whitenoise.middleware",
        "whitenoise.storage",
        "isbms",
        "isbms.urls",
        "isbms.wsgi",
        "isbms.settings",
        "webview",
    ]

    for item in hidden_imports:
        pyinstaller_cmd.extend(["--hidden-import", item])

    pyinstaller_cmd.append("main_desktop.py")

    print(f"[Build Engine] Executing PyInstaller command:\n{' '.join(pyinstaller_cmd)}\n")
    res = subprocess.run(pyinstaller_cmd, cwd=base_dir)

    if res.returncode == 0:
        print("\n==================================================")
        print(" SUCCESS! Software Built Executable Located At:")
        print(f" {os.path.join(base_dir, 'dist', 'VyaparSetu', 'VyaparSetu.exe')}")
        print("==================================================\n")
    else:
        print("\n[Build Error] PyInstaller compilation failed.")

if __name__ == '__main__':
    build_exe()
