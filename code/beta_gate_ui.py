"""授信内测门控界面 纯标准库实现 禁止在顶层导入重型依赖"""

import ctypes
import hmac
import html
import http.server
import json
import multiprocessing
import secrets
import tempfile
import threading
import time
import webbrowser

DEFAULT_TITLE = "Evo 授信内测验证"
ALERT_TITLE = "Evo 0.9.0b3 授信内测版"
MB_YESNO = 0x00000004
MB_ICONWARNING = 0x00000030
MB_SETFOREGROUND = 0x00010000
MB_FLAGS = MB_YESNO | MB_ICONWARNING | MB_SETFOREGROUND
IDYES = 6
CSRF_HEADER = "X-Gate-Token"
MAX_BODY_BYTES = 16384
FALLBACK_WAIT_SECONDS = 600
PROCESS_GRACE_SECONDS = 0.25
SHELL_START_GRACE = 3.0


def _is_safe_https_url(url):
    return isinstance(url, str) and url.startswith("https://")


def _json_for_script(data):
    return json.dumps(data, ensure_ascii=False).replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")


def gate_window_process(url, title=DEFAULT_TITLE, runtime_path=None):
    """在独立子进程中打开 WebView2 验证窗口"""
    import webview

    if runtime_path:
        webview.settings["WEBVIEW2_RUNTIME_PATH"] = str(runtime_path)
    # 此处有意为之 必须先写入 WEBVIEW2_RUNTIME_PATH 再导入 winforms 否则模块级判定不会识别绿色运行时
    from webview.platforms import winforms

    if winforms.renderer != "edgechromium":
        raise RuntimeError(f"当前环境无可用 WebView2 渲染器 {winforms.renderer}")
    webview.create_window(
        title,
        url=url,
        width=480,
        height=520,
        min_size=(420, 440),
        resizable=False,
        background_color="#0D0F13",
    )
    webview.start(gui="edgechromium")


def show_native_denial_dialog(message, download_url, *, open_url=webbrowser.open):
    """无 WebView2 时弹出原生拦截对话框"""
    text = f"{message}\n\n是否立即打开正式版 0.8.9 下载页？"
    clicked = ctypes.windll.user32.MessageBoxW(None, text, ALERT_TITLE, MB_FLAGS)
    if clicked == IDYES and _is_safe_https_url(download_url):
        open_url(download_url)
    return clicked == IDYES


