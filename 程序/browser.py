"""无头浏览器控制：用标准库直接和 Chrome / Edge 的调试接口通信。"""
import base64, json, os, shutil, socket, struct, subprocess, tempfile, time, urllib.request

NO_WINDOW = 0x08000000


def find_browser():
    roots = [os.environ.get(k) for k in ("ProgramFiles", "ProgramFiles(x86)", "LocalAppData")]
    for tail in (r"Google\Chrome\Application\chrome.exe", r"Microsoft\Edge\Application\msedge.exe"):
        for r in roots:
            if r and os.path.isfile(os.path.join(r, tail)):
                return os.path.join(r, tail)
    return None


class PageError(Exception):
    pass


class WebSocket:
    def __init__(self, port, path):
        self.s = socket.create_connection(("127.0.0.1", port), 15)
        self.s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        key = base64.b64encode(os.urandom(16)).decode()
        self.s.sendall((f"GET {path} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                        f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n").encode())
        self.f = self.s.makefile("rb", 1 << 20)
        if b"101" not in self.f.readline():
            raise PageError("浏览器拒绝了连接")
        while self.f.readline() not in (b"\r\n", b""):
            pass

    def send(self, text, op=1):
        d = text if isinstance(text, bytes) else text.encode()
        n, m = len(d), os.urandom(4)
        head = bytes([0x80 | op]) + (bytes([0x80 | n]) if n < 126 else b"\xfe" + struct.pack(">H", n) if n < 65536 else b"\xff" + struct.pack(">Q", n))
        mask = (m * (n // 4 + 1))[:n]
        body = (int.from_bytes(d, "big") ^ int.from_bytes(mask, "big")).to_bytes(n, "big") if n else b""
        self.s.sendall(head + m + body)

    def _read(self, n):
        d = self.f.read(n)
        if d is None or len(d) < n:
            raise PageError("浏览器意外退出")
        return d

    def recv(self, timeout):
        self.s.settimeout(timeout)
        parts = []
        while True:
            a, b = self._read(2)
            n = b & 127
            if n == 126:
                n = struct.unpack(">H", self._read(2))[0]
            elif n == 127:
                n = struct.unpack(">Q", self._read(8))[0]
            d, op = self._read(n), a & 15
            if op == 8:
                raise PageError("浏览器意外退出")
            if op == 9:
                self.send(d, 10)
                continue
            if op == 10:
                continue
            parts.append(d)
            if a & 0x80:
                return parts[0] if len(parts) == 1 else b"".join(parts)


class Browser:
    """一个无头浏览器进程和其中的一个页面。"""

    def __init__(self, exe, shim):
        self.shim, self.logs, self.id, self.ws = shim, [], 0, None
        self.profile = tempfile.mkdtemp(prefix="xianying-")
        self.p = subprocess.Popen(
            [exe, "--headless=new", "--remote-debugging-port=0", f"--user-data-dir={self.profile}", "--no-first-run",
             "--no-default-browser-check", "--disable-extensions", "--hide-scrollbars", "--mute-audio", "--use-angle=d3d11",
             "--force-color-profile=srgb", "--autoplay-policy=no-user-gesture-required", "--disable-background-timer-throttling",
             "--disable-renderer-backgrounding", "--disable-backgrounding-occluded-windows", "--disable-features=CalculateNativeWinOcclusion",
             "--window-size=1280,720", "about:blank"],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=NO_WINDOW)
        try:
            self._connect()
        except Exception:
            self.close()
            raise

    def _connect(self):
        mark, port, end = os.path.join(self.profile, "DevToolsActivePort"), None, time.time() + 25
        while time.time() < end:
            try:
                port = int(open(mark).read().split()[0])
                pages = json.load(urllib.request.build_opener(urllib.request.ProxyHandler({})).open(f"http://127.0.0.1:{port}/json", timeout=5))
                page = next(p for p in pages if p["type"] == "page")
                break
            except (OSError, ValueError, IndexError, StopIteration):
                time.sleep(.08)
        else:
            raise PageError("无头浏览器没能启动")
        self.ws = WebSocket(port, page["webSocketDebuggerUrl"].split(str(port), 1)[1])
        for m in ("Page.enable", "Runtime.enable", "Log.enable"):
            self.call(m)
        self.call("Page.addScriptToEvaluateOnNewDocument", {"source": self.shim})

    def call(self, method, params=None, timeout=60):
        self.id += 1
        me = self.id
        self.ws.send(json.dumps({"id": me, "method": method, "params": params or {}}))
        quick = b'{"id":%d,"result":{"data":"' % me
        while True:
            try:
                m = self.ws.recv(timeout)
            except (socket.timeout, TimeoutError):
                raise PageError("页面长时间没有响应")
            except OSError:
                raise PageError("浏览器意外退出")
            if m.startswith(quick):                      # 截图数据很大，跳过 JSON 解析
                return base64.b64decode(memoryview(m)[len(quick):m.rindex(b'"')])
            d = json.loads(m)
            if d.get("id") == me:
                if "error" in d:
                    raise PageError(d["error"].get("message", "浏览器接口出错"))
                return d["result"]
            self._event(d)

    def _event(self, d):
        m, p = d.get("method"), d.get("params", {})
        text = None
        if m == "Runtime.exceptionThrown":
            e = p["exceptionDetails"]
            text = (e.get("exception") or {}).get("description") or e.get("text")
        elif m == "Runtime.consoleAPICalled" and p.get("type") == "error":
            text = " ".join(str(a.get("value", a.get("description", ""))) for a in p.get("args", []))
        elif m == "Log.entryAdded" and p["entry"].get("level") == "error" and "favicon" not in p["entry"].get("url", ""):
            text = p["entry"]["text"] + " " + p["entry"].get("url", "")
        elif m == "Page.javascriptDialogOpening":
            self.ws.send(json.dumps({"id": 0, "method": "Page.handleJavaScriptDialog", "params": {"accept": True}}))
        if text and len(self.logs) < 40 and text[:600] not in self.logs:
            self.logs.append(text[:600])

    def eval(self, code, timeout=60):
        r = self.call("Runtime.evaluate", {"expression": code, "awaitPromise": True, "returnByValue": True}, timeout)
        if "exceptionDetails" in r:
            e = r["exceptionDetails"]
            raise PageError((e.get("exception") or {}).get("description") or e.get("text") or "脚本出错")
        return r["result"].get("value")

    def size(self, w, h, ratio):
        self.call("Emulation.setDeviceMetricsOverride", {"width": w, "height": h, "deviceScaleFactor": ratio, "mobile": False})

    def open(self, url, css=""):
        r = self.call("Page.navigate", {"url": url})
        if r.get("errorText"):
            raise PageError("打不开这个网页：" + r["errorText"])
        for _ in range(300):
            if self.eval("location.href!=='about:blank'&&!!window.__vt&&document.readyState!=='loading'"):
                break
            time.sleep(.05)
        if css:
            self.eval(f"document.documentElement.append(Object.assign(document.createElement('style'),{{textContent:{json.dumps(css)}}}))&&0")
        return self.eval("__vt.boot(30000)", 60)

    def shot(self, kind="jpeg", quality=96):
        p = {"format": kind, "optimizeForSpeed": True}
        if kind == "jpeg":
            p["quality"] = quality
        return self.call("Page.captureScreenshot", p)

    def close(self):
        try:
            if self.ws:
                self.ws.send(json.dumps({"id": 10 ** 9, "method": "Browser.close"}))
                self.p.wait(3)
        except Exception:
            pass
        if self.p.poll() is None:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(self.p.pid)], capture_output=True, creationflags=NO_WINDOW)
        try:
            self.ws and self.ws.s.close()
        except OSError:
            pass
        for _ in range(12):
            shutil.rmtree(self.profile, ignore_errors=True)
            if not os.path.exists(self.profile):
                break
            time.sleep(.15)
