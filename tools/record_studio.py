"""录制台的内核：Studio（开始 / 停止 / 状态）、网页、Flask app。dev_record.py（源码开发版）和
record_test.py（安装目录便携版）共用这一份，两边只管准备环境（数据文件夹 / 内置 OBS / ffmpeg）。

会阻塞的活都放后台线程：start 要启动 OBS（3–10 秒）、stop 要把 MKV 转成 MP4（几秒）。
"""

import threading
import time
from pathlib import Path

PAGE = """<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<title>Evo 录制台</title><style>
body{font-family:system-ui,"Microsoft YaHei",sans-serif;max-width:760px;margin:40px auto;padding:0 16px;color:#222}
h1{font-size:20px;font-weight:500}h2{font-size:14px;font-weight:500;color:#666;margin-top:28px}
button{font:inherit;padding:8px 18px;margin-right:8px;border:1px solid #ccc;border-radius:6px;background:#fff;cursor:pointer}
button:hover{background:#f5f5f5}button:disabled{opacity:.45;cursor:default}
#st{display:inline-block;padding:2px 10px;border-radius:10px;background:#eee;font-size:13px}
.rec{background:#ffe8e8;color:#b00}.ok{background:#e6f6e6;color:#070}.err{background:#ffe8e8;color:#b00}
pre{background:#f6f6f6;padding:12px;border-radius:6px;height:300px;overflow:auto;font-size:12px;line-height:1.5}
</style></head><body>
<h1>Evo 录制台</h1>
<p>状态：<span id="st">读取中…</span> <span id="sec"></span></p>
<p id="cfg" style="font-size:13px;color:#555"></p>
<p style="font-size:13px;color:#666">编码格式、画面、分辨率、帧数、画质都跟随 Evo 设置页；每次点「开始录」都会重新读一次，不用重开工具</p>
<p><button id="go" onclick="act('start')">开始录</button>
<button id="stop" onclick="act('stop')">停止并存</button>
<button id="abort" onclick="act('abort')">停止并删</button></p>
<p id="path" style="font-size:13px;color:#555"></p>
<h2>日志</h2><pre id="log"></pre>
<script>
function act(what){fetch('/'+what,{method:'POST'}).then(r=>r.text()).then(()=>tick());}
function tick(){
 fetch('/status').then(r=>r.json()).then(s=>{
  var st=document.getElementById('st');
  st.textContent=s.status; st.className=s.status==='recording'?'rec':(s.status==='error'?'err':(s.status==='idle'?'ok':''));
  document.getElementById('sec').textContent=s.seconds?('已录 '+s.seconds+' 秒'):'';
  document.getElementById('go').disabled=(s.status!=='idle');
  document.getElementById('stop').disabled=(s.status!=='recording');
  document.getElementById('abort').disabled=(s.status!=='recording');
  document.getElementById('path').textContent=s.path?('文件：'+s.path):(s.error?('错误：'+s.error):'');
  document.getElementById('cfg').textContent=s.settings?('当前跟随：'+s.settings):'';
  document.getElementById('log').textContent=s.logs.join('\\n');
 }).catch(()=>{});
}
setInterval(tick,1000);tick();
</script></body></html>"""