def _render_gate_html(decision, manifest, csrf_token):
    version = html.escape(str(getattr(decision, "version", "") or getattr(manifest, "version", "") or "0.9.0b3"), quote=True)
    issuer = html.escape(str(getattr(decision, "issuer", "") or getattr(manifest, "issuer", "") or "Evo 官方"), quote=True)
    expires_date = html.escape(str(getattr(manifest, "expires_date", "") or ""), quote=True)
    subline = f"签发人：{issuer}"
    if expires_date:
        subline += f" · 有效期至 {expires_date}"

    status = str(getattr(decision, "status", "") or "missing_manifest")
    message = str(getattr(decision, "message", "") or "")
    has_manifest = manifest is not None
    initial_view = "login" if status == "need_login" and has_manifest else "deny"
    can_switch = has_manifest and status in ("need_login", "not_whitelisted")
    cfg = _json_for_script({
        "token": csrf_token,
        "initialView": initial_view,
        "status": status,
        "message": message,
        "canSwitch": can_switch,
        "hasManifest": has_manifest,
    })
    switch_hidden = "" if (can_switch and initial_view == "deny") else " hidden"
    login_hidden = "" if initial_view == "login" else " hidden"
    deny_hidden = "" if initial_view == "deny" else " hidden"
    escaped_msg = html.escape(message, quote=True)
    login_init_msg = escaped_msg if initial_view == "login" else ""

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{DEFAULT_TITLE}</title>
<style>
  * {{ box-sizing: border-box; }}
  html, body {{
    margin: 0;
    padding: 0;
    width: 100%;
    height: 100%;
    background: #0D0F13;
    color: #F3F4F6;
    font-family: "Segoe UI", "Microsoft YaHei UI", system-ui, -apple-system, sans-serif;
    -webkit-font-smoothing: antialiased;
  }}
  body {{
    display: flex;
    align-items: center;
    justify-content: center;
    padding: 20px;
  }}
  .card {{
    width: 100%;
    max-width: 420px;
    background: #161A22;
    border: 1px solid #262C38;
    border-radius: 14px;
    padding: 24px 22px 20px;
    box-shadow: 0 18px 42px rgba(0, 0, 0, 0.45);
  }}
  .badge {{
    display: inline-flex;
    align-items: center;
    gap: 6px;
    padding: 4px 10px;
    border-radius: 999px;
    font-size: 12px;
    font-weight: 600;
    color: #FBBF24;
    background: rgba(245, 158, 11, 0.12);
    border: 1px solid rgba(245, 158, 11, 0.28);
    margin-bottom: 12px;
  }}
  .dot {{
    width: 7px;
    height: 7px;
    border-radius: 50%;
    background: #F59E0B;
  }}
  h1 {{
    margin: 0 0 6px;
    font-size: 20px;
    font-weight: 700;
    letter-spacing: 0.2px;
  }}
  .sub {{
    margin: 0 0 18px;
    font-size: 12px;
    color: #9CA3AF;
    line-height: 1.5;
  }}
  .field {{
    margin-bottom: 14px;
  }}
  label {{
    display: block;
    font-size: 12px;
    font-weight: 600;
    color: #D1D5DB;
    margin-bottom: 6px;
  }}
  input {{
    width: 100%;
    height: 40px;
    padding: 0 12px;
    border-radius: 8px;
    border: 1px solid #323946;
    background: #0D0F13;
    color: #F9FAFB;
    font-size: 14px;
    outline: none;
    transition: border-color 0.15s ease, box-shadow 0.15s ease;
  }}
  input:focus {{
    border-color: #E04F5F;
    box-shadow: 0 0 0 3px rgba(224, 79, 95, 0.2);
  }}
  .row {{
    display: flex;
    gap: 8px;
  }}
  .row input {{
    flex: 1;
    min-width: 0;
  }}
  button {{
    height: 40px;
    padding: 0 14px;
    border-radius: 8px;
    border: 1px solid transparent;
    font-size: 13px;
    font-weight: 600;
    cursor: pointer;
    transition: opacity 0.15s ease, background 0.15s ease, border-color 0.15s ease;
  }}
  button:focus-visible {{
    outline: 2px solid #F59E0B;
    outline-offset: 2px;
  }}
  button:disabled {{
    opacity: 0.55;
    cursor: not-allowed;
  }}
  .btn-primary {{
    width: 100%;
    background: #DC3545;
    color: #FFFFFF;
  }}
  .btn-primary:hover:not(:disabled) {{
    background: #C82333;
  }}
  .btn-secondary {{
    background: #232936;
    border-color: #323946;
    color: #E5E7EB;
    white-space: nowrap;
  }}
  .btn-secondary:hover:not(:disabled) {{
    background: #2D3545;
  }}
  .btn-full {{
    width: 100%;
    margin-top: 8px;
  }}
  .link-btn {{
    display: block;
    width: 100%;
    margin-top: 12px;
    padding: 6px;
    height: auto;
    background: transparent;
    color: #9CA3AF;
    font-size: 12px;
    font-weight: 500;
    text-align: center;
  }}
  .link-btn:hover:not(:disabled) {{
    color: #F3F4F6;
    text-decoration: underline;
  }}
  .msg-box {{
    padding: 14px;
    border-radius: 10px;
    background: rgba(220, 53, 69, 0.1);
    border: 1px solid rgba(220, 53, 69, 0.35);
    color: #FECACA;
    font-size: 13px;
    line-height: 1.65;
    margin-bottom: 16px;
  }}
  .status {{
    min-height: 20px;
    margin: 10px 0 0;
    font-size: 12px;
    line-height: 1.5;
    color: #FBBF24;
  }}
  .status.err {{
    color: #FCA5A5;
  }}
  .status.ok {{
    color: #6EE7B7;
  }}
  [hidden] {{
    display: none !important;
  }}
