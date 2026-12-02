# -*- coding: utf-8 -*-
"""手机短信接收器 · 网络自检

回答一个问题：手机现在到底能不能连到这台电脑？
尽量在没有手机的情况下，把与「有没有网线」有关的疑虑排除掉：
  1. 服务在不在跑、监听的是不是所有网卡
  2. 防火墙的三个配置文件是否都开着、8765 规则在哪个配置文件生效
  3. 本机所有网卡的 IPv4 地址，以及哪些地址上真能连上
  4. 当前网络被 Windows 判成「公用」还是「专用」（公用网络下即使放行也可能被拦）
  5. 给出手机端应填的完整地址
"""
import base64
import ctypes
import json
import os
import socket
import subprocess
import sys
import urllib.request

FROZEN = bool(getattr(sys, "frozen", False))
HERE = os.path.dirname(os.path.abspath(sys.executable if FROZEN else __file__))

try:
    _cp = ctypes.windll.kernel32.GetConsoleOutputCP()
except Exception:
    _cp = 936
_ENC = {65001: "utf-8"}.get(_cp, "gbk")


def say(msg=""):
    try:
        sys.stdout.buffer.write((str(msg) + "\r\n").encode(_ENC, "replace"))
        sys.stdout.buffer.flush()
    except Exception:
        print(msg)


def ok(cond):
    return "[OK]  " if cond else "[!!]  "


def _ps(script):
    b64 = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    r = subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-EncodedCommand", b64],
        capture_output=True,
    )
    return r.stdout.decode("utf-8", "replace").strip()


