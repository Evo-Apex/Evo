"""联网下载共用的单飞：同一时间只发一次请求，其余调用等它的结果，拿同一份。

global_stats、map_rotation、predator_line（#172）和 finance_data、scrims_data（#189）原来各抄了一份同样的写法，收到这里。
- 模块锁里只登记或读取在途槽位，联网、解析、写盘都在锁外（网络卡住时页面上的别的请求不排队）
- 发请求的那个线程（leader）出了没料到的异常，也和等着的线程拿同一份失败结果，异常写进日志；调用方不会一边抛异常一边拿字典
- 等着的线程最多等 WAIT 秒；超时返回失败结果，不动槽位，leader 跑完照常放开
- save_bytes / save_json：写临时文件再原子替换（Windows 上目标正被读时 PermissionError，照 app_settings 重试几次）；临时文件名带进程号、线程号和随机串，失败时删掉临时文件并把 OSError 抛给调用方
- BackgroundRefresh：非阻塞 SWR 后台刷新状态机（esports_data、scrims_data 共用），原位复用调用方 lock 与 state 字典，管理单飞防重入、失败退避、完成事件等待与线程启动异常回滚
- stat_key：按文件路径、修改时间与大小生成内存缓存键
"""

import json
import logging
import os
import threading
import time
import uuid
from pathlib import Path

WAIT = 60  # 秒 联网最长 15 秒加备用线路 远够用
REPLACE_TRIES = 5  # os.replace 被别的进程占着时试几次 同 app_settings
REPLACE_WAIT = 0.05  # 秒

log = logging.getLogger("evo")


class SingleFlight:
    """一个模块（或一种数据）一个。lock：模块原来的锁，只用来护在途槽位。
    current：在途的那一份 {"event", "result"}，没有在下载时是 None（测试用它数有几个调用方在等）。"""

    def __init__(self, lock):
        self.lock = lock
        self.current = None

    def run(self, work, fail, wait=WAIT):
        """work()：真正去下载，返回结果字典。fail(error)：出错时的结果字典（error 是给玩家看的原因）。
        返回结果的浅拷贝，每个调用方一份。"""
        with self.lock:
            flight = self.current
            leader = flight is None
            if leader:
                flight = {"event": threading.Event(), "result": None}
                self.current = flight
        if not leader:
            if not flight["event"].wait(wait):
                return dict(fail("等了太久还没下载完"))
            return dict(flight["result"])
        result = None
        try:
            result = work()
        except Exception:
            log.exception("联网下载时出错")
            result = fail("获取数据失败")
        finally:
            if result is None:
                # 有意为兜底 BaseException 也要唤醒等待线程
                result = fail("获取数据失败")
            flight["result"] = result
            with self.lock:
                if self.current is flight:
                    self.current = None
            flight["event"].set()
        return dict(result)


def save_bytes(path, data):
    """data（bytes）原子写入 path。写不进去抛 OSError，不留临时文件、不动原来的文件。"""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.{uuid.uuid4().hex[:8]}.tmp")
    try:
        temp.write_bytes(data)
        for attempt in range(REPLACE_TRIES):
            try:
                os.replace(temp, path)
                break
            except PermissionError:
                # 有意为重试 Windows 上别的线程正开着读这个文件时会拒绝替换
                if attempt == REPLACE_TRIES - 1:
                    raise
                time.sleep(REPLACE_WAIT)
    except OSError:
        try:
            temp.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def save_json(path, data):
    """data 存成 path（紧凑 JSON、UTF-8）。写不进去抛 OSError，不留临时文件、不动原来的文件。"""
    save_bytes(path, json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))


def save_error(e):
    """save_json 抛的 OSError → 给玩家看的原因。"""
    return f"存不下数据文件（{e.strerror or e}）"


def stat_key(path):
    """按文件路径、修改时间与大小生成内存缓存键；文件不存在或不可读时抛 OSError。"""
    st = Path(path).stat()
    return (str(path), st.st_mtime_ns, st.st_size)


class BackgroundRefresh:
    """非阻塞 SWR 后台刷新状态机：原位复用调用方的 lock 与 state 字典，管理单飞防重入、失败退避与完成等待。"""

    def __init__(self, lock, state, name, fail_backoff=30.0):
        self.lock = lock
        self.state = state
        self.name = name
        self.fail_backoff = fail_backoff
        # 此处有意为之 原位复用调用方 state 字典保留扩展键
        self.state.setdefault("running", False)
        self.state.setdefault("error", None)
        self.state.setdefault("failed_at", 0.0)
        self.state.setdefault("done", None)

    def _run(self, work, done):
        error = None
        try:
            error = work()
        except Exception as e:  # noqa: BLE001
            error = str(e)
        finally:
            with self.lock:
                self.state["running"] = False
                if self.state["done"] is done:
                    self.state["done"] = None
                self.state["error"] = error
                self.state["failed_at"] = time.time() if error is not None else 0.0
            done.set()

    def start(self, work, force=False):
        now = time.time()
        done = threading.Event()
        with self.lock:
            if self.state["running"]:
                return True
            if not force and self.state["error"] is not None and 0 <= now - self.state["failed_at"] < self.fail_backoff:
                return False
            self.state["running"] = True
            self.state["done"] = done
        try:
            t = threading.Thread(target=self._run, args=(work, done), name=self.name, daemon=True)
            t.start()
        except RuntimeError:
            with self.lock:
                self.state["running"] = False
                if self.state["done"] is done:
                    self.state["done"] = None
            done.set()
            return False
        return True

    def wait(self, timeout=25):
        with self.lock:
            done = self.state["done"]
        if done is not None:
            done.wait(timeout=timeout)

    def backoff_error(self):
        with self.lock:
            last_err = self.state["error"]
            failed_at = self.state["failed_at"]
        in_backoff = last_err is not None and 0 <= time.time() - failed_at < self.fail_backoff
        return last_err, in_backoff

    def clear_error(self):
        with self.lock:
            self.state["error"] = None
            self.state["failed_at"] = 0.0