</style>
</head>
<body>
<main class="card">
  <div class="badge"><span class="dot" aria-hidden="true"></span><span>授信内测门控</span></div>
  <h1>EVO · {version} 授信内测版</h1>
  <p class="sub">{subline}</p>

  <section id="login-panel"{login_hidden}>
    <form id="login-form" novalidate>
      <div class="field">
        <label for="gate-email">Evo 账户邮箱</label>
        <input id="gate-email" name="email" type="email" autocomplete="email" placeholder="请输入白名单邮箱" required>
      </div>
      <div class="field">
        <label for="gate-code">邮箱验证码</label>
        <div class="row">
          <input id="gate-code" name="code" type="text" inputmode="numeric" autocomplete="one-time-code" maxlength="6" placeholder="6 位数字验证码" required>
          <button type="button" class="btn-secondary" id="send-code-btn">发送验证码</button>
        </div>
      </div>
      <button type="submit" class="btn-primary" id="login-btn">验证并进入</button>
    </form>
    <p class="status" id="login-status" role="status" aria-live="polite">{login_init_msg}</p>
    <button type="button" class="link-btn" id="login-download-btn">返回正式版 0.8.9 下载</button>
  </section>

  <section id="deny-panel"{deny_hidden}>
    <div class="msg-box" id="deny-message" role="alert">{escaped_msg}</div>
    <button type="button" class="btn-primary" id="deny-download-btn">下载 / 退回正式版 0.8.9</button>
    <button type="button" class="btn-secondary btn-full" id="switch-account-btn"{switch_hidden}>切换其他 Evo 账户</button>
    <button type="button" class="btn-secondary btn-full" id="close-btn">退出</button>
    <p class="status" id="deny-status" role="status" aria-live="polite"></p>
  </section>
