# -*- coding: utf-8 -*-
"""把 dist/ 里的成品 + SmsForwarder APK + 文档打成可分发的分享 zip。

前置：先跑 python tools/build_exe.py；APK 放在 release/SmsForwarder-3.5.0.apk。

产物：release/SmsForwarder-PC-v<版本>-win64.zip
"""
import hashlib
import os
import shutil
import sys
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VERSION = "1.4.0"
PKG = f"SmsForwarder-PC-v{VERSION}-win64"
DIST = os.path.join(ROOT, "dist", "SmsReceiver")
STAGE_ROOT = os.path.join(ROOT, "release", "_stage")
STAGE = os.path.join(STAGE_ROOT, PKG)
OUT = os.path.join(ROOT, "release", PKG + ".zip")
APK = os.path.join(ROOT, "release", "SmsForwarder-3.5.0.apk")

BATS = ["启动.bat", "调试启动.bat", "放行防火墙.bat", "设置开机自启.bat", "网络自检.bat"]

QUICKSTART = """\
手机短信接收器 v%s · 三步跑起来
============================================================

1) 解压到任意文件夹（路径里有中文也没关系，能跑）。
2) 双击「放行防火墙.bat」，UAC 弹窗点【是】。  ← 不做这步手机连不上
3) 双击「启动.bat」，会弹出接收器窗口；点右上角齿轮 ⚙，
   复制「手机端要填的接收地址」（形如 http://192.168.1.10:8765/api/sms?k=xxxx）。

手机端：
   装 SmsForwarder（本目录已附带 SmsForwarder-3.5.0.apk），
   给短信 / 通知 / 后台自启动 / 忽略电池优化权限；
   发送通道 → 新建 Webhook → POST，地址粘贴上面复制的整条，
   请求头 Content-Type: application/json，
   请求体 {"from":"[from]","content":"[content]","timestamp":"[timestamp]"}；
   转发规则 → 新建「短信」→ 匹配全部 → 通道选它 → 打开总开关。

连不上？先跑「网络自检.bat」，它会逐项告诉你是防火墙、网卡还是网络类型的问题。
详细说明见「使用说明.md」；想改代码/自己打包见 README.md。
""" % VERSION


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main():
    if not os.path.exists(os.path.join(DIST, "SmsReceiver.exe")):
        raise SystemExit("找不到 dist/SmsReceiver/SmsReceiver.exe，先跑 tools/build_exe.py")
    if not os.path.exists(APK):
        raise SystemExit(f"找不到 {APK}")

    if os.path.exists(STAGE_ROOT):
        shutil.rmtree(STAGE_ROOT)
    os.makedirs(STAGE)

    # 1. 程序本体
    for name in os.listdir(DIST):
        src = os.path.join(DIST, name)
        dst = os.path.join(STAGE, name)
        if os.path.isdir(src):
            shutil.copytree(src, dst)
        else:
            shutil.copy2(src, dst)

    # 2. 启动脚本
    for bat in BATS:
        shutil.copy2(os.path.join(ROOT, bat), os.path.join(STAGE, bat))

    # 3. 手机端 APK + 截图 + 许可证
    shutil.copy2(APK, os.path.join(STAGE, os.path.basename(APK)))
    # 保留 README 里的相对路径 docs/images/*，解压后文档配图不会断
    shots = os.path.join(STAGE, "docs", "images")
    os.makedirs(shots)
    for name in ("smsf-channel.png", "smsf-rule.png", "smsf-rule-edit.png", "ui-screenshot.png"):
        shutil.copy2(os.path.join(ROOT, "docs", "images", name), os.path.join(shots, name))
    os.makedirs(os.path.join(STAGE, "third_party"))
    shutil.copy2(os.path.join(ROOT, "third_party", "SmsForwarder-LICENSE.txt"),
                 os.path.join(STAGE, "third_party", "SmsForwarder-LICENSE.txt"))
    shutil.copy2(os.path.join(ROOT, "LICENSE"), os.path.join(STAGE, "LICENSE"))

    # 4. 文档
    shutil.copy2(os.path.join(ROOT, "docs", "使用说明.md"), os.path.join(STAGE, "使用说明.md"))
    shutil.copy2(os.path.join(ROOT, "README.md"), os.path.join(STAGE, "README.md"))
    with open(os.path.join(STAGE, "快速开始.txt"), "w", encoding="utf-8-sig") as f:
        f.write(QUICKSTART)

    # 5. 打包（排除任何运行期残留）
    bad_names = {"config.json", "data", "build", "dist"}
    with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for base, _dirs, files in os.walk(STAGE):
            for name in files:
                if name in bad_names or name.endswith(".log"):
                    continue
                full = os.path.join(base, name)
                rel = os.path.relpath(full, STAGE_ROOT).replace(os.sep, "/")
                z.write(full, rel)

    # 6. 验收
    with zipfile.ZipFile(OUT) as z:
        names = z.namelist()
        tops = {n.split("/")[0] for n in names}
        backslash = sum(1 for n in names if "\\" in n)
        sensitive = [n for n in names if n.endswith(("config.json", ".log")) or "/data/" in n]
        exe_sha = hashlib.sha256(z.read(f"{PKG}/SmsReceiver.exe")).hexdigest()

    print(f"输出   : {OUT}  ({os.path.getsize(OUT) / 1048576:.1f} MB)")
    print(f"条目   : {len(names)}")
    print(f"顶层   : {sorted(tops)}")
    print(f"含反斜杠条目: {backslash}")
    print(f"敏感条目: {sensitive or '无'}")
    print(f"zip 内 exe SHA256 : {exe_sha}")
    print(f"源   exe SHA256   : {sha256(os.path.join(DIST, 'SmsReceiver.exe'))}")
    assert tops == {PKG}, "顶层目录不对"
    assert backslash == 0, "zip 内含反斜杠条目"
    assert not sensitive, "zip 内含配置/日志/数据"
    assert exe_sha == sha256(os.path.join(DIST, "SmsReceiver.exe")), "exe 与成品不一致"
    print("验收通过 ✔")
    return 0


if __name__ == "__main__":
    sys.exit(main())
