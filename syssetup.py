# -*- coding: utf-8 -*-
"""手机短信接收器 · 系统设置（防火墙放行 / 开机自启）

bat 只负责用 ASCII 调起本脚本，所有中文与 Unicode 路径都由 Python 处理，
避免 cmd 代码页把中文路径弄坏。
"""
import base64
import ctypes
import json
import os
import subprocess
import sys

FROZEN = bool(getattr(sys, "frozen", False))
HERE = os.path.dirname(os.path.abspath(sys.executable if FROZEN else __file__))
RULE = "手机短信接收器"
LNK_NAME = "手机短信接收.lnk"
# 开机自启指向：打包后指向 exe 自己，源码版指向 启动.bat
LAUNCHER = sys.executable if FROZEN else os.path.join(HERE, "启动.bat")

try:
    _cp = ctypes.windll.kernel32.GetConsoleOutputCP()
except Exception:
    _cp = 936
_ENC = {65001: "utf-8"}.get(_cp, "gbk")


def say(msg=""):
    """按控制台真实代码页输出中文，避免乱码。"""
    try:
        sys.stdout.buffer.write((str(msg) + "\r\n").encode(_ENC, "replace"))
        sys.stdout.buffer.flush()
    except Exception:
        print(msg)


def is_admin():
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def relaunch_as_admin():
    """以管理员身份重新拉起自己（打包前后都适用）。"""
    if FROZEN:
        ctypes.windll.shell32.ShellExecuteW(
            None, "runas", sys.executable, " ".join(sys.argv[1:]), HERE, 1)
    else:
        argline = '"%s" %s' % (os.path.abspath(__file__), " ".join(sys.argv[1:]))
        ctypes.windll.shell32.ShellExecuteW(None, "runas", sys.executable, argline, HERE, 1)


def get_port():
    try:
        with open(os.path.join(HERE, "config.json"), encoding="utf-8") as f:
            return int(json.load(f).get("port") or 8765)
    except Exception:
        return 8765


# ---------------------------------------------------------------- 防火墙
def do_firewall():
    if not is_admin():
        say()
        say("  需要管理员权限，正在申请提权……请在弹窗里点【是】。")
        relaunch_as_admin()
        return
    port = get_port()
    say()
    say("  正在放行 TCP 端口 %d ……" % port)
    for args in (
        ["delete", "rule", "name=all", "protocol=TCP", "localport=%d" % port],
        ["delete", "rule", "name=%s" % RULE],
    ):
        subprocess.run(["netsh", "advfirewall", "firewall"] + args, capture_output=True)
    r = subprocess.run(
        ["netsh", "advfirewall", "firewall", "add", "rule", "name=%s" % RULE,
         "dir=in", "action=allow", "protocol=TCP", "localport=%d" % port, "profile=any"],
        capture_output=True,
    )
    if r.returncode == 0:
        say("  [OK] 已放行 TCP %d。" % port)
        say("       手机和电脑连同一个 WiFi 就能连上了。")
    else:
        say("  [X] 放行失败，错误信息：")
        say((r.stdout + r.stderr).decode("gbk", "replace"))
        say("  可以试着手动执行：netsh advfirewall firewall add rule ...")


# ---------------------------------------------------------------- 开机自启
def startup_dir():
    return os.path.join(os.environ["APPDATA"], r"Microsoft\Windows\Start Menu\Programs\Startup")


def lnk_path():
    return os.path.join(startup_dir(), LNK_NAME)


def _ps(script):
    """用 -EncodedCommand 传 PowerShell，彻底绕开代码页问题。"""
    b64 = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    return subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-EncodedCommand", b64],
        capture_output=True,
    )


def _q(path):
    return "'" + str(path).replace("'", "''") + "'"


def autostart_on():
    if not os.path.exists(LAUNCHER):
        say("  [X] 找不到 启动.bat，别把程序文件移散。")
        return False
    p = lnk_path()
    script = "\n".join([
        "$w = New-Object -ComObject WScript.Shell",
        "$s = $w.CreateShortcut(%s)" % _q(p),
        "$s.TargetPath = %s" % _q(LAUNCHER),
        "$s.WorkingDirectory = %s" % _q(HERE),
        "$s.WindowStyle = 7",
        "$s.Description = %s" % _q("开机自动启动手机短信接收器"),
        "$s.Save()",
    ])
    r = _ps(script)
    if not os.path.exists(p):
        say("  [X] 创建快捷方式失败：")
        say(r.stdout.decode("utf-8", "replace") + r.stderr.decode("utf-8", "replace"))
        return False
    chk = _ps("$w = New-Object -ComObject WScript.Shell\n"
              "$s = $w.CreateShortcut(%s)\nWrite-Output $s.TargetPath" % _q(p))
    target = chk.stdout.decode("utf-8", "replace").strip()
    say("  [OK] 已设置开机自启")
    say("       快捷方式：%s" % p)
    say("       指向的启动文件：%s" % (target or "(读取失败)"))
    if target and os.path.normcase(target) != os.path.normcase(LAUNCHER):
        say("  [!] 注意：指向的不是 启动.bat，请先运行本设置里的“取消”再重设。")
    return True


def autostart_off():
    p = lnk_path()
    if os.path.exists(p):
        try:
            os.remove(p)
            say("  [OK] 已取消开机自启")
        except Exception as e:
            say("  [X] 删除失败：%s" % e)
    else:
        say("  [--] 本来就没设置开机自启")


# ---------------------------------------------------------------- 入口
def hold():
    if sys.stdin and sys.stdin.isatty():
        try:
            say()
            input("  按回车键关闭窗口 ……")
        except (EOFError, KeyboardInterrupt):
            pass


def main():
    mode = (sys.argv[1] if len(sys.argv) > 1 else "").lower()
    if mode == "firewall":
        do_firewall()
        hold()
        return
    if mode == "autostart":
        choice = (sys.argv[2] if len(sys.argv) > 2 else "").lower()
        if choice in ("on", "1"):
            autostart_on()
            return
        if choice in ("off", "2"):
            autostart_off()
            return
        say()
        say("    手机短信接收器 · 开机自启设置")
        say("  ------------------------------------")
        say("    1 = 开机自动启动（推荐）")
        say("    2 = 取消开机自动启动")
        say()
        try:
            choice = input("  请输入 1 或 2 后回车：").strip()
        except (EOFError, KeyboardInterrupt):
            return
        say()
        if choice == "1":
            autostart_on()
        elif choice == "2":
            autostart_off()
        else:
            say("  没听懂，什么都没改。")
        return
    say("用法：python _setup.py firewall | autostart [on|off]")


if __name__ == "__main__":
    main()