</main>
<script id="gate-cfg" type="application/json">{cfg}</script>
<script>
(function () {{
  var cfg = JSON.parse(document.getElementById("gate-cfg").textContent);
  var loginPanel = document.getElementById("login-panel");
  var denyPanel = document.getElementById("deny-panel");
  var loginForm = document.getElementById("login-form");
  var emailInput = document.getElementById("gate-email");
  var codeInput = document.getElementById("gate-code");
  var sendBtn = document.getElementById("send-code-btn");
  var loginBtn = document.getElementById("login-btn");
  var loginStatus = document.getElementById("login-status");
  var denyMessage = document.getElementById("deny-message");
  var denyStatus = document.getElementById("deny-status");
  var switchBtn = document.getElementById("switch-account-btn");
  var closeBtn = document.getElementById("close-btn");
  var denyDownloadBtn = document.getElementById("deny-download-btn");
  var loginDownloadBtn = document.getElementById("login-download-btn");
  var timer = null;
  var leftSec = 0;

  function setStatus(el, text, kind) {{
    el.textContent = text || "";
    el.className = "status" + (kind ? " " + kind : "");
  }}

  function showDeny(msg, allowSwitch) {{
    denyMessage.textContent = msg || cfg.message;
    switchBtn.hidden = !(allowSwitch && cfg.hasManifest);
    loginPanel.hidden = true;
    denyPanel.hidden = false;
    setStatus(denyStatus, "", "");
    denyDownloadBtn.focus();
  }}

  function showLogin() {{
    denyPanel.hidden = true;
    loginPanel.hidden = false;
    codeInput.value = "";
    setStatus(loginStatus, "", "");
    emailInput.focus();
  }}

  function startCountdown(seconds) {{
    if (timer) {{ clearInterval(timer); timer = null; }}
    leftSec = Math.max(1, parseInt(seconds, 10) || 60);
    sendBtn.disabled = true;
    sendBtn.textContent = leftSec + " 秒后重发";
    timer = setInterval(function () {{
      leftSec -= 1;
      if (leftSec <= 0) {{
        clearInterval(timer);
        timer = null;
        sendBtn.disabled = false;
        sendBtn.textContent = "发送验证码";
        return;
      }}
      sendBtn.textContent = leftSec + " 秒后重发";
    }}, 1000);
  }}

  function postJson(path, body) {{
    return fetch(path, {{
      method: "POST",
      headers: {{
        "Content-Type": "application/json",
        "X-Gate-Token": cfg.token
      }},
      body: JSON.stringify(body || {{}})
    }}).then(function (resp) {{
      return resp.json().catch(function () {{
        return {{ ok: false, message: "本地服务响应异常" }};
      }});
    }});
  }}

  sendBtn.addEventListener("click", function () {{
    var email = emailInput.value.trim();
    if (!email) {{
      setStatus(loginStatus, "请先输入 Evo 账户邮箱", "err");
      emailInput.focus();
      return;
    }}
    sendBtn.disabled = true;
    setStatus(loginStatus, "正在发送验证码…", "");
    postJson("/api/send-code", {{ email: email }}).then(function (res) {{
      if (res.status === "not_whitelisted") {{
        sendBtn.disabled = false;
        showDeny(res.message, true);
        return;
      }}
      if (res.ok) {{
        setStatus(loginStatus, res.message || "验证码已发送，请查收邮件", "ok");
        startCountdown(res.wait || res.retry_after || 60);
        codeInput.focus();
      }} else {{
        sendBtn.disabled = false;
        setStatus(loginStatus, res.message || "发送验证码失败，请稍后重试", "err");
      }}
    }}).catch(function () {{
      sendBtn.disabled = false;
      setStatus(loginStatus, "网络请求失败，请检查网络连接", "err");
    }});
  }});

  loginForm.addEventListener("submit", function (e) {{
    e.preventDefault();
    var email = emailInput.value.trim();
    var code = codeInput.value.trim();
    if (!email) {{
      setStatus(loginStatus, "请输入 Evo 账户邮箱", "err");
      emailInput.focus();
      return;
    }}
    if (!/^\\d{{6}}$/.test(code)) {{
      setStatus(loginStatus, "请输入 6 位数字验证码", "err");
      codeInput.focus();
      return;
    }}
    loginBtn.disabled = true;
    setStatus(loginStatus, "正在验证授信资格…", "");
    postJson("/api/login", {{ email: email, code: code }}).then(function (res) {{
      if (res.ok && res.allowed) {{
        setStatus(loginStatus, "验证通过，正在进入 Evo…", "ok");
        return;
      }}
      loginBtn.disabled = false;
      if (res.status === "not_whitelisted") {{
        showDeny(res.message, true);
        return;
      }}
      setStatus(loginStatus, res.message || "验证失败，请重试", "err");
    }}).catch(function () {{
      loginBtn.disabled = false;
      setStatus(loginStatus, "请求失败，请稍后重试", "err");
    }});
  }});

  function openDownload(statusEl) {{
    postJson("/api/open-download", {{}}).then(function (res) {{
      if (res.ok) {{
        setStatus(statusEl, "已在浏览器中打开正式版 0.8.9 下载页", "ok");
      }} else {{
        setStatus(statusEl, res.message || "无法打开下载页", "err");
      }}
    }}).catch(function () {{
      setStatus(statusEl, "打开下载页失败", "err");
    }});
  }}

  denyDownloadBtn.addEventListener("click", function () {{ openDownload(denyStatus); }});
  loginDownloadBtn.addEventListener("click", function () {{ openDownload(loginStatus); }});
  switchBtn.addEventListener("click", showLogin);
  closeBtn.addEventListener("click", function () {{
    closeBtn.disabled = true;
    postJson("/api/close", {{}}).catch(function () {{}});
  }});
}})();
</script>
</body>
</html>
"""


def _webview2_state():
    try:
        import webview2

        if not webview2.available():
            return False, None
        runtime_dir = webview2.portable_runtime_dir()
        return True, str(runtime_dir) if runtime_dir else None
    except Exception:  # 探测失败按不可用处理
        return False, None


def _has_webview2():
    ok, _ = _webview2_state()
    return ok


def _try_launch_app_shell(url, profile_dir):
    try:
        import app_shell

        return app_shell.launch_app_window(url, profile_dir, size=(480, 560))
    except Exception:  # 独立应用窗失败交给浏览器兜底
        return None


def _wait_process(proc, done_event):
    while proc.is_alive() and not done_event.is_set():
        done_event.wait(0.15)
    if done_event.is_set() and proc.is_alive():
        time.sleep(PROCESS_GRACE_SECONDS)
        proc.terminate()
        proc.join(timeout=3.0)
        if proc.is_alive():
            proc.kill()
            proc.join(timeout=1.0)
        return False
    proc.join(timeout=1.0)
    return not done_event.is_set() and proc.exitcode not in (0, None)


def _wait_shell(shell, done_event):
    deadline = time.monotonic() + SHELL_START_GRACE
    while not done_event.is_set():
        if not shell.is_alive() and time.monotonic() >= deadline:
            break
        done_event.wait(0.2)
    if done_event.is_set():
        time.sleep(PROCESS_GRACE_SECONDS)
        shell.close()
        close_deadline = time.monotonic() + SHELL_START_GRACE
        while shell.is_alive() and time.monotonic() < close_deadline:
            time.sleep(0.1)


def _make_handler(state):
    class GateHandler(http.server.BaseHTTPRequestHandler):
        def log_message(self, _format, *_args):
            return

        def _send_bytes(self, status_code, content_type, body):
            self.send_response(status_code)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.end_headers()
            try:
                self.wfile.write(body)
            except OSError:
                pass

        def _send_json(self, status_code, payload):
            raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self._send_bytes(status_code, "application/json; charset=utf-8", raw)

        def _read_json(self):
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                return None
            if length < 0 or length > MAX_BODY_BYTES:
                return None
            raw = self.rfile.read(length) if length else b"{}"
            try:
                data = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                return None
            return data if isinstance(data, dict) else None

        def _valid_host(self):
            host = (self.headers.get("Host") or "").strip().lower()
            port = self.server.server_address[1]
            return host in (f"127.0.0.1:{port}", f"localhost:{port}", "127.0.0.1", "localhost")

        def _valid_token(self):
            got = self.headers.get(CSRF_HEADER, "")
            return bool(got) and hmac.compare_digest(got, state["token"])

        def do_GET(self):
            if not self._valid_host():
                self._send_json(403, {"ok": False, "message": "无效主机头"})
                return
            if self.path.split("?", 1)[0] != "/":
                self._send_json(404, {"ok": False, "message": "未找到页面"})
                return
            body = state["html"].encode("utf-8")
            self._send_bytes(200, "text/html; charset=utf-8", body)

        def do_POST(self):
            if not self._valid_host() or not self._valid_token():
                self._send_json(403, {"ok": False, "message": "无效请求令牌"})
                return
            route = self.path.split("?", 1)[0]
            data = self._read_json()
            if data is None:
                self._send_json(400, {"ok": False, "message": "请求参数无效"})
                return
            if route == "/api/send-code":
                if state["send_code_fn"] is None:
                    self._send_json(400, {"ok": False, "status": "error", "message": "当前不可发送验证码"})
                    return
                email = str(data.get("email") or "").strip()
                try:
                    ok, info = state["send_code_fn"](email)
                except Exception as exc:  # 捕获异常返回友好错误提示
                    self._send_json(200, {"ok": False, "status": "error", "message": str(exc) or "发送验证码失败"})
                    return
                payload = dict(info) if isinstance(info, dict) else {}
                payload["ok"] = bool(ok)
                if _is_safe_https_url(payload.get("download_url")):
                    with state["lock"]:
                        state["download_url"] = payload["download_url"]
                self._send_json(200, payload)
                return
            if route == "/api/login":
                if state["verify_login_fn"] is None:
                    self._send_json(400, {"ok": False, "status": "error", "message": "当前不可登录验证"})
                    return
                email = str(data.get("email") or "").strip()
                code = str(data.get("code") or "").strip()
                try:
                    decision = state["verify_login_fn"](email, code)
                except Exception as exc:  # 捕获异常避免本地接口报错中断
                    self._send_json(200, {"ok": False, "status": "error", "message": str(exc) or "验证失败"})
                    return
                if _is_safe_https_url(getattr(decision, "download_url", "")):
                    with state["lock"]:
                        state["download_url"] = decision.download_url
                if getattr(decision, "allowed", False):
                    with state["lock"]:
                        state["final_decision"] = decision
                    state["done_event"].set()
                    self._send_json(200, {"ok": True, "allowed": True})
                    return
                self._send_json(200, {
                    "ok": False,
                    "status": getattr(decision, "status", "invalid"),
                    "message": getattr(decision, "message", "验证失败"),
                    "download_url": getattr(decision, "download_url", ""),
                })
                return
            if route == "/api/open-download":
                with state["lock"]:
                    url = state["download_url"]
                if not _is_safe_https_url(url):
                    self._send_json(400, {"ok": False, "message": "下载地址无效"})
                    return
                try:
                    state["open_url"](url)
                except Exception:  # 打开浏览器失败返回错误 JSON
                    self._send_json(500, {"ok": False, "message": "打开下载页失败"})
                    return
                self._send_json(200, {"ok": True})
                return
            if route == "/api/close":
                state["done_event"].set()
                self._send_json(200, {"ok": True})
                return
            self._send_json(404, {"ok": False, "message": "未知接口"})

    return GateHandler


def run_gate_ui(
    initial_decision,
    manifest,
    *,
    send_code_fn,
    verify_login_fn,
    open_url=webbrowser.open,
    show_fallback_dialog=None,
):
    """运行授信内测门控界面并返回最终 GateDecision"""
    fallback = show_native_denial_dialog if show_fallback_dialog is None else show_fallback_dialog
    download_url = str(getattr(initial_decision, "download_url", "") or getattr(manifest, "download_url", "") or "")
    has_wv2, runtime_path = _webview2_state()
    can_login = getattr(initial_decision, "status", "") == "need_login" and manifest is not None
    if not has_wv2 and not can_login:
        fallback(getattr(initial_decision, "message", ""), download_url, open_url=open_url)
        return initial_decision

    token = secrets.token_urlsafe(24)
    done_event = threading.Event()
    state = {
        "token": token,
        "html": _render_gate_html(initial_decision, manifest, token),
        "send_code_fn": send_code_fn,
        "verify_login_fn": verify_login_fn,
        "open_url": open_url,
        "download_url": download_url,
        "final_decision": initial_decision,
        "done_event": done_event,
        "lock": threading.Lock(),
    }
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _make_handler(state))
    thread = threading.Thread(target=server.serve_forever, name="beta-gate-http", daemon=True)
    thread.start()
    try:
        port = server.server_address[1]
        url = f"http://127.0.0.1:{port}/"
        if has_wv2:
            try:
                proc = multiprocessing.Process(target=gate_window_process, args=(url, DEFAULT_TITLE, runtime_path))
                proc.start()
            except OSError:
                proc = None
            if proc is not None:
                crashed = _wait_process(proc, done_event)
                if not crashed:
                    with state["lock"]:
                        return state["final_decision"]
            if not can_login:
                fallback(getattr(initial_decision, "message", ""), download_url, open_url=open_url)
                return initial_decision

        with tempfile.TemporaryDirectory(prefix="evo-beta-gate-", ignore_cleanup_errors=True) as tmpdir:
            shell = _try_launch_app_shell(url, tmpdir)
            if shell is not None:
                _wait_shell(shell, done_event)
            else:
                open_url(url)
                done_event.wait(timeout=FALLBACK_WAIT_SECONDS)
        with state["lock"]:
            return state["final_decision"]
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=1.0)
