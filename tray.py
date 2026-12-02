# -*- coding: utf-8 -*-
"""手机短信接收器 · 系统托盘模块（纯 ctypes，零第三方依赖）

用 Shell_NotifyIconW 在任务栏右下角挂一个 ✉ 信封图标：
  * 单击/双击图标       -> 回调 on_open（重开界面）
  * 右键弹出菜单        -> 「打开界面 / 复制最新验证码 / 退出」
  * 退出时              -> NIM_DELETE 删除图标，WM_QUIT 结束消息循环
  * 收到新短信时        -> update_tip() 更新悬浮提示 / balloon() 弹气泡

图标在运行时由纯标准库生成 data\\tray.ico（32×32 蓝底白信封），
不依赖任何图片文件。单独测试：python tray.py
"""
import ctypes
import math
import os
import struct
import sys
import threading
import time
from ctypes import wintypes

BASE = os.path.dirname(os.path.abspath(sys.executable if getattr(sys, "frozen", False) else __file__))
DATA_DIR = os.path.join(BASE, "data")
ICO_PATH = os.path.join(DATA_DIR, "tray.ico")

# ---------------------------------------------------------------------------
# 常量
# ---------------------------------------------------------------------------
# Shell_NotifyIcon 动作
NIM_ADD = 0x00000000
NIM_MODIFY = 0x00000001
NIM_DELETE = 0x00000002

# NOTIFYICONDATA 标志位
NIF_MESSAGE = 0x00000001
NIF_ICON = 0x00000002
NIF_TIP = 0x00000004
NIF_INFO = 0x00000010

# 气泡图标
NIIF_NONE = 0x00000000
NIIF_INFO = 0x00000001
NIIF_WARNING = 0x00000002
NIIF_ERROR = 0x00000003

# 窗口消息
WM_USER = 0x0400
WM_NULL = 0x0000
WM_QUIT = 0x0012
WM_DESTROY = 0x0002
WM_COMMAND = 0x0111
WM_LBUTTONUP = 0x0202
WM_LBUTTONDBLCLK = 0x0203
WM_RBUTTONUP = 0x0205

# 菜单
MF_STRING = 0x00000000
MF_SEPARATOR = 0x00000800
TPM_RIGHTBUTTON = 0x0002
TPM_RIGHTALIGN = 0x0008
TPM_BOTTOMALIGN = 0x0020

# LoadImage
IMAGE_ICON = 1
LR_LOADFROMFILE = 0x0010
LR_DEFAULTSIZE = 0x0040

HWND_MESSAGE = -3

# 托盘回调消息（Shell 通过 PostMessage 发到隐藏窗口）
WM_TRAYICON = WM_USER + 20

# 菜单项命令 ID
CMD_OPEN = 1001
CMD_COPY = 1002
CMD_QUIT = 1003


def _log(*args):
    try:
        print(time.strftime("%H:%M:%S"), *args, flush=True)
    except Exception:
        pass


# ---------------------------------------------------------------------------
# 图标生成：32×32 蓝底白信封，纯标准库写出 .ico
# ---------------------------------------------------------------------------
_ICON_SIZE = 32
_ICON_BLUE = (0xE4, 0x6B, 0x2B)      # BGRA 顺序的 #2B6BE4
_ICON_WHITE = (0xFF, 0xFF, 0xFF)

# 信封轮廓线（起点, 终点坐标）
_ENVELOPE_SEGS = (
    (5, 9, 26, 9),     # 顶边
    (5, 22, 26, 22),   # 底边
    (5, 9, 5, 22),     # 左边
    (26, 9, 26, 22),   # 右边
    (5, 9, 15, 16),    # 上左 -> 中心（信封盖左折线）
    (26, 9, 15, 16),   # 上右 -> 中心（信封盖右折线）
)


def _seg_dist(px, py, ax, ay, bx, by):
    dx, dy = bx - ax, by - ay
    if dx == 0 and dy == 0:
        return math.hypot(px - ax, py - ay)
    t = ((px - ax) * dx + (py - ay) * dy) / float(dx * dx + dy * dy)
    t = max(0.0, min(1.0, t))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


