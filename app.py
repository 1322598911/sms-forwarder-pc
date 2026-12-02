# -*- coding: utf-8 -*-
"""手机短信接收器 · 电脑端

纯 Python 标准库实现，无第三方依赖：
  * 局域网 HTTP 接收接口（手机端 App 转发过来）
  * SQLite 存储 + 网页界面
  * 自动识别验证码 -> 复制到 Windows 剪贴板
  * Windows 桌面通知 + 提示音

用法：
    python app.py               启动并自动打开界面
    python app.py --no-browser  只启动服务
    python app.py --port 9000   换端口
"""
import argparse
import ctypes
import json
import os
import re
import secrets
import socket
import sqlite3
import subprocess
import sys
import threading
import time
import traceback
import urllib.parse
import webbrowser
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

# 托盘模块（可选，纯 ctypes）
try:
    import tray as _tray_mod
    TRAY_AVAILABLE = True
except Exception:
    _tray_mod = None
    TRAY_AVAILABLE = False

# 单实例守卫（可选，纯 ctypes）
try:
    import single_instance as _si_mod
    SI_AVAILABLE = True
except Exception:
    _si_mod = None
    SI_AVAILABLE = False

GLOBAL_TRAY = None
LATEST_CODE = ""
SINGLE = None

APP_VERSION = "1.4.0"

# 打包成 exe 后：数据/配置跟着 exe 走（便携、可整个文件夹拷走），
# 静态资源在 PyInstaller 的临时解包目录里。
FROZEN = bool(getattr(sys, "frozen", False))
BASE = os.path.dirname(os.path.abspath(sys.executable if FROZEN else __file__))
RES = getattr(sys, "_MEIPASS", BASE)
DATA_DIR = os.path.join(BASE, "data")
DB_PATH = os.path.join(DATA_DIR, "sms.db")
CFG_PATH = os.path.join(BASE, "config.json")
LOG_PATH = os.path.join(DATA_DIR, "app.log")
HTML_PATH = os.path.join(RES, "static", "index.html")
TOAST_PS1 = os.path.join(RES, "toast.ps1")

DEFAULT_CFG = {"port": 8765, "token": "", "toast": True, "sound": True, "autocopy": True,
               "notify_calls": False}
CFG = {}


# --------------------------------------------------------------------------
# 基础工具
# --------------------------------------------------------------------------
def log(*args):
    msg = " ".join(str(a) for a in args)
    line = datetime.now().strftime("%H:%M:%S") + "  " + msg
    try:
        os.makedirs(DATA_DIR, exist_ok=True)
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(datetime.now().strftime("%Y-%m-%d ") + line + "\n")
    except Exception:
        pass
    if sys.stdout is not None:
        try:
            print(line, flush=True)
        except Exception:
            pass


def now_str():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def load_cfg():
    cfg = dict(DEFAULT_CFG)
    if os.path.exists(CFG_PATH):
        try:
            with open(CFG_PATH, "r", encoding="utf-8") as f:
                cfg.update({k: v for k, v in json.load(f).items() if k in DEFAULT_CFG})
        except Exception:
            pass
    if not cfg.get("token"):
        cfg["token"] = secrets.token_hex(4)
    save_cfg(cfg)
    return cfg


