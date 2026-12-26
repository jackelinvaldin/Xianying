"""使用当前 Python 环境、PyInstaller 和 Inno Setup 重新生成 Windows 安装包。"""
import os, shutil, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(os.path.dirname(HERE), "程序")
PYTHON = sys.executable
if not sys.stdout.isatty():
    sys.stdout.reconfigure(encoding="utf-8")


def find_iscc():
    configured = os.environ.get("INNO_SETUP_DIR")
    if configured:
        return os.path.join(configured, "ISCC.exe")
    path = shutil.which("ISCC.exe")
    if path:
        return path
    for name in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
        base = os.environ.get(name)
        if not base:
            continue
        if name == "LOCALAPPDATA":
            base = os.path.join(base, "Programs")
        candidate = os.path.join(base, "Inno Setup 6", "ISCC.exe")
        if os.path.isfile(candidate):
            return candidate
    return None


iscc = find_iscc()
if not iscc or not os.path.isfile(iscc):
    sys.exit("请安装 Inno Setup 6，并将 INNO_SETUP_DIR 指向 ISCC.exe 所在目录。")
lang = os.path.join(os.path.dirname(iscc), "Languages", "ChineseSimplified.isl")
if not os.path.isfile(lang):
    sys.exit("缺少 Inno Setup 简体中文语言文件 " + lang)

sys.path.insert(0, SRC)
sys.dont_write_bytecode = True
from render import find_ffmpeg

work = sys.argv[1] if len(sys.argv) > 1 else tempfile.mkdtemp(prefix="xianying-build-")
os.makedirs(work, exist_ok=True)
ff = os.path.join(work, "ffmpeg.exe")
encoder = find_ffmpeg()
if not encoder:
    sys.exit("未找到 FFmpeg。请运行 python -m pip install imageio-ffmpeg。")
shutil.copyfile(encoder, ff)
data = [(os.path.join(SRC, "shim.js"), "."), (os.path.join(SRC, "界面"), "界面"), (os.path.join(os.path.dirname(HERE), "给 Claude 的源码要求.md"), "."), (ff, ".")]
cmd = [PYTHON, "-m", "PyInstaller", "--noconfirm", "--clean", "--windowed", "--onedir", "--noupx", "--name", "Xianying", "--icon", os.path.join(HERE, "app.ico"),
       "--version-file", os.path.join(HERE, "version.txt"), "--paths", SRC, "--distpath", os.path.join(work, "dist"), "--workpath", os.path.join(work, "build"), "--specpath", work]
for m in ("imageio_ffmpeg", "numpy", "PIL", "cv2", "onnxruntime", "webview", "setuptools", "pytest"):
    cmd += ["--exclude-module", m]
for a, b in data:
    cmd += ["--add-data", a + os.pathsep + b]
subprocess.run(cmd + [os.path.join(SRC, "main.py")], check=True, env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1"))
subprocess.run([iscc, "/Q", f"/DDist={os.path.join(work, 'dist', 'Xianying')}", f"/DLang={lang}", os.path.join(HERE, "setup.iss")], check=True)
print("完成：", os.path.join(os.path.dirname(HERE), "安装包"))
