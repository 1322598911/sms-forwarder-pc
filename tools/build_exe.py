# -*- coding: utf-8 -*-
"""打包 exe（PyInstaller）。

产物：
    dist/SmsReceiver/SmsReceiver.exe        主程序（无控制台，双击即用）
    dist/SmsReceiver/SmsReceiverSetup.exe   配置工具（有控制台，bat 调用）

用法：
    python tools/build_exe.py
"""
import os
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP = os.path.join(ROOT, "app.py")
ICON = os.path.join(ROOT, "assets", "app.ico")

COMMON = [
    "--noconfirm", "--clean", "--log-level", "WARN",
    "--icon", ICON,
    # app.py 里是函数内 import，PyInstaller 扫不到，显式声明
    "--hidden-import", "tray",
    "--hidden-import", "single_instance",
    "--hidden-import", "syssetup",
    "--hidden-import", "netcheck",
    "--hidden-import", "selftest",
]


def build(name, extra):
    print(f"=== 打包 {name} ===")
    cmd = [sys.executable, "-m", "PyInstaller", *COMMON, "--name", name, *extra, APP]
    r = subprocess.run(cmd, cwd=ROOT)
    if r.returncode:
        raise SystemExit(f"{name} 打包失败，退出码 {r.returncode}")


def main():
    if not os.path.exists(ICON):
        subprocess.run([sys.executable, os.path.join(ROOT, "tools", "make_icon.py")], cwd=ROOT, check=True)

    build("SmsReceiver", [
        "--onedir", "--windowed",
        "--add-data", "static;static",
        "--add-data", "toast.ps1;.",
    ])
    build("SmsReceiverSetup", ["--onefile", "--console"])

    out_dir = os.path.join(ROOT, "dist", "SmsReceiver")
    setup_exe = os.path.join(ROOT, "dist", "SmsReceiverSetup.exe")
    if os.path.exists(setup_exe):
        shutil.copy2(setup_exe, os.path.join(out_dir, "SmsReceiverSetup.exe"))
        os.remove(setup_exe)

    print("\n完成：")
    for p in (os.path.join(out_dir, "SmsReceiver.exe"), os.path.join(out_dir, "SmsReceiverSetup.exe")):
        print(f"  {p}  {os.path.getsize(p) / 1048576:.1f} MB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
