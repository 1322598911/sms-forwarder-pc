# -*- coding: utf-8 -*-
"""接口自测：对已经运行的服务逐条验证接收 / 解析 / 接口 / 通话静默。

用法：
    python selftest.py                     # 默认测 http://127.0.0.1:8765
    python selftest.py --base http://127.0.0.1:8877
    python selftest.py --token abcd1234    # 不读 config.json 时手动给口令

注意：会往目标库写入若干条测试短信，测完请在界面里「清空全部记录」。
"""
import argparse
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = "http://127.0.0.1:8765"
K = ""
ok = 0
fail = 0


def load_token():
    try:
        with open(os.path.join(HERE, "config.json"), encoding="utf-8") as f:
            return json.load(f).get("token", "")
    except Exception:
        return ""


def call(method, path, data=None, ctype="application/json", raw=None, token=True):
    url = BASE + path
    if token:
        url += ("&" if "?" in path else "?") + "k=" + K
    body = None
    if raw is not None:
        body = raw.encode("utf-8")
    elif data is not None:
        if ctype == "application/json":
            body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        else:
            body = urllib.parse.urlencode(data).encode("utf-8")
    req = urllib.request.Request(url, data=body, method=method)
    if body:
        req.add_header("Content-Type", ctype)
    try:
        with urllib.request.urlopen(req, timeout=8) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")
    except Exception as e:
        return 0, str(e)


def check(name, cond, detail=""):
    global ok, fail
    if cond:
        ok += 1
        print(f"  PASS  {name}")
    else:
        fail += 1
        print(f"  FAIL  {name}  {detail}")


