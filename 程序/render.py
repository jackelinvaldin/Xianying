"""渲染核心：识别动画、并行逐帧截图、按顺序送进编码器。"""
import collections, os, re, shutil, subprocess, sys, threading, time

from browser import NO_WINDOW, Browser, PageError

HERE = os.path.dirname(os.path.abspath(__file__))
CELLS = 24                      # 界面底部胶片的格数
PREROLL = 1.0                   # 每段开始前先空跑 1 秒，让淡入淡出接得上
BUDGET = 500 * 1024 * 1024      # 等待编码的画面最多占用的内存


def find_ffmpeg():
    p = os.path.join(HERE, "ffmpeg.exe")
    if os.path.isfile(p):
        return p
    p = shutil.which("ffmpeg")
    if p:
        return p
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return None


def make_shim(epoch):
    src = open(os.path.join(HERE, "shim.js"), encoding="utf-8").read()
    return src.replace("__EPOCH__", str(int(epoch))).replace("__SEED__", "20260101")


def layout(o):
    """输出像素 -> 页面布局尺寸与像素比。布局不随清晰度变化，4K 只是更细腻。"""
    w, h = o["width"], o["height"]
    base = o.get("base") or 1080
    ratio = min(w, h) / base
    return round(w / ratio), round(h / ratio), ratio


def hide_css(selector):
    s = re.sub(r"[{}<>]", "", selector or "").strip().strip(",")
    return s + "{visibility:hidden!important}" if s else ""


def probe(exe, url, w=1920, h=1080):
    """打开动画看一遍：时长、章节、报错，以及铺在胶片上的底片。"""
    b = Browser(exe, make_shim(time.time() * 1000))
    try:
        b.size(w, h, .25)
        ok = b.open(url)
        info = b.eval("__vt.info()")
        info["ready"], dur, shots = bool(ok), info["duration"], []
        if dur and (info["hook"] or dur <= 40):
            at = 0
            for i in range(CELLS):
                t = (i + .5) * dur / CELLS
                if not info["hook"]:
                    n = int(t * 12)
                    b.eval(f"__vt.run({at},{n},12)", 60)
                    at = n
                b.eval(f"__vt.step({t * 1000})")
                shots.append(b.shot("jpeg", 78))
        else:
            b.eval("__vt.run(0,20,20)")
            shots.append(b.shot("jpeg", 78))
        info["logs"] = b.logs
        return info, shots
    finally:
        b.close()


class Cancelled(Exception):
    pass