class Studio:
    """包一层录制：开始 / 停止 / 状态，供命令行和网页共用。

    out_name：录像放在「数据文件夹 / out_name」下。源码开发版用 recordings，便携版用 _record_test，
    免得测试录像混进玩家的录像列表。
    """

    def __init__(self, data_dir, obs_dir, ffmpeg, options, out_name="recordings", options_factory=None):
        self.data_dir, self.obs_dir, self.ffmpeg = Path(data_dir), Path(obs_dir) if obs_dir else None, ffmpeg
        self.options = options
        # 每次开录前重新读一次设置页：工具可能一直开着，Evo 里改了编码/画面后不用重启它。
        self.options_factory = options_factory or (lambda: options)
        self.out_name = out_name
        self.lock = threading.Lock()
        self.rec = None
        self.status = "idle"          # idle / starting / recording / stopping / error
        self.path = None              # 收好的 MP4
        self.error = None
        self.t0 = None                # 开始录的时刻（time.monotonic）
        self.logs = []                # 最近若干条日志，网页上显示
        self.encoder = None

    # ---------- 给外面看的 ----------

    def say(self, text):
        line = f"[{time.strftime('%H:%M:%S')}] {text}"
        with self.lock:
            self.logs.append(line)
            del self.logs[:-300]

    def refresh_options(self):
        """没在录的时候跟着设置页刷新一下，网页上随时能看到当前生效的设置。"""
        if self.status != "idle":
            return
        fresh = self.options_factory()
        if fresh is not None:
            with self.lock:
                if self.status == "idle":
                    self.options = fresh

    def settings_text(self):
        o = self.options
        return (f"编码 {getattr(o, 'codec', '?')}、画面 {getattr(o, 'source', '?')}、"
                f"{getattr(o, 'size', '?')} {getattr(o, 'fps', '?')} 帧 {getattr(o, 'quality', '?')}")

    def snapshot(self):
        with self.lock:
            return {"status": self.status, "path": str(self.path) if self.path else None,
                    "error": self.error, "encoder": self.encoder,
                    "settings": self.settings_text(),
                    "seconds": round(time.monotonic() - self.t0, 1) if self.t0 else 0,
                    "logs": list(self.logs[-40:])}

    # ---------- 开始 / 停止 ----------

    def start(self, background=True):
        if self.status in ("starting", "recording"):
            self.say("已经在录了")
            return False
        with self.lock:
            self.status, self.error, self.path = "starting", None, None
        if background:
            threading.Thread(target=self._work, daemon=True).start()
        else:
            self._work()
        return True

    def _work(self):
        import game_detect
        import obs_engine
        import recorder
        try:
            # 开录前再读一次 settings.json：改了设置不用重开工具（2026-12-10 反馈：json 改成 desktop 后仍在录窗口）
            fresh = self.options_factory()
            if fresh is not None:
                with self.lock:
                    self.options = fresh
            pid = None
            for proc, name in game_detect.processes():
                if name in game_detect.GAME_PROCESSES:
                    pid = proc
                    break
            out_dir = self.data_dir / self.out_name
            out_dir.mkdir(parents=True, exist_ok=True)
            self.say(f"Apex 进程：{pid if pid else '没在跑（录整个屏幕）'}")
            self.say(f"编码格式：{self.options.codec}，画面：{self.options.source}，"
                     f"{self.options.size} {self.options.fps} 帧 {self.options.quality}")
            rules = recorder.load_rules()
            rec = obs_engine.EmbeddedRecording(self.ffmpeg, self.options, out_dir, log=self.say,
                                               rules=rules, obs_dir=self.obs_dir)
            rec.start(pid)
            with self.lock:
                self.rec, self.status, self.t0 = rec, "recording", time.monotonic()
                self.encoder = getattr(rec, "encoder", None)
            self.say(f"开始录了（{self.encoder or '编码器未知'}）")
            self._start_heartbeat()
        except Exception as e:  # 录不了：说清原因，别把整个工具带崩
            with self.lock:
                self.status, self.error = "error", f"{type(e).__name__}: {e}"
            self.say(f"录不了：{e}")

    def _start_heartbeat(self):
        """录制中定期问一次 OBS 还在不在（顺便回它的心跳），别让控制插件以为这边没了。"""
        def beat():
            while True:
                time.sleep(5)
                rec = self.rec
                if not rec or self.status != "recording":
                    return
                try:
                    rec.poll()
                except Exception:
                    return
        threading.Thread(target=beat, daemon=True).start()

    def stop(self, keep=True, background=True):
        if self.status != "recording":
            self.say("现在没在录")
            return False
        with self.lock:
            self.status = "stopping"
        if background:
            threading.Thread(target=self._finish, args=(keep,), daemon=True).start()
        else:
            self._finish(keep)
        return True

    def _finish(self, keep):
        rec = self.rec
        try:
            if keep:
                path = rec.finish()
                with self.lock:
                    self.path = Path(path) if path else None
                if path:
                    size = Path(path).stat().st_size / 2 ** 20
                    self.say(f"收好了：{path}（{size:.1f} MB）")
                else:
                    self.say("没录到东西（文件是空的，或者转 MP4 失败）")
            else:
                rec.abort()
                self.say("停下了，这一段删掉了")
            with self.lock:
                self.status, self.t0, self.rec = "idle", None, None
        except Exception as e:
            with self.lock:
                self.status, self.error = "error", f"{type(e).__name__}: {e}"
            self.say(f"停下时出错：{e}")


def make_app(studio):
    """网页控制台用的 Flask app（拆出来是为了能不起服务器就测：app.test_client()）。"""
    from flask import Flask, Response
    app = Flask("evo_record")
    app.logger.disabled = True

    @app.get("/")
    def index():
        return Response(PAGE, mimetype="text/html")

    @app.post("/start")
    def start():
        studio.start()
        return "ok"

    @app.post("/stop")
    def stop():
        studio.stop(keep=True)
        return "ok"

    @app.post("/abort")
    def abort():
        studio.stop(keep=False)
        return "ok"

    @app.get("/status")
    def status():
        studio.refresh_options()  # 没在录时跟着设置页刷新，网页上立刻能看到改了什么
        return studio.snapshot()

    return app


def run_gui(studio, port):
    app = make_app(studio)
    print(f"录制台：http://127.0.0.1:{port}  （Ctrl+C 或关窗口退出）")
    app.run(host="127.0.0.1", port=port, threaded=True, debug=False)
