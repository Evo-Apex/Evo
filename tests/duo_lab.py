"""用两个隔离的合成录像库打开复盘实验页面。python tests/duo_lab.py，按回车结束。"""

import json
import logging
import multiprocessing
import queue
from datetime import timedelta


class Loopback:
    """启动器只给两个受信任的子进程各一个已连接端点。没有发现服务、共享目录或外部监听。"""

    def __init__(self, incoming, outgoing):
        self.incoming = incoming
        self.outgoing = outgoing

    def send(self, message):
        data = json.dumps(message, allow_nan=False).encode()
        if len(data) > 196608:
            raise ValueError
        try:
            self.outgoing.put_nowait(data)
        except queue.Full:
            raise OSError from None

    def receive(self):
        try:
            return json.loads(self.incoming.get_nowait())
        except queue.Empty:
            return None


def setup(link, host):
    from test_recording_alignment import NOW, fixture, make_recording

    import app_settings
    import panel_app
    import panel_recordings
    import storage

    logging.getLogger("werkzeug").disabled = True
    app = panel_app.app
    db = storage.DB_PATH.parent / "room.db"
    storage.connect(db).close()
    app.config.update(DB=str(db), DUO_LINK=link)
    for key in ("recording_enabled", "recording_duo"):
        app_settings.set_value(key, True)
    shift = 0 if host else -7
    path = make_recording(panel_recordings.folder(), NOW + timedelta(seconds=shift), "A" if host else "B", 55)
    fixture(path, 0 if host else -7.4, "1280:720", 30, 55, "navy" if host else "maroon", (12, 26))
    return app


def serve(link, host, stopped, ready):
    app = setup(link, host)
    from werkzeug.serving import make_server

    import panel_recordings

    with make_server("127.0.0.1", 0, app, threaded=True) as server:
        server.timeout = .25
        ready.send(f"http://127.0.0.1:{server.server_port}/recordings/duo")
        while not stopped.is_set():
            server.handle_request()
    panel_recordings.stop_duo_alignment()


def launch():
    ctx = multiprocessing.get_context("spawn")
    stop = ctx.Event()
    a, b = ctx.Queue(32), ctx.Queue(32)
    pair = (Loopback(a, b), Loopback(b, a))
    readers, children = [], []
    for i, link in enumerate(pair):
        reader, writer = ctx.Pipe(False)
        readers.append(reader)
        proc = ctx.Process(target=serve, args=(link, i == 0, stop, writer), daemon=True)
        proc.start()
        children.append(proc)
        writer.close()
    try:
        return [reader.recv() for reader in readers], stop, children
    except BaseException:
        stop.set()
        raise


if __name__ == "__main__":
    urls, stopped, processes = launch()
    try:
        print(*urls, sep="\n", flush=True)
        input()
    finally:
        stopped.set()
        for child in processes:
            child.join(5)
