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
    icon_path = os.path.join(base_dir, 'inventory', 'static', 'images', 'bms_icon.ico')

    # Data folders to include in executable
    add_data = [
        f"{os.path.join(base_dir, 'inventory', 'templates')}{os.pathsep}inventory/templates",
        f"{os.path.join(base_dir, 'inventory', 'static')}{os.pathsep}inventory/static",
        f"{os.path.join(base_dir, 'inventory', 'migrations')}{os.pathsep}inventory/migrations",
        f"{os.path.join(base_dir, 'inventory', 'services')}{os.pathsep}inventory/services",
        f"{os.path.join(base_dir, 'db.sqlite3')}{os.pathsep}."
    ]

    pyinstaller_cmd = [
        sys.executable, "-m", "PyInstaller",
        "--name=VyaparSetu",
        "--noconfirm",
        "--onedir",
        "--windowed",
        f"--icon={icon_path}",
    ]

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
        "inventory",
        "inventory.apps",
        "inventory.services",
        "inventory.services.kyc",
        "inventory.services.audit",
        "cryptography",
        "cryptography.fernet",
        "reportlab",
        "reportlab.platypus",
        "reportlab.graphics.barcode.code128",
        "openpyxl",
        "qrcode",
        "PIL",
        "paytmchecksum",
        "dj_database_url",
        "whitenoise",
        "isbms",
        "isbms.urls",
        "isbms.wsgi",
        "isbms.settings",
        "pywebview",
        "bottle",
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