def save_cfg(cfg):
    try:
        with open(CFG_PATH, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
    except Exception as exc:
        log("保存配置失败:", exc)


def db():
    os.makedirs(DATA_DIR, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = db()
    conn.execute(
        """CREATE TABLE IF NOT EXISTS sms(
            id        INTEGER PRIMARY KEY AUTOINCREMENT,
            phone     TEXT NOT NULL DEFAULT '',
            content   TEXT NOT NULL DEFAULT '',
            code      TEXT NOT NULL DEFAULT '',
            sms_time  TEXT NOT NULL DEFAULT '',
            recv_time TEXT NOT NULL DEFAULT '',
            raw       TEXT NOT NULL DEFAULT '',
            source    TEXT NOT NULL DEFAULT '',
            ip        TEXT NOT NULL DEFAULT '',
            is_read   INTEGER NOT NULL DEFAULT 0
        )"""
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_sms_id ON sms(id DESC)")
    conn.commit()
    conn.close()


def lan_ips():
    ips = []
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.connect(("8.8.8.8", 80))
            ips.append(s.getsockname()[0])
        finally:
            s.close()
    except Exception:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ips.append(info[4][0])
    except Exception:
        pass
    out = []
    for ip in ips:
        if ip.startswith("127.") or ip.startswith("169.254.") or ip in out:
            continue
        out.append(ip)
    if not out:
        out = ["127.0.0.1"]
    return out


# --------------------------------------------------------------------------
# 剪贴板 / 通知 / 声音
# --------------------------------------------------------------------------
def set_clipboard(text):
    """把文本写入 Windows 剪贴板（纯 ctypes，不依赖 pywin32）。"""
    if os.name != "nt":
        return False
    try:
        CF_UNICODETEXT = 13
        GMEM_MOVEABLE = 0x0002
        u32 = ctypes.windll.user32
        k32 = ctypes.windll.kernel32
        k32.GlobalAlloc.argtypes = (ctypes.c_uint, ctypes.c_size_t)
        k32.GlobalAlloc.restype = ctypes.c_void_p
        k32.GlobalLock.argtypes = (ctypes.c_void_p,)
        k32.GlobalLock.restype = ctypes.c_void_p
        k32.GlobalUnlock.argtypes = (ctypes.c_void_p,)
        k32.GlobalUnlock.restype = ctypes.c_int
        u32.SetClipboardData.argtypes = (ctypes.c_uint, ctypes.c_void_p)
        u32.SetClipboardData.restype = ctypes.c_void_p
        if not u32.OpenClipboard(None):
            return False
        try:
            u32.EmptyClipboard()
            data = text.encode("utf-16-le") + b"\x00\x00"
            handle = k32.GlobalAlloc(GMEM_MOVEABLE, len(data))
            if not handle:
                return False
            ptr = k32.GlobalLock(handle)
            if not ptr:
                return False
            ctypes.memmove(ptr, data, len(data))
            k32.GlobalUnlock(handle)
            u32.SetClipboardData(CF_UNICODETEXT, handle)
            return True
        finally:
            u32.CloseClipboard()
    except Exception as exc:
        log("写剪贴板失败:", exc)
        return False


def play_sound():
    try:
        import winsound
        winsound.MessageBeep(winsound.MB_ICONASTERISK)
    except Exception:
        pass


def toast(title, text):
    """Windows 原生 toast 通知，失败就算了，不影响主流程。"""

    def _run():
        try:
            if not os.path.exists(TOAST_PS1):
                return
            body = (text or "").replace('"', "'")[:140]
            subprocess.Popen(
                [
                    "powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
                    "-WindowStyle", "Hidden", "-File", TOAST_PS1,
                    "-Title", title, "-Text", body,
                ],
                creationflags=0x08000000,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except Exception as exc:
            log("桌面通知失败:", exc)

    threading.Thread(target=_run, daemon=True).start()


# --------------------------------------------------------------------------
# 短信内容解析（兼容各种转发器，尽量不丢消息）
# --------------------------------------------------------------------------
PHONE_KEYS = (
    "from", "phone", "phone_number", "number", "sender", "address", "mobile",
    "src", "origin", "fromwho", "sender_number", "caller", "from_number",
)
CONTENT_KEYS = (
    "content", "msg", "message", "text", "body", "sms", "smsbody", "sms_body",
    "sms_content", "message_body", "sms_msg", "content_text", "desc",
)
TIME_KEYS = ("timestamp", "time", "date", "datetime", "ts", "sms_time", "sendtime", "smsdate")
# 这些是访问口令之类的控制参数，绝不能当成短信内容
AUTH_KEYS = ("k", "token", "key", "secret", "auth", "t", "sig", "sign", "pw", "pass")

RE_CODE_KW = re.compile(
    r"(验证码|校验码|动态码|动态密码|确认码|激活码|安全码|登录码|验证代码|"
    r"取件码|取货码|提货码|取餐码|开锁码|提取码|随机码|授权码|邀请码|兑换码|"
    r"服务密码|查询密码|支付密码|交易码|口令密码|"
    r"verification\s*code|verify\s*code|otp|passcode|auth\s*code|\bcode\b)",
    re.I,
)
RE_NUM = re.compile(r"(?<![\d.])(\d{4,8})(?![\d.])")
# 出现这些字样说明是账单/银行卡类短信，里面的数字多半是尾号或金额，不能当验证码
RE_MONEY = re.compile(
    r"(余额|尾号|账户|账号|卡号|金额|支出|收入|消费|转账|账单|还款|可用额度|"
    r"元|¥|￥|RMB)",
    re.I,
)


def extract_code(text):
    """从短信正文里挑出验证码，识别不到返回空串。"""
    if not text:
        return ""
    t = text.replace("\u3000", " ")
    for m in RE_CODE_KW.finditer(t):
        for seg in (t[m.end(): m.end() + 26], t[max(0, m.start() - 26): m.end()]):
            for n in RE_NUM.finditer(seg):
                v = n.group(1)
                if v[:4] in ("2019", "2020", "2021", "2022", "2023", "2024", "2025", "2026"):
                    continue
                return v
    # 没有「验证码」字样时，只在短文本里取唯一的 5~8 位数字；
    # 出现金额/尾号/卡号这类字样就不猜，避免把银行卡尾号当验证码复制走
    if len(t) <= 80 and not RE_MONEY.search(t):
        nums = [n.group(1) for n in RE_NUM.finditer(t)]
        nums = [n for n in nums if not n.startswith(("2019", "2020", "2021", "2022", "2023", "2024", "2025", "2026"))]
        if len(nums) == 1 and len(nums[0]) >= 5:
            return nums[0]
    return ""


def walk_pairs(obj, out, depth=0):
    if depth > 6:
        return
    if isinstance(obj, dict):
        for k, v in obj.items():
            if isinstance(v, (dict, list)):
                walk_pairs(v, out, depth + 1)
            elif v is not None:
                out.append((str(k).strip().lower(), str(v)))
    elif isinstance(obj, list):
        for v in obj[:50]:
            walk_pairs(v, out, depth + 1)


def looks_phone(v):
    s = re.sub(r"[\s\-()（）]", "", v or "")
    return bool(re.fullmatch(r"\+?\d{5,20}", s)) or bool(re.fullmatch(r"106\d{9,13}", s))


def pick(pairs, keys):
    for k, v in pairs:
        if k in keys and str(v).strip():
            return str(v).strip()
    return ""


def norm_phone(v):
    s = (v or "").strip()
    s = re.sub(r"^\+?86", "", s) if re.fullmatch(r"\+?86\d{11}", re.sub(r"[\s\-]", "", s)) else s
    return re.sub(r"[\s\-()（）]", "", s)[:32]


def norm_time(v):
    s = (v or "").strip()
    if not s:
        return ""
    if re.fullmatch(r"\d{10}", s):
        try:
            return datetime.fromtimestamp(int(s)).strftime("%Y-%m-%d %H:%M:%S")
        except Exception:
            return ""
    if re.fullmatch(r"\d{13}", s):
        try:
            return datetime.fromtimestamp(int(s) / 1000).strftime("%Y-%m-%d %H:%M:%S")
        except Exception:
            return ""
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}(:\d{2})?", s):
        return s.replace("T", " ")
    return ""


def fallback_extract(text):
    """拿不到结构化字段时的兜底：从原文里猜号码、其余当正文。"""
    s = (text or "").strip()
    s = re.sub(r"^\{+|\}+$", "", s).strip()
    phone = ""
    m = re.search(r"(?<!\d)(\+?86)?(1[3-9]\d{9})(?!\d)", s)
    if m:
        phone = m.group(2)
    else:
        m = re.search(r"(?<!\d)(106\d{9,13}|1008[0-9]|955\d{2}|9\d{4})(?!\d)", s)
        if m:
            phone = m.group(1)
    content = s
    if phone and phone in content:
        content = content.replace(phone, "", 1)
    content = re.sub(r'^\s*["\']?\s*(content|msg|message|text|body)\s*["\']?\s*[:=]\s*', "", content, flags=re.I)
    content = content.strip().strip('",{}[]')
    return phone, content or s


def parse_incoming(raw_body, ctype, query):
    """把任意格式的转发内容解析成 {phone, content, sms_time, raw}"""
    text = (raw_body or b"").decode("utf-8", "replace").lstrip("\ufeff").strip()
    pairs = []
    parsed_json = None
    if text[:1] in "{[":
        try:
            parsed_json = json.loads(text)
            walk_pairs(parsed_json, pairs)
        except Exception:
            parsed_json = None
    if parsed_json is None and ("form-urlencoded" in (ctype or "") or ("=" in text and "&" in text and len(text) < 4000)):
        try:
            pairs.extend((k.strip().lower(), v) for k, v in urllib.parse.parse_qsl(text, keep_blank_values=True))
        except Exception:
            pass
    pairs.extend((k.strip().lower(), (v[0] if v else "")) for k, v in query.items())
    pairs = [(k, v) for k, v in pairs if k not in AUTH_KEYS]

    phone = norm_phone(pick(pairs, PHONE_KEYS))
    content = pick(pairs, CONTENT_KEYS)
    sms_time = norm_time(pick(pairs, TIME_KEYS))

    if not phone:
        for k, v in pairs:
            if looks_phone(v):
                phone = norm_phone(v)
                break
    if not content:
        for k, v in pairs:
            v = str(v).strip()
            if not v or looks_phone(v) or norm_time(v):
                continue
            if len(v) >= 4:
                content = v
                break
    if (not content or content.startswith(("[", "{{"))) and text:
        fb_phone, fb_content = fallback_extract(text)
        phone = phone or fb_phone
        if len(fb_content) > len(content or ""):
            content = fb_content

    return {
        "phone": phone or "未知号码",
        "content": (content or "").strip()[:4000],
        "sms_time": sms_time or now_str(),
        "raw": text[:8000],
    }


# --------------------------------------------------------------------------
# 入库
# --------------------------------------------------------------------------
CALL_MARKERS = ("通话类型：", "通话类型:")


def is_call_event(content):
    """判断这条推送是不是「通话」规则来的（来电提醒/未接来电）。

    SmsForwarder 的通话模板固定带「通话类型：」这一行；正常短信不会出现。
    这类事件默认只入库、不弹窗不响铃，避免一来电话就弹一堆通知。
    """
    if not content:
        return False
    head = content[:200]
    return any(m in head for m in CALL_MARKERS)


def insert_sms(rec, source, ip):
    cutoff = datetime.fromtimestamp(time.time() - 60).strftime("%Y-%m-%d %H:%M:%S")
    conn = db()
    try:
        dup = conn.execute(
            "SELECT id FROM sms WHERE phone=? AND content=? AND recv_time>=? LIMIT 1",
            (rec["phone"], rec["content"], cutoff),
        ).fetchone()
        if dup:
            log("重复消息，已忽略:", rec["phone"])
            return None
        code = extract_code(rec["content"])
        cur = conn.execute(
            "INSERT INTO sms(phone,content,code,sms_time,recv_time,raw,source,ip,is_read)"
            " VALUES(?,?,?,?,?,?,?,?,0)",
            (rec["phone"], rec["content"], code, rec["sms_time"], now_str(),
             rec["raw"], source, ip),
        )
        conn.commit()
        return {"id": cur.lastrowid, "code": code}
    finally:
        conn.close()


def after_insert(rec, code):
    """新短信到达后的电脑端动作：复制验证码 / 提示音 / 通知 / 托盘提示更新。"""
    global LATEST_CODE
    if code:
        LATEST_CODE = code
        if GLOBAL_TRAY:
            tip = f"手机短信接收器 · 验证码 {code}"
            GLOBAL_TRAY.update_tip(tip)
    if code and CFG.get("autocopy", True):
        ok = set_clipboard(code)
        log("验证码", code, "已复制到剪贴板" if ok else "复制失败")
    if CFG.get("sound", True):
        threading.Thread(target=play_sound, daemon=True).start()
    if CFG.get("toast", True):
        head = "验证码 " + code if code else rec["phone"]
        toast(head, rec["content"][:120])


# --------------------------------------------------------------------------
# HTTP 服务
# --------------------------------------------------------------------------
class Handler(BaseHTTPRequestHandler):
    server_version = "SMSReceiver/" + APP_VERSION
    protocol_version = "HTTP/1.1"

    # ---------- 输出 ----------
    def _send(self, data, ctype, code=200):
        if isinstance(data, str):
            data = data.encode("utf-8")
        try:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Headers", "*")
            self.send_header("Access-Control-Allow-Methods", "GET,POST,OPTIONS")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def send_json(self, obj, code=200):
        self._send(json.dumps(obj, ensure_ascii=False), "application/json; charset=utf-8", code)

    # ---------- 输入 ----------
    def read_body(self):
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except Exception:
            n = 0
        n = max(0, min(n, 512 * 1024))
        return self.rfile.read(n) if n else b""

    def parse_query(self):
        qs = urllib.parse.urlsplit(self.path).query
        return urllib.parse.parse_qs(qs, keep_blank_values=True)

    def q1(self, q, key, default=""):
        v = q.get(key)
        return (v[0] if v else default) or default

    def authed(self, q):
        token = CFG.get("token") or ""
        if not token:
            return True
        got = self.q1(q, "k") or self.q1(q, "token") or (self.headers.get("X-Token") or "")
        return secrets.compare_digest(got.strip(), token)

    def client_ip(self):
        return self.client_address[0] if self.client_address else ""

    def log_message(self, fmt, *args):
        pass  # 自己的日志更清楚，屏蔽默认访问日志

    # ---------- 路由 ----------
    def do_OPTIONS(self):
        self.send_json({"ok": True})

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        try:
            self.route_get()
        except Exception:
            log("GET 出错:", traceback.format_exc())
            self.send_json({"ok": False, "error": "internal"}, 500)

    def do_POST(self):
        try:
            self.route_post()
        except Exception:
            log("POST 出错:", traceback.format_exc())
            self.send_json({"ok": False, "error": "internal"}, 500)

    def route_get(self):
        path = urllib.parse.urlsplit(self.path).path
        q = self.parse_query()

        if path in ("/", "/index.html", "/ui"):
            return self.serve_html()
        if path == "/favicon.ico":
            return self._send(b"", "image/x-icon", 204)
        if path == "/api/ping":
            return self.send_json({"ok": True, "app": "sms-receiver", "port": CFG.get("port")})
        if path == "/api/info":
            if not self.authed(q):
                return self.send_json({"ok": False, "error": "token"}, 401)
            ip = self.client_ip()
            urls = [f"http://{x}:{CFG['port']}/api/sms?k={CFG['token']}" for x in lan_ips()]
            return self.send_json({
                "ok": True, "port": CFG["port"], "token": CFG["token"],
                "ips": lan_ips(), "urls": urls, "client": ip,
                "toast": CFG.get("toast"), "sound": CFG.get("sound"),
                "autocopy": CFG.get("autocopy"),
                "notify_calls": CFG.get("notify_calls"),
                "local_url": f"http://127.0.0.1:{CFG['port']}/?k={CFG['token']}",
            })
        if path == "/api/list":
            if not self.authed(q):
                return self.send_json({"ok": False, "error": "token"}, 401)
            return self.api_list(q)
        if path == "/api/export":
            if not self.authed(q):
                return self.send_json({"ok": False, "error": "token"}, 401)
            return self.api_export(q)

        # 剩下的 GET 一律当作短信接收（有些转发器用 GET 传参）
        if not self.authed(q):
            return self.send_json({"ok": False, "error": "token"}, 401)
        self.handle_intake(b"")

    def route_post(self):
        path = urllib.parse.urlsplit(self.path).path
        q = self.parse_query()
        if not self.authed(q):
            return self.send_json({"ok": False, "error": "token"}, 401)

        body = self.read_body()
        if path in ("/api/read", "/api/delete", "/api/clear", "/api/config", "/api/copy"):
            return self.api_action(path, q, body)

        # 其余路径都当短信接收（/api/sms、/sms、/receive、/webhook ... 随便填）
        self.handle_intake(body)

    # ---------- 各接口 ----------
    def serve_html(self):
        try:
            with open(HTML_PATH, "r", encoding="utf-8") as f:
                html = f.read()
        except Exception:
            return self._send("<h1>界面文件缺失：static/index.html</h1>", "text/html; charset=utf-8", 500)
        self._send(html, "text/html; charset=utf-8")

    def handle_intake(self, body):
        ctype = self.headers.get("Content-Type") or ""
        rec = parse_incoming(body, ctype, self.parse_query())
        if not rec["content"]:
            return self.send_json({"ok": False, "error": "empty content"}, 400)
        res = insert_sms(rec, "phone", self.client_ip())
        if res is None:
            return self.send_json({"ok": True, "id": None, "duplicate": True})
        call_event = is_call_event(rec["content"])
        if call_event and not CFG.get("notify_calls", False):
            # 通话事件默认静默：只入库，不弹窗、不响铃、不抢剪贴板
            log(f"通话事件已入库（静默）[{rec['phone']}] {rec['content'][:40]}")
            return self.send_json({"ok": True, "id": res["id"], "code": res["code"], "silent": True})
        after_insert(rec, res["code"])
        log(f"收到短信 [{rec['phone']}] code={res['code'] or '-'} {rec['content'][:40]}")
        return self.send_json({"ok": True, "id": res["id"], "code": res["code"], "silent": False})

    def api_list(self, q):
        try:
            limit = max(1, min(int(self.q1(q, "limit", "200")), 1000))
        except Exception:
            limit = 200
        where, args = [], []
        flt = self.q1(q, "filter", "all")
        if flt == "unread":
            where.append("is_read=0")
        elif flt == "code":
            where.append("code<>''")
        kw = self.q1(q, "q").strip()
        if kw:
            where.append("(content LIKE ? OR phone LIKE ? OR code LIKE ?)")
            args += [f"%{kw}%"] * 3
        after = self.q1(q, "after")
        if after.isdigit():
            where.append("id > ?")
            args.append(int(after))
        sql = "SELECT id,phone,content,code,sms_time,recv_time,is_read FROM sms"
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " ORDER BY id DESC LIMIT ?"
        args.append(limit)
        conn = db()
        try:
            rows = [dict(r) for r in conn.execute(sql, args)]
            unread = conn.execute("SELECT COUNT(*) FROM sms WHERE is_read=0").fetchone()[0]
            total = conn.execute("SELECT COUNT(*) FROM sms").fetchone()[0]
            last = conn.execute(
                "SELECT code, content, recv_time FROM sms WHERE code<>'' ORDER BY id DESC LIMIT 1"
            ).fetchone()
        finally:
            conn.close()
        self.send_json({"ok": True, "items": rows, "unread": unread, "total": total,
                        "last_code": dict(last) if last else None})

    def api_export(self, q):
        fmt = self.q1(q, "fmt", "csv")
        conn = db()
        try:
            rows = [dict(r) for r in conn.execute(
                "SELECT id,phone,content,code,sms_time,recv_time,is_read FROM sms ORDER BY id DESC")]
        finally:
            conn.close()
        if fmt == "json":
            return self._send(json.dumps(rows, ensure_ascii=False, indent=2),
                              "application/json; charset=utf-8")
        lines = ["id,号码,验证码,短信时间,接收时间,内容"]
        for r in rows:
            c = (r["content"] or "").replace('"', '""').replace("\n", " ")
            lines.append(f'{r["id"]},{r["phone"]},{r["code"]},{r["sms_time"]},{r["recv_time"]},"{c}"')
        self._send("\ufeff" + "\r\n".join(lines), "text/csv; charset=utf-8")

    def api_action(self, path, q, body):
        try:
            payload = json.loads(body.decode("utf-8")) if body else {}
        except Exception:
            payload = {}
        conn = db()
        try:
            if path == "/api/read":
                if payload.get("all"):
                    conn.execute("UPDATE sms SET is_read=1 WHERE is_read=0")
                elif payload.get("id"):
                    conn.execute("UPDATE sms SET is_read=1 WHERE id=?", (int(payload["id"]),))
                conn.commit()
                return self.send_json({"ok": True})
            if path == "/api/delete":
                if payload.get("all"):
                    conn.execute("DELETE FROM sms")
                elif payload.get("id"):
                    conn.execute("DELETE FROM sms WHERE id=?", (int(payload["id"]),))
                conn.commit()
                return self.send_json({"ok": True})
            if path == "/api/clear":
                conn.execute("DELETE FROM sms")
                conn.commit()
                return self.send_json({"ok": True})
            if path == "/api/config":
                for key in ("toast", "sound", "autocopy", "notify_calls"):
                    if key in payload:
                        CFG[key] = bool(payload[key])
                save_cfg(CFG)
                return self.send_json({"ok": True, "cfg": {k: CFG.get(k) for k in ("toast", "sound", "autocopy", "notify_calls")}})
            if path == "/api/copy":
                ok = set_clipboard(str(payload.get("text", "")))
                return self.send_json({"ok": ok})
        finally:
            conn.close()
        self.send_json({"ok": False, "error": "unknown"}, 404)


# --------------------------------------------------------------------------
# 启动
# --------------------------------------------------------------------------
def pick_browser():
    cands = [
        os.path.expandvars(r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe"),
        os.path.expandvars(r"%ProgramFiles%\Microsoft\Edge\Application\msedge.exe"),
        os.path.expandvars(r"%ProgramFiles%\Google\Chrome\Application\chrome.exe"),
        os.path.expandvars(r"%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe"),
        os.path.expandvars(r"%LocalAppData%\Google\Chrome\Application\chrome.exe"),
    ]
    for c in cands:
        if os.path.exists(c):
            return c
    return ""


def focus_ui_window(title="手机短信接收器"):
    """把已打开的界面窗口（Edge/Chrome --app）切到前台。命中返回 True。

    只认浏览器窗口类 Chrome_WidgetWin_1：控制台窗口标题也叫这个，不能算界面。
    """
    if os.name != "nt":
        return False
    user32 = ctypes.windll.user32
    EnumProc = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_ssize_t)
    hits = []

    def _cb(hwnd, _lp):
        try:
            if not hwnd or not user32.IsWindowVisible(hwnd):
                return True
            n = user32.GetWindowTextLengthW(hwnd)
            if n <= 0:
                return True
            buf = ctypes.create_unicode_buffer(n + 1)
            user32.GetWindowTextW(hwnd, buf, n + 1)
            t = buf.value
            if t == title or t.startswith(title):
                cls = ctypes.create_unicode_buffer(64)
                user32.GetClassNameW(hwnd, cls, 64)
                if cls.value == "Chrome_WidgetWin_1":
                    hits.append(hwnd)
        except Exception:
            pass
        return True

    try:
        user32.EnumWindows(EnumProc(_cb), 0)
    except Exception:
        return False
    if not hits:
        return False
    hwnd = hits[0]
    try:
        user32.ShowWindow(hwnd, 9)   # SW_RESTORE
        user32.SetForegroundWindow(hwnd)
    except Exception:
        return False
    return True


def open_ui(url):
    if focus_ui_window():
        log("界面窗口已存在，切到前台")
        return
    exe = pick_browser()
    try:
        if exe:
            # --app 让界面无地址栏，看起来就是个独立小软件
            subprocess.Popen([exe, f"--app={url}", "--window-size=560,860"])
        else:
            webbrowser.open(url)
    except Exception:
        webbrowser.open(url)


def port_in_use(port):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.4)
        return s.connect_ex(("127.0.0.1", port)) == 0


def main():
    global CFG, GLOBAL_TRAY, SINGLE

    # 子命令：让同一个 exe 也能干配置类的小活（bat 直接调）
    #   手机短信接收器.exe firewall          放行防火墙（自动提权）
    #   手机短信接收器.exe autostart on|off  开机自启开关
    #   手机短信接收器.exe check             网络自检
    #   手机短信接收器.exe selftest          接口自测（需服务已在跑）
    sub = sys.argv[1].lower() if len(sys.argv) > 1 else ""
    if sub in ("firewall", "autostart", "check", "selftest"):
        if sub == "check":
            import netcheck
            netcheck.main()
        elif sub == "selftest":
            import selftest
            selftest.main()
        else:
            import syssetup
            syssetup.main()
        return

    ap = argparse.ArgumentParser(prog="app.py")
    ap.add_argument("--port", type=int, default=0)
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--no-tray", action="store_true", help="不挂托盘图标（调试用）")
    ap.add_argument("--force", action="store_true", help="跳过单实例检查，强行再起一份")
    ap.add_argument("--version", action="version", version="手机短信接收器 " + APP_VERSION)
    args = ap.parse_args()

    if os.name == "nt":
        try:
            ctypes.windll.kernel32.SetConsoleTitleW("手机短信接收器")
        except Exception:
            pass

    os.makedirs(DATA_DIR, exist_ok=True)
    CFG = load_cfg()
    if args.port:
        CFG["port"] = args.port
        save_cfg(CFG)

    # 单实例守卫：已有一份在跑就不再开第二份，改为唤醒已有窗口（v1.2）
    if os.name == "nt" and SI_AVAILABLE and not args.force:
        try:
            probe = _si_mod.SingleInstance()
            state = probe.acquire()
            if state == _si_mod.SingleInstance.RUNNING:
                log("检测到程序已在运行，不重复启动；已请求把界面切到前台")
                probe.request_open()
                probe.release()
                return
            if state == _si_mod.SingleInstance.FIRST:
                SINGLE = probe
            else:
                log("单实例检查不可用，继续启动:", probe.error)
                probe.release()
        except Exception as exc:
            log("单实例检查异常，继续启动:", exc)

    init_db()
    port = int(CFG["port"])
    url = f"http://127.0.0.1:{port}/?k={CFG['token']}"

    if port_in_use(port):
        log(f"端口 {port} 已被占用，直接打开已有界面")
        if not args.no_browser and os.name == "nt":
            open_ui(url)
        return

    srv = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    srv.daemon_threads = True

    log("=" * 52)
    log("手机短信接收器已启动")
    for ip in lan_ips():
        log(f"  手机端填这个地址:  http://{ip}:{port}/api/sms?k={CFG['token']}")
    log(f"  电脑本机界面:      {url}")
    log("=" * 52)

    if not args.no_browser and os.name == "nt":
        threading.Timer(0.8, lambda: open_ui(url)).start()

    # 托盘图标（v1.2 新增）
    tray_obj = None
    if os.name == "nt" and TRAY_AVAILABLE and _tray_mod and not args.no_tray:
        try:
            tray_obj = _tray_mod.Tray("手机短信接收器")

            def _on_tray_open():
                open_ui(url)

            def _on_tray_copy():
                if LATEST_CODE:
                    set_clipboard(LATEST_CODE)
                    log("托盘菜单：已复制验证码", LATEST_CODE)

            def _on_tray_quit():
                log("托盘菜单：退出")
                srv.shutdown()
                if tray_obj:
                    tray_obj.stop()

            tray_obj.start(on_open=_on_tray_open, on_copy=_on_tray_copy, on_quit=_on_tray_quit)
            GLOBAL_TRAY = tray_obj
            log("托盘功能已启用")
        except Exception as exc:
            log("托盘启动失败:", exc)
            tray_obj = None

    # 唤醒监听：第二份实例启动时把界面切到前台（v1.2 单实例配套）
    if SINGLE is not None:
        def _on_wake():
            log("收到唤醒请求，切出界面")
            open_ui(url)

        threading.Thread(target=SINGLE.watch, args=(_on_wake,), daemon=True,
                         name="sms-wake").start()

    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        log("已停止")
    finally:
        srv.server_close()
        if SINGLE:
            SINGLE.release()


if __name__ == "__main__":
    main()
