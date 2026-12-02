# -*- coding: utf-8 -*-
"""单实例守卫（纯 ctypes，零第三方依赖）

两个 Windows 内核对象配合：

1. 命名互斥量（Mutex）——防双开
   进程启动时 CreateMutexW 抢一个固定名字：
     * 名字不存在 -> 本进程是第一个实例（FIRST），持有句柄直到退出；
     * 名字已存在（GetLastError == ERROR_ALREADY_EXISTS）-> 已有实例在跑（RUNNING），
       新进程应当自行退出，不要再起第二份服务 / 第二个托盘图标。
   内核对象在进程死亡时由系统自动回收，所以程序崩溃也不会把后来者永久锁死。

2. 命名事件（Event，自动重置）——唤醒已有实例
   第二个实例退出前 SetEvent，第一个实例的 watch 线程被唤醒，
   于是把界面窗口切到前台（窗口已关就重新打开），用户点两下也不会没反应。

用法::

    si = SingleInstance()
    state = si.acquire()
    if state == SingleInstance.RUNNING:
        si.request_open()      # 叫醒已在运行的那个
        return                 # 自己退出
    threading.Thread(target=si.watch, args=(on_request,), daemon=True).start()
"""
import ctypes
import threading

ERROR_ALREADY_EXISTS = 183
WAIT_OBJECT_0 = 0x00000000
WAIT_TIMEOUT = 0x00000102
WAIT_FAILED = 0xFFFFFFFF
EVENT_MODIFY_STATE = 0x0002

# 会话级命名空间（Local\）：同一 Windows 登录会话内唯一，无需管理员特权。
DEFAULT_MUTEX = r"Local\SmsReceiver_SingleInstance_Mutex"
DEFAULT_EVENT = r"Local\SmsReceiver_OpenUI_Event"


_K32 = None


def _bind():
    """一次性声明 argtypes / restype，避免 64 位下句柄被截断。

    必须用 use_last_error=True 的独立 WinDLL 实例：ERROR_ALREADY_EXISTS 是
    判断「已有实例在跑」的唯一依据，而 ctypes 在普通调用后可能自己再调 Win32
    API 覆盖 last-error，只有 use_last_error 会把它保存在 ctypes 私有槽里
    （ctypes.get_last_error() 取），这样才不会误判。
    """
    global _K32
    if _K32 is not None:
        return _K32
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p]
    k.CreateMutexW.restype = ctypes.c_void_p
    k.CreateEventW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_wchar_p]
    k.CreateEventW.restype = ctypes.c_void_p
    k.OpenEventW.argtypes = [ctypes.c_uint, ctypes.c_int, ctypes.c_wchar_p]
    k.OpenEventW.restype = ctypes.c_void_p
    k.SetEvent.argtypes = [ctypes.c_void_p]
    k.SetEvent.restype = ctypes.c_int
    k.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint]
    k.WaitForSingleObject.restype = ctypes.c_uint
    k.CloseHandle.argtypes = [ctypes.c_void_p]
    k.CloseHandle.restype = ctypes.c_int
    _K32 = k
    return k