class Job:
    def __init__(self, exe, ffmpeg, url, o, target):
        self.exe, self.ffmpeg, self.url, self.o, self.target = exe, ffmpeg, url, o, target
        self.fps = o["fps"]
        self.first = round(o["start"] * self.fps)
        self.total = max(1, round(o["end"] * self.fps) - self.first)
        self.workers = o["workers"]
        self.cond = threading.Condition()
        self.frames, self.bytes, self.next = {}, 0, 0        # next：编码器等着的那一帧
        size = max(6, round(self.fps * 3)) if o["hook"] else max(6, self.fps // 2)
        self.chunks = collections.deque((a, min(self.total, a + size)) for a in range(0, self.total, size))
        self.state, self.error, self.stop = "starting", None, False
        self.done, self.captured, self.t0, self.t1, self.marks = 0, 0, time.time(), None, collections.deque(maxlen=400)
        self.latest, self.latest_no = None, 0
        dur = o["duration"]
        self.cell_of = lambda n: min(CELLS - 1, int((self.first + n) / self.fps / dur * CELLS))
        self.cells, self.cell_no = {}, [0] * CELLS
        self.cell_total, self.cell_done = [0] * CELLS, [0] * CELLS
        for n in range(self.total):
            self.cell_total[self.cell_of(n)] += 1
        self.browsers, self.enc, self.enc_log, self.logs = [], None, collections.deque(maxlen=12), []
        self.shim = make_shim(self.t0 * 1000)

    # ---- 对外 ----
    def start(self):
        threading.Thread(target=self._main, daemon=True).start()

    def cancel(self):
        with self.cond:
            self.stop = True
            self.cond.notify_all()

    def snapshot(self):
        with self.cond:
            m, rate = self.marks, 0
            if len(m) > 8 and m[-1] > m[0]:
                rate = (len(m) - 1) / (m[-1] - m[0])
            left = (self.total - self.captured) / rate if rate else None
            return {"state": self.state, "done": self.done, "captured": self.captured, "total": self.total, "rate": round(rate, 1),
                    "eta": left and round(left), "elapsed": round((self.t1 or time.time()) - self.t0), "frame": self.latest_no, "workers": self.workers,
                    "cells": [[self.cell_no[i], round(self.cell_done[i] / self.cell_total[i], 3) if self.cell_total[i] else -1] for i in range(CELLS)]}

    # ---- 内部 ----
    def _fail(self, e):
        with self.cond:
            if not self.error and not self.stop:
                self.error = str(e) or type(e).__name__
            self.stop = True
            self.cond.notify_all()

    def _main(self):
        part = None
        try:
            if self.o["format"] == "png":
                os.makedirs(self.target)
            else:
                root, ext = os.path.splitext(self.target)
                part = root + ".未完成" + ext
                self._encoder(part)
            ts = [threading.Thread(target=self._worker, args=(i,), daemon=True) for i in range(self.workers)]
            for t in ts:
                t.start()
            self._write()
            for t in ts:
                t.join(30)
            if self.enc:
                self.state = "finishing"
                self.enc.stdin.close()
                while self.enc.poll() is None:
                    if self.stop:
                        raise Cancelled
                    time.sleep(.1)
                if self.enc.returncode:
                    raise PageError("视频编码失败：" + " ".join(self.enc_log)[-400:])
                os.replace(part, self.target)
            self.t1 = time.time()
            self.state = "done"
        except Exception as e:
            if not isinstance(e, Cancelled):
                self._fail(e)
            with self.cond:
                self.stop = True
                self.cond.notify_all()
            if self.enc and self.enc.poll() is None:
                self.enc.kill()
                self.enc.wait()
            for t in list(locals().get("ts") or []):
                t.join(20)
            if part and os.path.exists(part):
                try:
                    os.remove(part)
                except OSError:
                    pass
            self.t1 = time.time()
            self.state = "error" if self.error else "cancelled"

    def _encoder(self, out):
        o, w, h = self.o, self.o["width"], self.o["height"]
        a = [self.ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-f", "image2pipe", "-framerate", str(self.fps),
             "-c:v", "png" if o["lossless"] else "mjpeg", "-i", "-"]
        if o["format"] == "gif":
            a += ["-vf", f"scale={w}:{h}:flags=lanczos,split[a][b];[a]palettegen=stats_mode=single[p];[b][p]paletteuse=new=1:dither=sierra2_4a", "-loop", "0"]
        else:
            sound = o.get("audio")
            if sound:
                a += ["-ss", str(self.first / self.fps), "-i", sound, "-map", "0:v:0", "-map", "1:a:0",
                      "-af", f"volume={o['volume']},apad", "-c:a", "aac", "-b:a", "192k"]
            a += ["-vf", f"scale={w}:{h}:flags=lanczos:out_color_matrix=bt709:out_range=tv,format=yuv420p,setparams=color_primaries=bt709:color_trc=bt709:colorspace=bt709:range=tv", "-c:v", "libx264", "-preset", "veryfast",
                  "-crf", str(o["crf"]), "-x264-params", "aq-mode=3", "-profile:v", "high", "-colorspace", "bt709", "-color_primaries", "bt709",
                  "-color_trc", "bt709", "-color_range", "tv", "-movflags", "+faststart", "-t", f"{self.total / self.fps:.6f}"]
        # 编码让出一点优先级，保证界面和截图流畅
        self.enc = subprocess.Popen(a + [out], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, creationflags=NO_WINDOW | 0x4000)
        threading.Thread(target=lambda: [self.enc_log.append(x.decode("utf-8", "replace").strip()) for x in self.enc.stderr], daemon=True).start()

    def _write(self):
        for n in range(self.total):
            with self.cond:
                while n not in self.frames and not self.stop:
                    self.cond.wait(1)
                if self.stop:
                    raise Cancelled
                d = self.frames.pop(n)
                self.bytes -= len(d)
                self.next = n + 1
                self.cond.notify_all()
            if self.enc:
                try:
                    self.enc.stdin.write(d)
                except OSError:
                    time.sleep(.3)
                    if self.stop:
                        raise Cancelled
                    raise PageError("视频编码中断：" + " ".join(self.enc_log)[-400:])
            else:
                with open(os.path.join(self.target, f"{n + 1:06d}.png"), "wb") as f:
                    f.write(d)
            with self.cond:
                self.done = n + 1

    def _store(self, n, end, d):
        with self.cond:
            # 内存快满时，只有编码器正等着的那一段可以继续
            while self.bytes > BUDGET and not self.stop and not (n <= self.next < end or self.next == n):
                self.cond.wait(1)
            if self.stop:
                raise Cancelled
            self.frames[n] = d
            self.bytes += len(d)
            self.captured += 1
            self.marks.append(time.time())
            self.state = "rendering"
            c = self.cell_of(n)
            self.cell_done[c] += 1
            if self.cell_no[c] == 0 or (self.cell_no[c] == 1 and self.cell_done[c] * 2 >= self.cell_total[c]):
                self.cells[c] = d
                self.cell_no[c] += 1
            if self.captured % max(1, self.workers * 4) == 1 or self.captured == self.total:
                self.latest = d
                self.latest_no += 1
            self.cond.notify_all()

    def _worker(self, k):
        tries, resume = 0, None
        while not self.stop:
            b = None
            try:
                w, h, ratio = layout(self.o)
                b = Browser(self.exe, self.shim)
                with self.cond:
                    self.browsers.append(b)
                b.size(w, h, ratio)
                if not b.open(self.url, hide_css(self.o.get("hide"))):
                    raise PageError("动画一直没有准备好（等了 30 秒）")
                kind = "png" if self.o["lossless"] else "jpeg"
                pos = 0                                         # 网页已经走到的绝对帧号
                while True:
                    with self.cond:
                        if self.stop:
                            return
                        if resume is None:
                            if not self.chunks:
                                return
                            resume = self.chunks.popleft()
                    a, e = resume
                    fa = self.first + a
                    begin = max(0, fa - round(PREROLL * self.fps)) if self.o["hook"] else pos
                    if pos == fa:
                        begin = fa
                    while begin < fa:                            # 分批快进，随时可以取消
                        m = min(fa, begin + 60)
                        b.eval(f"__vt.run({begin},{m},{self.fps})", 90)
                        begin = m
                        if self.stop:
                            return
                    for n in range(a, e):
                        b.eval(f"__vt.step({(self.first + n) * 1000 / self.fps!r})")
                        self._store(n, e, b.shot(kind))
                        resume = (n + 1, e) if n + 1 < e else None
                        pos = self.first + n + 1
            except Cancelled:
                return
            except Exception as err:
                tries += 1
                if tries > 2 or self.stop:
                    self._fail(err)
                    return
            finally:
                if b:
                    with self.cond:
                        self.logs += [x for x in b.logs if x not in self.logs][:10]
                    b.close()