def load_cfg():
    try:
        with open(os.path.join(HERE, "config.json"), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def check_service(port):
    say("一、接收服务")
    http_ok = False
    try:
        with urllib.request.urlopen("http://127.0.0.1:%d/api/ping" % port, timeout=3) as r:
            http_ok = json.loads(r.read().decode()).get("ok") is True
    except Exception as e:
        say(ok(False) + "本机连不上服务：%s" % e)
        say("       请先双击 启动.bat 把程序打开。")
        return False
    say(ok(True) + "服务在跑（端口 %d 有响应）" % port)
    listening = listening_on_all(port)
    say(ok(listening) + ("监听地址是 0.0.0.0 → 有线/无线的所有网卡都在收（正确）"
                         if listening else
                         "没看到 0.0.0.0:%d 在监听，可能绑定了 127.0.0.1，手机连不上" % port))
    return http_ok and listening


def listening_on_all(port):
    """看 netstat 里有没有 0.0.0.0:port 或 [::]:port 的监听。"""
    try:
        r = subprocess.run(["netstat", "-ano", "-p", "TCP"], capture_output=True, timeout=15)
        text = r.stdout.decode("gbk", "replace")
    except Exception:
        return True
    for line in text.splitlines():
        parts = line.split()
        if len(parts) >= 4 and parts[3].upper() == "LISTENING":
            if parts[1].endswith(":%d" % port) and (
                    parts[1].startswith("0.0.0.0") or parts[1].startswith("[::]")):
                return True
    return False


def check_firewall(port):
    say()
    say("二、防火墙")
    out = _ps(
        "$p = Get-NetFirewallProfile | ForEach-Object { "
        "$_.Name + '=' + $_.Enabled }; Write-Output ($p -join ' ');"
        "$r = Get-NetFirewallRule -DisplayName '手机短信接收器' -ErrorAction SilentlyContinue;"
        "if ($r) { $r | ForEach-Object { $f = $_ | Get-NetFirewallPortFilter; "
        "'RULE enabled=' + $_.Enabled + ' action=' + $_.Action + ' profile=' + $_.Profile + "
        "' port=' + $f.LocalPort + ' proto=' + $f.Protocol } } else { 'NORULE' };"
        "$c = Get-NetConnectionProfile | ForEach-Object { $_.Name + '/' + $_.NetworkCategory };"
        "Write-Output ('NET ' + ($c -join ' | '));"
        "Get-NetIPAddress -AddressFamily IPv4 | Where-Object { $_.IPAddress -notlike '127.*' "
        "-and $_.IPAddress -notlike '169.254.*' } | ForEach-Object { "
        "'IP ' + $_.InterfaceAlias + ' ' + $_.IPAddress }"
    )
    all_on, has_rule, profiles = True, False, []
    for line in out.splitlines():
        line = line.strip()
        if line.startswith("Domain="):
            for part in line.split():
                k, v = part.split("=")
                if v.lower() != "true":
                    all_on = False
                    say(ok(False) + "%s 配置文件的防火墙是关闭状态" % k)
            if all_on:
                say(ok(True) + "系统防火墙三个配置文件均已启用")
        elif line.startswith("RULE"):
            has_rule = True
            say(ok("Any" in line or "Private" in line) + line)
        elif line == "NORULE":
            say(ok(False) + "没找到「手机短信接收器」放行规则，跑一下 放行防火墙.bat")
        elif line.startswith("NET "):
            for item in line[4:].split(" | "):
                if "/" in item:
                    name, cat = item.rsplit("/", 1)
                    profiles.append((name, cat))
                    if cat.lower() == "public":
                        say(ok(False) + "网络「%s」被 Windows 当成【公用网络】——"
                            "公用网络下入站可能被拦，见文末第 3 条" % name)
                    else:
                        say(ok(True) + "网络「%s」是【%s】" % (name, cat))
    if not has_rule:
        say(ok(False) + "没找到放行规则")
    return all_on, has_rule


def check_lan_ips(port):
    say()
    say("三、本机网卡地址（手机要能 ping 通其中一个）")
    ips = []
    for line in _ps(
        "Get-NetIPAddress -AddressFamily IPv4 | Where-Object { $_.IPAddress -notlike '127.*' "
        "-and $_.IPAddress -notlike '169.254.*' } | ForEach-Object { "
        "$_.InterfaceAlias + '|' + $_.IPAddress }"
    ).splitlines():
        if "|" in line:
            alias, ip = line.strip().split("|", 1)
            ips.append((alias, ip))
    reachable = []
    for alias, ip in ips:
        good = False
        try:
            socket.create_connection((ip, port), timeout=2).close()
            good = True
            reachable.append(ip)
        except Exception:
            pass
        kind = "有线网卡" if any(k in alias for k in ("以太", "Ethernet")) else "无线/虚拟网卡"
        say(ok(good) + "%-16s %-12s %s" % (ip, alias, kind))
    return ips, reachable


def main():
    cfg = load_cfg()
    port = int(cfg.get("port") or 8765)
    token = cfg.get("token") or ""
    say("=" * 60)
    say("  手机短信接收器 · 网络自检（端口 %d）" % port)
    say("=" * 60)
    say()
    running = check_service(port)
    all_on, has_rule = check_firewall(port)
    ips, reachable = check_lan_ips(port)

    say()
    say("=" * 60)
    if running and reachable:
        say("结论：电脑这边没问题。插网线不影响，同一个路由器下有线无线互通。")
        say()
        for ip in reachable:
            say("   手机端填：http://%s:%d/api/sms?k=%s" % (ip, port, token))
        say()
        say("  手机这边只剩两件事：① 连的是同一个 WiFi；")
        say("  ② 手机浏览器打开 http://%s:%d/api/ping 能看到 ok。" % (reachable[0], port))
    else:
        say("结论：电脑这边还没通，按上面标 [!!] 的条目处理后再跑一次本自检。")
    say("=" * 60)
    say()
    say("3 条常见误解：")
    say("  1) 电脑插网线、手机连 WiFi 完全没问题 —— 它们连的是同一个路由器，")
    say("     路由器会转发，跟「电脑有没有无线网卡」无关。")
    say("  2) 插网线后 IP 可能变（换路由器/路由器重启/DHCP 续租），")
    say("     变了就重新打开界面 ⚙ 看新地址，或给电脑设固定 IP。")
    say("  3) 手机上先做连通性测试：在手机浏览器打开  http://IP:端口/api/ping")
    say("     先不要用 SmsForwarder，浏览器能通才说明是路径没问题。")
    say()
    if sys.stdin and sys.stdin.isatty():
        try:
            input("  按回车键关闭窗口 ……")
        except (EOFError, KeyboardInterrupt):
            pass


if __name__ == "__main__":
    main()