class SingleInstance:
    """抢单实例互斥量，并提供「唤醒已有实例」的事件通道。"""

    FIRST = "first"        # 本进程是第一个实例
    RUNNING = "running"    # 已有实例在运行
    UNKNOWN = "unknown"    # API 失败（调用方应降级放行，别把程序锁死）

    def __init__(self, mutex_name=DEFAULT_MUTEX, event_name=DEFAULT_EVENT):
        self.mutex_name = mutex_name
        self.event_name = event_name
        self.state = None
        self.error = ""
        self._mutex = None
        self._event = None
        self._k = _bind()

    # ---------------- 互斥量 ----------------
    def acquire(self):
        """抢占单实例资格，返回 FIRST / RUNNING / UNKNOWN。幂等。"""
        if self.state is not None:
            return self.state
        try:
            ctypes.set_last_error(0)
            h = self._k.CreateMutexW(None, 0, self.mutex_name)
            err = ctypes.get_last_error()
            if not h:
                self.error = f"CreateMutexW 返回空句柄 (GetLastError={err})"
                self.state = self.UNKNOWN
                return self.state
            self._mutex = h
            if err == ERROR_ALREADY_EXISTS:
                self.state = self.RUNNING
            else:
                self.state = self.FIRST
        except Exception as exc:            # 极少见：非 Windows / API 缺失
            self.error = str(exc)
            self.state = self.UNKNOWN
        return self.state

    def release(self):
        """释放互斥量句柄（进程退出时系统也会自动回收）。幂等。"""
        h, self._mutex = self._mutex, None
        if h:
            try:
                self._k.CloseHandle(h)
            except Exception:
                pass
        self.state = None

    # ---------------- 唤醒事件 ----------------
    def _ensure_event(self):
        if self._event:
            return self._event
        try:
            # 自动重置、初始未触发；名字已存在则等同于打开
            h = self._k.CreateEventW(None, 0, 0, self.event_name)
            self._event = h or None
        except Exception:
            self._event = None
        return self._event

    def request_open(self):
        """请求已在运行的实例把界面切到前台。成功返回 True。"""
        ev = self._ensure_event()
        if not ev:
            return False
        try:
            return bool(self._k.SetEvent(ev))
        except Exception:
            return False

    def wait_request(self, timeout_ms=300):
        """等待一次唤醒请求（自动重置事件被消费）。True=收到请求。"""
        ev = self._ensure_event()
        if not ev:
            return False
        try:
            return self._k.WaitForSingleObject(ev, int(timeout_ms)) == WAIT_OBJECT_0
        except Exception:
            return False

    def event_exists(self):
        """探测唤醒事件是否已由某个实例创建（用 OpenEventW，绝不创建新对象）。"""
        try:
            h = self._k.OpenEventW(EVENT_MODIFY_STATE, 0, self.event_name)
            if not h:
                return False
            self._k.CloseHandle(h)
            return True
        except Exception:
            return False

    def watch(self, on_request, stop=None, poll_ms=400):
        """阻塞式监听唤醒请求，收到就调 on_request()。

        stop: threading.Event，置位后退出循环；poll_ms: 每轮最长等待。
        适合丢进 daemon 线程。
        """
        ev = self._ensure_event()
        if not ev:
            return
        while True:
            if stop is not None and stop.is_set():
                return
            try:
                r = self._k.WaitForSingleObject(ev, int(poll_ms))
            except Exception:
                return
            if r == WAIT_OBJECT_0:
                try:
                    on_request()
                except Exception:
                    pass
            elif r == WAIT_FAILED:
                return

    # ---------------- 上下文管理 ----------------
    def __enter__(self):
        self.acquire()
        return self

    def __exit__(self, *exc):
        self.release()
        return False


def already_running(mutex_name=DEFAULT_MUTEX):
    """一次性判断：程序是否已在运行（不长期持有句柄，用完即还）。"""
    si = SingleInstance(mutex_name=mutex_name)
    state = si.acquire()
    si.release()
    return state == SingleInstance.RUNNING


if __name__ == "__main__":
    # 手工验证：先跑一个窗口占住互斥量，再在第二个窗口跑本文件
    import time

    me = SingleInstance()
    st = me.acquire()
    print("acquire ->", st, "| error:", me.error or "无")
    if st == SingleInstance.FIRST:
        print("我是第一个实例，等待唤醒请求 20 秒（Ctrl+C 结束）...", flush=True)
        hits = []

        def _hit():
            hits.append(time.time())
            print("收到唤醒请求，累计次数:", len(hits), flush=True)

        # 注意 args 必须是元组：(callback,) 而不是 (callback)
        t = threading.Thread(target=me.watch, args=(_hit,), daemon=True)
        t.start()
        try:
            time.sleep(20)
        except KeyboardInterrupt:
            pass
        print("收到唤醒次数:", len(hits), flush=True)
        me.release()
    else:
        print("已有实例在运行，发送唤醒请求:", me.request_open())
        me.release()
