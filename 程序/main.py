"""显影：把动画源码渲染成视频。双击“启动渲染工具.bat”运行。"""
import ctypes, io, json, mimetypes, os, re, secrets, shutil, subprocess, sys, tempfile, threading, time, urllib.request, uuid, zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, quote, unquote, urlsplit

import render
from browser import NO_WINDOW, find_browser

HERE = os.path.dirname(os.path.abspath(__file__))
FROZEN = getattr(sys, "frozen", False)


def videos():
    """系统的“视频”文件夹，用户改过位置也能找对。"""
    from ctypes import wintypes
    guid = (ctypes.c_ubyte * 16).from_buffer_copy(uuid.UUID("18989B1D-99B5-455B-841C-AB7C74E4DDFC").bytes_le)
    p = wintypes.LPWSTR()
    if ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(guid), 0, None, ctypes.byref(p)):
        return os.path.join(os.path.expanduser("~"), "Videos")
    path = p.value
    ctypes.windll.ole32.CoTaskMemFree(p)
    return path


if FROZEN:                                                     # 安装版：程序目录只读，数据和成片放到用户自己的位置
    ctypes.windll.kernel32.SetDllDirectoryW(None)
    ROOT = HERE
    DATA = os.environ.get("XIANYING_DATA") or os.path.join(os.environ["LOCALAPPDATA"], "Xianying")
    OUT = os.path.join(videos(), "显影")
else:
    ROOT = os.path.dirname(HERE)
    DATA = os.environ.get("XIANYING_DATA") or os.path.join(ROOT, "数据")
    OUT = os.path.join(ROOT, "成片")
PROJECTS, SETTINGS, RUNNING = os.path.join(DATA, "项目"), os.path.join(DATA, "设置.json"), os.path.join(DATA, "运行中.json")
TOKEN = secrets.token_urlsafe(18)
EXE, FFMPEG = find_browser(), render.find_ffmpeg()
LOCK = threading.RLock()
TYPES = {".js": "text/javascript", ".mjs": "text/javascript", ".css": "text/css", ".html": "text/html", ".htm": "text/html", ".svg": "image/svg+xml",
         ".json": "application/json", ".woff2": "font/woff2", ".woff": "font/woff", ".wasm": "application/wasm", ".mp4": "video/mp4", ".webm": "video/webm", ".gif": "image/gif"}
BRIDGE = """<script>(()=>{let t=0;const say=m=>parent.postMessage(Object.assign({from:'xianying'},m),'*')
const go=()=>{const R=window.__render;if(!R||typeof R.seek!=='function')return ++t<100?setTimeout(go,80):say({type:'plain'})
Promise.resolve(typeof R.ready==='function'?R.ready():R.ready).then(()=>R.start&&R.start()).then(()=>{addEventListener('message',e=>{if(e.source===parent&&e.data&&e.data.to==='xianying')Promise.resolve(R.seek(e.data.t)).finally(()=>say({type:'at'}))});say({type:'hook'})})}
addEventListener('load',go)})()</script>"""


def load_json(p, default):
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def save_json(p, v):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p + ".tmp", "w", encoding="utf-8") as f:
        json.dump(v, f, ensure_ascii=False, indent=1)
    os.replace(p + ".tmp", p)