def main():
    global BASE, K
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default=os.environ.get("SMS_BASE", BASE))
    ap.add_argument("--token", default="")
    args = ap.parse_args()
    BASE = args.base.rstrip("/")
    K = args.token or load_token()

    print(f"目标：{BASE}")

    print("--- 1. 连通性 / 口令 ---")
    s, t = call("GET", "/api/ping", token=False)
    check("ping 免口令", s == 200 and '"ok": true' in t, t)
    s, t = call("GET", "/api/list", token=False)
    check("无口令被拒 401", s == 401, str(s))

    print("--- 2. 各种格式的短信 ---")
    cases = [
        ("JSON (SmsForwarder 典型)",
         "POST", "/api/sms",
         dict(data={"from": "10698095588", "content": "【某某科技】您的验证码是 738291，5分钟内有效。", "timestamp": "1761390000"},
              ctype="application/json")),
        ("表单 POST",
         "POST", "/api/sms?x=1",
         dict(data={"from": "10086", "content": "【中国移动】您的动态密码为 8823 ，请勿告诉他人。"}, ctype="application/x-www-form-urlencoded")),
        ("GET 传参",
         "GET", "/api/sms?from=95588&content=" + urllib.parse.quote("【工商银行】您正在支付，验证码 452113，请核对。"),
         dict()),
        ("纯文本 POST",
         "POST", "/sms",
         dict(raw="【顺丰速运】取件码 6122，请到丰巢柜领取。")),
        ("嵌套 JSON",
         "POST", "/webhook",
         dict(data={"device": {"name": "phone"}, "data": {"number": "13800138000", "text": "您的登录验证码为: 9633"}})),
    ]
    ids = []
    for name, m, p, kw in cases:
        s, t = call(m, p, **kw)
        try:
            j = json.loads(t)
        except Exception:
            j = {}
        ids.append(j.get("id"))
        check(name, s == 200 and j.get("ok"), f"{s} {t}")
        print("        ->", t)

    print("--- 3. 去重 ---")
    s1, _ = call("POST", "/api/sms", data={"from": "10010", "content": "联通测试 验证码 111222"})
    s2, t2 = call("POST", "/api/sms", data={"from": "10010", "content": "联通测试 验证码 111222"})
    check("60 秒内重复被忽略", '"duplicate": true' in t2, t2)

    print("--- 4. 列表 / 搜索 / 筛选 ---")
    s, t = call("GET", "/api/list")
    j = json.loads(t)
    print(f"        items={len(j['items'])} unread={j['unread']} total={j['total']} last_code={j.get('last_code')}")
    check("列表有数据", len(j["items"]) >= 5, t[:200])
    codes = {it["id"]: it["code"] for it in j["items"]}
    print("        识别到的验证码:", codes)
    check("全部识别出验证码", all(codes.get(i) for i in ids if i), str(codes))

    s, t = call("GET", "/api/list?q=" + urllib.parse.quote("工商"))
    check("按内容搜索", s == 200 and "工商" in t, t[:200])
    s, t = call("GET", "/api/list?filter=code")
    j2 = json.loads(t)
    check("只看验证码", all(x["code"] for x in j2["items"]), t[:200])

    print("--- 5. 已读 / 删除 / 配置 ---")
    s, t = call("POST", "/api/read", data={"all": True})
    check("全部已读", s == 200, t)
    s, t = call("GET", "/api/list?filter=unread")
    check("未读为 0", json.loads(t)["unread"] == 0, t[:120])
    s, t = call("POST", "/api/config", data={"toast": False})
    check("改配置", s == 200 and '"toast": false' in t, t)
    call("POST", "/api/config", data={"toast": True})
    s, t = call("POST", "/api/delete", data={"id": ids[0]})
    check("删除单条", s == 200, t)

    print("--- 6. 导出 / 界面 ---")
    s, t = call("GET", "/api/export?fmt=csv")
    check("CSV 导出", s == 200 and "号码" in t, t[:120])
    s, t = call("GET", "/")
    check("界面 HTML", s == 200 and "手机短信" in t, str(s))
    s, t = call("GET", "/api/info")
    j = json.loads(t)
    check("info 返回接收地址", s == 200 and j["urls"], t[:200])
    print("        手机端地址:", j.get("urls"))

    print("--- 7. 托盘 / 单实例 ---")
    try:
        import single_instance as _si
        _m1 = _si.SingleInstance(mutex_name=r"Local\SmsReceiver_SelfTest_Mutex")
        check("单实例：首次 acquire 得到 first", _m1.acquire() == _si.SingleInstance.FIRST, _m1.state)
        _m2 = _si.SingleInstance(mutex_name=r"Local\SmsReceiver_SelfTest_Mutex")
        check("单实例：重复 acquire 识别为 running", _m2.acquire() == _si.SingleInstance.RUNNING, _m2.state)
        _m2.release()
        _m1.release()
        _m3 = _si.SingleInstance(mutex_name=r"Local\SmsReceiver_SelfTest_Mutex")
        check("单实例：释放后可重新获得 first", _m3.acquire() == _si.SingleInstance.FIRST, _m3.state)
        _m3.release()
        _m4 = _si.SingleInstance()
        check("单实例：主互斥量已被常驻服务持有", _m4.acquire() == _si.SingleInstance.RUNNING, _m4.state)
        _m4.release()
    except Exception as exc:
        check("单实例模块可用", False, str(exc))
    try:
        import tray as _tray
        check("托盘：Tray 类可用（纯 ctypes）", hasattr(_tray, "Tray"))
    except Exception as exc:
        check("托盘模块可用", False, str(exc))

    print("--- 8. 通话事件静默 ---")
    s, t = call("POST", "/api/sms", data={
        "from": "07636674026",
        "content": "07636674026\n通讯录名：未知号码\n通话类型：未接来电\n\nSubId：0",
        "timestamp": "1761900000",
    })
    check("通话事件返回 silent=true", s == 200 and '"silent": true' in t, t[:160])
    s, t = call("GET", "/api/info")
    check("info 暴露 notify_calls 开关", s == 200 and "notify_calls" in t, t[:160])
    try:
        import app as _app
        check("is_call_event 识别通话模板", _app.is_call_event("号码\n通讯录名：未知\n通话类型：来电提醒\n") is True)
        check("is_call_event 不误判普通短信", _app.is_call_event("【深度求索】验证码：144840") is False)
    except Exception as exc:
        check("app 模块可导入", False, str(exc))

    print(f"\n结果：PASS {ok} / FAIL {fail}")
    return 1 if fail else 0


if __name__ == "__main__":
    sys.exit(main())