def _is_envelope_px(x, y):
    """判断 32×32 网格里的 (x,y) 是否属于白色信封线（线宽约 2px）。"""
    for (ax, ay, bx, by) in _ENVELOPE_SEGS:
        if _seg_dist(x, y, ax, ay, bx, by) <= 1.2:
            return True
    return False


def make_icon_bytes():
    """生成 32×32 蓝底白信封的 ICO 文件字节串。"""
    size = _ICON_SIZE

    # BITMAPINFOHEADER：biHeight = 2*size（含底部的 AND mask）
    bih = struct.pack(
        "<IIIHHIIIIII",
        40, size, size * 2, 1, 32, 0, 0, 0, 0, 0, 0,
    )

    # XOR 像素：BMP 自底向上，逐行写出 BGRA
    xor = bytearray()
    for y in range(size - 1, -1, -1):
        for x in range(size):
            if _is_envelope_px(x, y):
                xor += bytes(_ICON_WHITE) + b"\xff"
            else:
                xor += bytes(_ICON_BLUE) + b"\xff"

    # AND mask：128 字节全 0 = 不透明
    and_mask = b"\x00" * (size * size // 8)

    bmp_data = bih + bytes(xor) + and_mask

    # ICONDIR(6) + ICONDIRENTRY(16) + bmp_data
    header = struct.pack("<HHH", 0, 1, 1)
    entry = struct.pack(
        "<BBBBHHII",
        size, size, 0, 0, 1, 32, len(bmp_data), 22,
    )
    return header + entry + bmp_data


def ensure_icon():
    """确保 data\\tray.ico 存在，返回路径；失败返回空串。"""
    try:
        if not os.path.exists(ICO_PATH):
            os.makedirs(DATA_DIR, exist_ok=True)
            with open(ICO_PATH, "wb") as f:
                f.write(make_icon_bytes())
        return ICO_PATH
    except Exception as exc:
        _log("生成托盘图标失败:", exc)
        return ""


# ---------------------------------------------------------------------------
# Windows 结构体与 API 原型（64 位）
# ---------------------------------------------------------------------------
class NOTIFYICONDATAW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("hWnd", wintypes.HWND),
        ("uID", wintypes.UINT),
        ("uFlags", wintypes.UINT),
        ("uCallbackMessage", wintypes.UINT),
        ("hIcon", wintypes.HICON),
        ("szTip", wintypes.WCHAR * 128),
        ("dwState", wintypes.DWORD),
        ("dwStateMask", wintypes.DWORD),
        ("szInfo", wintypes.WCHAR * 256),
        ("uTimeout", wintypes.UINT),
        ("szInfoTitle", wintypes.WCHAR * 64),
        ("dwInfoFlags", wintypes.DWORD),
        ("guidItem", wintypes.BYTE * 16),
        ("hBalloonIcon", wintypes.HICON),
    ]


WNDPROC = ctypes.WINFUNCTYPE(
    ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT,
    wintypes.WPARAM, wintypes.LPARAM,
)


class WNDCLASSW(ctypes.Structure):
    _fields_ = [
        ("style", wintypes.UINT),
        ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wintypes.HINSTANCE),
        ("hIcon", wintypes.HICON),
        ("hCursor", wintypes.HANDLE),
        ("hbrBackground", wintypes.HBRUSH),
        ("lpszMenuName", wintypes.LPCWSTR),
        ("lpszClassName", wintypes.LPCWSTR),
    ]