class App:
    def __init__(self):
        s = load_json(SETTINGS, {})
        self.settings = {"out": s.get("out") or OUT, "speed": s.get("speed"), "ui": s.get("ui") or {}}
        self.history = [h for h in s.get("history", []) if isinstance(h, dict) and "path" in h][:30]
        self.phase, self.project, self.ghosts, self.job, self.result, self.audio, self.message = "empty", None, [], None, None, None, None
        self.seq = 0

    def save(self):
        save_json(SETTINGS, dict(self.settings, history=self.history))

    def state(self):
        with LOCK:
            j = self.job.snapshot() if self.job else None
            return {"phase": self.phase, "project": self.project, "ghosts": len(self.ghosts), "job": j, "result": self.result, "message": self.message, "seq": self.seq,
                    "audio": self.audio and self.audio["name"], "out": self.settings["out"], "speed": self.settings["speed"], "ui": self.settings["ui"],
                    "history": [dict(h, exists=os.path.exists(h["path"])) for h in self.history[:12]],
                    "env": {"browser": bool(EXE), "ffmpeg": bool(FFMPEG), "workers": min(3, max(1, (os.cpu_count() or 4) // 2))}}

    # ---- 项目 ----
    def new(self, name):
        with LOCK:
            if self.phase == "rendering":
                raise ValueError("正在渲染，请先等它完成或取消")
            os.makedirs(PROJECTS, exist_ok=True)
            olds = sorted(d for d in os.listdir(PROJECTS) if re.fullmatch(r"\d{8}-\d{6}-[0-9a-f]{4}", d))
            for d in olds[:-5]:                               # 只保留最近几份源码副本
                shutil.rmtree(os.path.join(PROJECTS, d), ignore_errors=True)
            pid = time.strftime("%Y%m%d-%H%M%S-") + secrets.token_hex(2)
            os.makedirs(os.path.join(PROJECTS, pid))
            self.seq += 1
            self.phase, self.project, self.ghosts, self.result, self.message, self.job = "probing", {"id": pid, "name": name[:120]}, [], None, None, None
            self.audio = None
            return pid

    def folder(self, pid):
        if not re.fullmatch(r"\d{8}-\d{6}-[0-9a-f]{4}", pid or "") or not os.path.isdir(os.path.join(PROJECTS, pid)):
            raise ValueError("找不到这个项目")
        return os.path.join(PROJECTS, pid)

    @staticmethod
    def inside(base, rel):
        p = os.path.normpath(os.path.join(base, *[x for x in re.split(r"[\\/]+", rel) if x not in ("", ".")]))
        if not p.startswith(base + os.sep) or ":" in p[len(base):]:
            raise ValueError("文件路径不合法")
        return p

    def upload(self, pid, rel, data):
        base = self.folder(pid)
        if rel.lower().endswith(".zip") and "/" not in rel:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                items = [i for i in z.infolist() if not i.is_dir()]
                if len(items) > 5000 or sum(i.file_size for i in items) > 2 << 30:
                    raise ValueError("压缩包太大")
                for i in items:
                    name = i.filename
                    if not i.flag_bits & 0x800:                # 老式压缩包的中文文件名
                        try:
                            name = name.encode("cp437").decode("gbk")
                        except UnicodeError:
                            pass
                    self._put(self.inside(base, name), z.read(i))
        else:
            self._put(self.inside(base, rel), data)

    @staticmethod
    def _put(p, data):
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as f:
            f.write(data)

    def open(self, pid):
        base = self.folder(pid)
        pages = []
        for d, _, fs in os.walk(base):
            for f in fs:
                if f.lower().endswith((".html", ".htm", ".svg")):
                    rel = os.path.relpath(os.path.join(d, f), base).replace("\\", "/")
                    pages.append((f.lower().endswith(".svg"), rel.count("/"), f.lower() not in ("index.html", "index.htm"), "node_modules" in rel, rel))
        if not pages:
            raise ValueError("里面没有网页文件（.html）。请让 Claude 给出单个 HTML 文件")
        rel = min(pages, key=lambda p: (p[3], p[0], p[1], p[2], p[4]))[4]
        if rel.lower().endswith(".svg"):                       # 单独的 SVG 动画：铺满画面
            self._put(os.path.join(base, "__svg.html"), ('<!DOCTYPE html><meta charset="utf-8"><style>html,body{margin:0;height:100%;background:#fff}svg{display:block;width:100vw;height:100vh}</style>'
                      + re.sub(r"<\?xml.*?\?>|<!DOCTYPE.*?>", "", open(os.path.join(base, rel), encoding="utf-8", errors="replace").read(), flags=re.S)).encode())
            rel = "__svg.html"
        with LOCK:
            seq = self.seq
            self.project.update(entry=rel, path=f"/{pid}/{quote(rel)}")
        threading.Thread(target=self._probe, args=(seq,), daemon=True).start()

    def _probe(self, seq):
        try:
            if not EXE:
                raise ValueError("没有找到 Chrome 或 Edge 浏览器")
            info, shots = render.probe(EXE, CONTENT + self.project["path"])
            with LOCK:
                if seq == self.seq:
                    self.project.update(info)
                    self.ghosts, self.phase = shots, "ready"
        except Exception as e:
            with LOCK:
                if seq == self.seq:
                    self.phase, self.message = "failed", str(e)

    # ---- 渲染 ----
    def start(self, q):
        with LOCK:
            if self.phase not in ("ready", "done"):
                raise ValueError("动画还没有准备好")
            if not FFMPEG:
                raise ValueError("缺少视频编码器，请重新安装显影" if FROZEN else "缺少视频编码器。请在命令行运行 pip install imageio-ffmpeg，或把 ffmpeg.exe 放进“程序”文件夹")
            num = lambda k, lo, hi: min(hi, max(lo, float(q[k])))
            w, h = (int(num(k, 64, 7680)) // 2 * 2 for k in ("width", "height"))
            fmt = q["format"] if q.get("format") in ("mp4", "gif", "png") else "mp4"
            fps = int(num("fps", 1, 120))
            dur = num("duration", .1, 7200)
            start, end = num("start", 0, dur), num("end", 0, dur)
            if end - start < 1 / fps:
                raise ValueError("结束时间要晚于开始时间")
            level = q.get("quality", "high")
            hook = bool(self.project.get("hook"))
            many = APP.state()["env"]["workers"]
            if w * h > 5_000_000:
                many = min(many, 2)
            o = {"width": w, "height": h, "fps": fps, "format": fmt, "start": start, "end": end, "duration": dur, "hook": hook,
                 "base": 720 if q.get("big") else 1080, "crf": {"small": 23, "high": 16, "max": 12}.get(level, 16), "lossless": fmt == "png" or level == "max",
                 "hide": str(q.get("hide", ""))[:500], "workers": many if hook else 1, "audio": self.audio["path"] if self.audio and fmt == "mp4" else None,
                 "volume": min(2, max(0, float(q.get("volume", 1))))}
            out = self.settings["out"]
            os.makedirs(out, exist_ok=True)
            name = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', " ", str(q.get("name") or "动画")).strip(" .")[:80] or "动画"
            ext, n = {"mp4": ".mp4", "gif": ".gif", "png": " 图片序列"}[fmt], 1
            while os.path.exists(target := os.path.join(out, name + (f" {n}" if n > 1 else "") + ext)):
                n += 1
            self.result, self.message, self.phase = None, None, "rendering"
            self.job = render.Job(EXE, FFMPEG, CONTENT + self.project["path"], o, target)
            self.job.start()
        threading.Thread(target=self._watch, args=(self.job, o, target), daemon=True).start()

    def _watch(self, job, o, target):
        keep = ctypes.windll.kernel32.SetThreadExecutionState
        keep(0x80000001)                                       # 渲染期间不让电脑睡眠
        while job.state not in ("done", "error", "cancelled"):
            time.sleep(.15)
        keep(0x80000000)
        with LOCK:
            if self.job is not job:
                return
            if job.state == "done":
                size = os.path.getsize(target) if os.path.isfile(target) else sum(e.stat().st_size for e in os.scandir(target))
                took = max(.1, job.t1 - job.t0)
                self.result = {"id": secrets.token_hex(4), "path": target, "name": os.path.basename(target), "size": size, "took": round(took), "frames": job.total,
                               "width": o["width"], "height": o["height"], "fps": o["fps"], "seconds": round(job.total / o["fps"], 2), "format": o["format"],
                               "when": time.strftime("%m-%d %H:%M"), "logs": job.logs[:10]}
                self.history = [self.result] + self.history[:29]
                if job.total >= 60:                            # 记住这台电脑的速度，下次开始前就能估时
                    self.settings["speed"] = round(job.total * o["width"] * o["height"] / 1e6 / took / o["workers"], 2)
                self.phase = "done"
                self.save()
            else:
                if o["format"] == "png" and os.path.isdir(target):
                    shutil.rmtree(target, ignore_errors=True)  # 没渲染完的图片序列，文件夹是本次新建的
                self.phase = "ready"
                self.message = job.error if job.state == "error" else None

    def reveal(self, hid, play):
        h = next((x for x in self.history if x.get("id") == hid), None)
        if not h or not os.path.exists(h["path"]):
            raise ValueError("文件已经不在原来的位置了")
        if play:
            os.startfile(h["path"])
        else:
            subprocess.Popen(["explorer", "/select,", os.path.normpath(h["path"])])

    def pick(self):
        fd, answer = tempfile.mkstemp(prefix="xianying-")      # 对话框在单独的进程里弹出，用临时文件带回结果
        os.close(fd)
        try:
            subprocess.run([sys.executable] + ([] if FROZEN else ["-B", os.path.abspath(__file__)]) + ["--pick", answer, self.settings["out"]], creationflags=NO_WINDOW)
            p = open(answer, encoding="utf-8").read()
        finally:
            os.remove(answer)
        if p:
            self.settings["out"] = os.path.normpath(p)
            self.save()


APP = App()


class Base(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def reply(self, body=b"", kind="application/json", code=200, extra=()):
        if not isinstance(body, bytes):
            body = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", kind + ("; charset=utf-8" if kind == "text/plain" or "json" in kind else ""))
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        for k, v in extra:
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def send_file(self, p, inject=False):
        if not os.path.isfile(p):
            return self.reply(b"", "text/plain", 404)
        kind = TYPES.get(os.path.splitext(p)[1].lower()) or mimetypes.guess_type(p)[0] or "application/octet-stream"
        if kind == "text/html" and self.server.RequestHandlerClass is Content:
            head = open(p, "rb").read(4096)
            if b"charset" not in head.lower() and not head.startswith((b"\xff\xfe", b"\xfe\xff")):
                kind += "; charset=utf-8"                      # 源码没写编码时按 UTF-8 显示，避免中文乱码
        if inject:
            s = open(p, "rb").read()
            m = re.search(rb"<head[^>]*>|<html[^>]*>|<!doctype[^>]*>", s, re.I)
            at = m.end() if m else 0
            return self.reply(s[:at] + BRIDGE.encode() + s[at:], kind)
        size = os.path.getsize(p)
        a, b, r = 0, size - 1, re.fullmatch(r"bytes=(\d*)-(\d*)", self.headers.get("Range") or "")
        if r and (r[1] or r[2]) and size:
            a, b = (int(r[1]), min(size - 1, int(r[2]) if r[2] else size - 1)) if r[1] else (max(0, size - int(r[2])), size - 1)
            if a > b:
                return self.reply(b"", "text/plain", 416, [("Content-Range", f"bytes */{size}")])
        self.send_response(206 if r else 200)
        self.send_header("Content-Type", kind + ("; charset=utf-8" if kind == "text/css" or kind.endswith("javascript") else ""))
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(b - a + 1 if size else 0))
        if r:
            self.send_header("Content-Range", f"bytes {a}-{b}/{size}")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if self.command == "HEAD":
            return
        with open(p, "rb") as f:
            f.seek(a)
            left = b - a + 1
            while left > 0 and (d := f.read(min(left, 1 << 18))):
                self.wfile.write(d)
                left -= len(d)

    def local(self):
        return (self.headers.get("Host") or "") == f"127.0.0.1:{self.server.server_port}"


class Content(Base):
    """动画网页自己的地址，和工具界面分开，网页脚本碰不到工具的接口。"""

    def do_GET(self):
        try:
            if not self.local():
                return self.reply(b"", "text/plain", 403)
            u = urlsplit(self.path)
            p = App.inside(PROJECTS, unquote(u.path))
            self.send_file(p, "xianying-preview" in u.query and p.lower().endswith((".html", ".htm")))
        except ValueError:
            self.reply(b"", "text/plain", 404)
        except OSError:
            self.close_connection = True

    do_HEAD = do_GET


class Control(Base):
    def do_GET(self):
        self.route()

    def do_POST(self):
        self.route()

    def route(self):
        try:
            u = urlsplit(self.path)
            q = {k: v[0] for k, v in parse_qs(u.query).items()}
            n = int(self.headers.get("Content-Length") or 0)
            if not self.local():
                self.close_connection = True
                return self.reply(b"", "text/plain", 403)
            if self.command == "GET" and u.path in ("/", "/app.js", "/style.css"):
                return self.send_file(os.path.join(HERE, "界面", {"/": "index.html"}.get(u.path, u.path[1:])))
            if not secrets.compare_digest(q.get("k", "").encode(), TOKEN.encode()):
                self.close_connection = True
                return self.reply({"error": "请从启动文件重新打开工具"}, code=403)
            if n > 1 << 30:
                self.close_connection = True
                return self.reply({"error": "文件超过 1 GB"}, code=413)
            body = self.rfile.read(n) if n else b""
            fn = getattr(self, f"{self.command.lower()}_{u.path[5:]}", None) if u.path.startswith("/api/") else None
            if not fn:
                return self.reply({"error": "没有这个接口"}, code=404)
            r = fn(q, body)
            if r is not False:
                self.reply(r if r is not None else {"ok": True})
        except (ValueError, KeyError, OSError, zipfile.BadZipFile) as e:
            if isinstance(e, ConnectionError):
                self.close_connection = True
                return
            self.reply({"error": "压缩包打不开" if isinstance(e, zipfile.BadZipFile) else str(e)}, code=400)

    # 读取
    def get_state(self, q, b):
        return dict(APP.state(), content=CONTENT)

    def image(self, d):
        if not d:
            self.reply(b"", "text/plain", 404)
        else:
            self.reply(d, "image/png" if d[:4] == b"\x89PNG" else "image/jpeg")
        return False

    def get_ghost(self, q, b):
        i = int(q["i"])
        return self.image(APP.ghosts[i] if 0 <= i < len(APP.ghosts) else None)

    def get_cell(self, q, b):
        return self.image(APP.job and APP.job.cells.get(int(q["i"])))

    def get_frame(self, q, b):
        return self.image(APP.job and APP.job.latest)

    def get_video(self, q, b):
        h = next((x for x in APP.history if x.get("id") == q.get("id")), None)
        self.send_file(h["path"] if h else "")
        return False

    def get_spec(self, q, b):
        self.send_file(os.path.join(ROOT, "给 Claude 的源码要求.md"))
        return False

    # 操作
    def post_new(self, q, b):
        return {"id": APP.new(q.get("name", "动画"))}

    def post_upload(self, q, b):
        APP.upload(q["id"], q["path"], b)

    def post_open(self, q, b):
        try:
            APP.open(q["id"])
        except ValueError as e:
            APP.phase, APP.message = "failed", str(e)

    def post_render(self, q, b):
        APP.start(json.loads(b))

    def post_cancel(self, q, b):
        if APP.job:
            APP.job.cancel()

    def post_back(self, q, b):
        with LOCK:
            if APP.phase == "done":
                APP.phase, APP.job, APP.result, APP.message = "ready", None, None, None

    def post_close(self, q, b):
        with LOCK:
            if APP.phase != "rendering":
                APP.seq += 1
                APP.phase, APP.project, APP.ghosts, APP.job, APP.result, APP.message, APP.audio = "empty", None, [], None, None, None, None

    def post_audio(self, q, b):
        if not b:
            APP.audio = None
            return
        ext = os.path.splitext(q.get("name", ""))[1].lower()
        if ext not in (".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac", ".opus"):
            raise ValueError("请选择音频文件，例如 mp3、wav 或 m4a")
        p = os.path.join(APP.folder(APP.project["id"]), "__audio" + ext)
        APP._put(p, b)
        APP.audio = {"path": p, "name": q["name"][:120]}

    def post_ui(self, q, b):
        v = json.loads(b)
        if isinstance(v, dict) and len(b) < 4000:
            APP.settings["ui"] = v
            APP.save()

    def post_pick(self, q, b):
        APP.pick()

    def post_reveal(self, q, b):
        APP.reveal(q["id"], q.get("play") == "1")

    def post_window(self, q, b):
        threading.Thread(target=open_window, daemon=True).start()


def serve(cls):
    s = ThreadingHTTPServer(("127.0.0.1", 0), cls)
    s.daemon_threads = True
    threading.Thread(target=s.serve_forever, daemon=True).start()
    return s, f"http://127.0.0.1:{s.server_port}"


def alert(text):
    ctypes.windll.user32.MessageBoxW(0, text, "显影", 0x40)


def open_window():
    """用浏览器的应用模式打开独立窗口；窗口关闭后返回。"""
    p = subprocess.Popen([EXE, f"--app={CONTROL}/?k={TOKEN}", f"--user-data-dir={os.path.join(DATA, '窗口')}", "--no-first-run", "--no-default-browser-check",
                          "--window-size=1360,860", "--disable-extensions", "--disable-features=Translate"])
    p.wait()


def pick_dialog(answer, start):
    import tkinter
    from tkinter import filedialog
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass
    r = tkinter.Tk()
    r.withdraw()
    r.attributes("-topmost", 1)
    while start and not os.path.isdir(start) and os.path.dirname(start) != start:
        start = os.path.dirname(start)
    with open(answer, "w", encoding="utf-8") as f:
        f.write(filedialog.askdirectory(parent=r, initialdir=start, title="视频保存到哪里") or "")


def main():
    global CONTENT, CONTROL
    if len(sys.argv) == 4 and sys.argv[1] == "--pick":
        return pick_dialog(sys.argv[2], sys.argv[3])
    test = sys.argv[2] if len(sys.argv) == 3 and sys.argv[1] == "--test" else None      # 测试模式：地址写进这个文件，文件删除就退出
    if not test:
        ctypes.windll.kernel32.CreateMutexW(None, False, "XianyingRunning")             # 安装程序据此提醒先关闭工具
    old = load_json(RUNNING, None)
    if old and not test:                                       # 已经开着就把窗口再叫出来
        try:
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            opener.open(urllib.request.Request(f"{old['url']}/api/window?k={old['k']}", b"", method="POST"), timeout=3)
            return
        except Exception:
            pass
    if not EXE:
        return alert("没有找到 Chrome 或 Edge 浏览器，请先安装其中一个。")
    c, CONTENT = serve(Content)
    s, CONTROL = serve(Control)
    if test:
        save_json(test, {"url": CONTROL, "k": TOKEN})
        while os.path.exists(test):
            time.sleep(.2)
    else:
        save_json(RUNNING, {"url": CONTROL, "k": TOKEN})
        open_window()
    if APP.job:
        APP.job.cancel()
        for _ in range(100):
            if APP.job.state in ("done", "error", "cancelled"):
                break
            time.sleep(.1)
    if not test:
        try:
            os.remove(RUNNING)
        except OSError:
            pass


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        alert(f"工具没能启动：{e}")
        raise