# ---------------------------------------------------------------------------
# Tray 类
# ---------------------------------------------------------------------------
class Tray:
    def __init__(self, title="手机短信接收器"):
        self._title = title
        self._tip = title
        self._on_open = None
        self._on_copy = None
        self._on_quit = None
        self._thread = None
        self._hwnd = None
        self._nid = None
        self._hinst = None
        self._hicon = None
        self._wndproc_cb = None
        self._lock = threading.Lock()
        self._started = False
        self._last_open = 0.0

    # ---------------- 对外接口 ----------------
    def start(self, on_open=None, on_copy=None, on_quit=None):
        """启动托盘（后台线程跑消息循环）。回调均在托盘线程内被调用。"""
        if self._started:
            return False
        self._on_open = on_open
        self._on_copy = on_copy
        self._on_quit = on_quit
        self._started = True
        self._thread = threading.Thread(target=self._run, name="sms-tray", daemon=True)
        self._thread.start()
        return True

    def update_tip(self, text):
        """更新悬浮提示文字（可在任意线程调用）。"""
        text = (text or self._title)[:126]
        with self._lock:
            self._tip = text
            if self._nid is not None:
                self._nid.szTip = text
                self._nid.uFlags = NIF_TIP
                self._shell().Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(self._nid))

    def balloon(self, title, text):
        """弹一条气泡通知，失败静默。"""
        if self._nid is None:
            return
        with self._lock:
            self._nid.szInfoTitle = (title or "")[:60]
            self._nid.szInfo = (text or "")[:250]
            self._nid.dwInfoFlags = NIIF_INFO
            self._nid.uFlags = NIF_INFO
            self._shell().Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(self._nid))

    def stop(self):
        """删除托盘图标并退出消息循环。幂等，可在任意线程调用。"""
        with self._lock:
            nid = self._nid
            self._nid = None
            hwnd = self._hwnd
        if nid is not None:
            try:
                self._shell().Shell_NotifyIconW(NIM_DELETE, ctypes.byref(nid))
            except Exception:
                pass
        if hwnd is not None:
            try:
                ctypes.windll.user32.PostMessageW(hwnd, WM_QUIT, 0, 0)
            except Exception:
                pass
        self._started = False

    # ---------------- 内部 ----------------
    @staticmethod
    def _shell():
        return ctypes.windll.shell32

    def _run(self):
        if os.name != "nt":
            _log("非 Windows 环境，托盘不可用")
            self._started = False
            return
        try:
            self._hicon, self._nid = self._init_icon_and_nid()
        except Exception as exc:
            _log("托盘初始化失败:", exc)
            self._started = False
            return

        user32 = ctypes.windll.user32
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))
        # 消息循环退出后清理
        self.stop()
        if self._hicon is not None:
            try:
                user32.DestroyIcon(self._hicon)
            except Exception:
                pass
            self._hicon = None

    def _init_icon_and_nid(self):
        user32 = ctypes.windll.user32
        shell32 = ctypes.windll.shell32
        k32 = ctypes.windll.kernel32

        # 生成/加载图标
        ico = ensure_icon()
        hicon = None
        if ico:
            user32.LoadImageW.argtypes = [
                wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT,
                ctypes.c_int, ctypes.c_int, wintypes.UINT,
            ]
            user32.LoadImageW.restype = wintypes.HANDLE
            hicon = user32.LoadImageW(
                None, ico, IMAGE_ICON, _ICON_SIZE, _ICON_SIZE, LR_LOADFROMFILE,
            )

        # hInstance（python 进程模块句柄）
        k32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
        k32.GetModuleHandleW.restype = wintypes.HMODULE
        hinst = k32.GetModuleHandleW(None)

        # 注册一个隐藏消息窗口类
        class_name = "SMSReceiverTray_" + str(os.getpid())
        self._wndproc_cb = WNDPROC(self._wnd_proc)

        wc = WNDCLASSW()
        wc.lpfnWndProc = self._wndproc_cb
        wc.hInstance = hinst
        wc.lpszClassName = class_name

        user32.RegisterClassW.argtypes = [ctypes.POINTER(WNDCLASSW)]
        user32.RegisterClassW.restype = ctypes.c_ushort
        atom = user32.RegisterClassW(ctypes.byref(wc))
        if not atom:
            raise OSError("RegisterClassW 失败")

        # 必须在 CreateWindowExW 之前设好 DefWindowProcW 原型——创建窗口时会
        # 同步派发 WM_NCCREATE/WM_CREATE，其 lparam 是指针（64 位大值），
        # 不设 argtypes 默认按 c_int 转换会 OverflowError。
        user32.DefWindowProcW.argtypes = [
            wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM,
        ]
        user32.DefWindowProcW.restype = ctypes.c_ssize_t

        user32.CreateWindowExW.argtypes = [
            wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
            ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
            wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID,
        ]
        user32.CreateWindowExW.restype = wintypes.HWND
        hwnd = user32.CreateWindowExW(
            0, class_name, self._title, 0, 0, 0, 0, 0,
            wintypes.HWND(HWND_MESSAGE), None, hinst, None,
        )
        if not hwnd:
            raise OSError("CreateWindowExW 失败")
        self._hwnd = hwnd
        self._hinst = hinst

        # 填充 NOTIFYICONDATAW 并 NIM_ADD
        nid = NOTIFYICONDATAW()
        nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
        nid.hWnd = hwnd
        nid.uID = 1
        nid.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP
        nid.uCallbackMessage = WM_TRAYICON
        nid.hIcon = hicon if hicon else None
        nid.szTip = self._tip

        shell32.Shell_NotifyIconW.argtypes = [
            wintypes.DWORD, ctypes.POINTER(NOTIFYICONDATAW),
        ]
        shell32.Shell_NotifyIconW.restype = wintypes.BOOL
        if not shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(nid)):
            raise OSError("Shell_NotifyIconW(NIM_ADD) 失败")

        _log("托盘图标已添加")
        return hicon, nid

    def _wnd_proc(self, hwnd, msg, wparam, lparam):
        if msg == WM_TRAYICON:
            ev = int(lparam)
            if ev == WM_LBUTTONUP or ev == WM_LBUTTONDBLCLK:
                self._on_left()
            elif ev == WM_RBUTTONUP:
                self._on_right()
            return 0
        if msg == WM_COMMAND:
            cmd = int(wparam) & 0xFFFF
            if cmd == CMD_OPEN:
                self._call(self._on_open)
            elif cmd == CMD_COPY:
                self._call(self._on_copy)
            elif cmd == CMD_QUIT:
                self._call(self._on_quit)
            return 0
        return ctypes.windll.user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    def _call(self, fn):
        try:
            if callable(fn):
                fn()
        except Exception as exc:
            _log("托盘回调出错:", exc)

    def _on_left(self):
        # 双击会连发两次单击，做个 0.8s 防抖
        now = time.time()
        if now - self._last_open < 0.8:
            return
        self._last_open = now
        self._call(self._on_open)

    def _on_right(self):
        user32 = ctypes.windll.user32
        try:
            menu = user32.CreatePopupMenu()
            if not menu:
                return
            user32.AppendMenuW.argtypes = [
                wintypes.HMENU, wintypes.UINT, ctypes.c_size_t, wintypes.LPCWSTR,
            ]
            user32.AppendMenuW.restype = wintypes.BOOL
            user32.AppendMenuW(menu, MF_STRING, CMD_OPEN, "打开界面")
            user32.AppendMenuW(menu, MF_STRING, CMD_COPY, "复制最新验证码")
            user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)
            user32.AppendMenuW(menu, MF_STRING, CMD_QUIT, "退出")

            user32.SetForegroundWindow(self._hwnd)

            pt = wintypes.POINT()
            user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
            user32.GetCursorPos.restype = wintypes.BOOL
            user32.GetCursorPos(ctypes.byref(pt))

            user32.TrackPopupMenu.argtypes = [
                wintypes.HMENU, wintypes.UINT, ctypes.c_int, ctypes.c_int,
                ctypes.c_int, wintypes.HWND, ctypes.c_void_p,
            ]
            user32.TrackPopupMenu.restype = wintypes.BOOL
            user32.TrackPopupMenu(
                menu, TPM_RIGHTBUTTON | TPM_RIGHTALIGN | TPM_BOTTOMALIGN,
                pt.x, pt.y, 0, self._hwnd, None,
            )
            user32.PostMessageW(self._hwnd, WM_NULL, 0, 0)
            user32.DestroyMenu(menu)
        except Exception as exc:
            _log("弹出菜单失败:", exc)


# ---------------------------------------------------------------------------
# 单独测试入口
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    tray = Tray("手机短信接收器")
    stop_evt = threading.Event()

    def _open():
        _log("【测试】打开界面")

    def _copy():
        _log("【测试】复制最新验证码")

    def _quit():
        _log("【测试】退出")
        stop_evt.set()

    ok = tray.start(on_open=_open, on_copy=_copy, on_quit=_quit)
    if not ok:
        _log("托盘启动失败")
    else:
        tray.update_tip("手机短信接收器 · 已就绪")
        try:
            stop_evt.wait()
        except KeyboardInterrupt:
            pass
        tray.stop()
        _log("已退出")