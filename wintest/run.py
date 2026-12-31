import base64, io, struct, ctypes, glob, os, shutil, subprocess, time, traceback
from ctypes import wintypes
import pyautogui, uiautomation as auto
from PIL import Image
pyautogui.FAILSAFE = False
ctypes.windll.shcore.SetProcessDpiAwareness(2)
u = ctypes.windll.user32
u.WindowFromPoint.argtypes = [wintypes.POINT]; u.WindowFromPoint.restype = wintypes.HWND
u.GetAncestor.restype = wintypes.HWND; u.GetWindow.restype = wintypes.HWND
here = os.path.dirname(os.path.abspath(__file__)); out = os.path.join(here, "out"); os.makedirs(out, exist_ok=True)
lines = []; pics = []
def say(*a): lines.append(" ".join(map(str, a))); print(lines[-1], flush=True)
def wins(title):
    found = []
    def cb(h, _):
        b = ctypes.create_unicode_buffer(300); u.GetWindowTextW(h, b, 300)
        if u.IsWindowVisible(h) and title in b.value: found.append(h)
        return True
    u.EnumWindows(ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)(cb), 0)
    return found
def rect(h):
    r = wintypes.RECT(); u.GetWindowRect(h, ctypes.byref(r)); return r.left, r.top, r.right, r.bottom
def wait(title, secs, skip=()):
    end = time.time() + secs
    while time.time() < end:
        w = [h for h in wins(title) if h not in skip]
        if w: return w[0]
        time.sleep(1)
def visible(h):
    l, t, r, b = rect(h)
    top = u.GetAncestor(u.WindowFromPoint(wintypes.POINT((l + r) // 2, (t + b) // 2)), 2)
    return "VISIBLE" if top == h else "COVERED"
def shot(n, show=False):
    im = pyautogui.screenshot(); im.save(os.path.join(out, n + ".png"))
    if show:
        b = io.BytesIO(); im.convert("L").resize((800, 800 * im.height // im.width)).save(b, "JPEG", quality=30)
        pics.append((n, base64.b64encode(b.getvalue()).decode()))
def title(h):
    b = ctypes.create_unicode_buffer(300); u.GetWindowTextW(h, b, 300); return b.value

exe = [e for e in glob.glob(r"C:\Program Files\GIMP*\bin\gimp-3*.exe") + glob.glob(os.path.expandvars(r"%LOCALAPPDATA%\Programs\GIMP*\bin\gimp-3*.exe")) if "console" not in e and "debug" not in e and "test" not in e][0]
con = exe.replace("gimp-3", "gimp-console-3")
say(exe, subprocess.run([con, "--version"], capture_output=True, text=True).stdout.strip())
subprocess.run([con, "-i", "--quit"], timeout=300, capture_output=True)
ver = os.listdir(os.path.expandvars(r"%APPDATA%\GIMP"))[0]
plug = os.path.join(os.path.expandvars(r"%APPDATA%\GIMP"), ver, "plug-ins", "instagram_carousel"); os.makedirs(plug, exist_ok=True)
open(os.path.join(os.path.dirname(os.path.dirname(plug)), "shortcutsrc"), "w").write('(file-version 1)\n(action "plug-in-instagram-carousel-add-photos" "F9")\n')
import psutil, re
photos = os.path.join(here, "Test photos"); os.makedirs(photos, exist_ok=True)
open(os.path.join(os.path.dirname(os.path.dirname(plug)), "shortcutsrc"), "w").write('(file-version 1)\n(action "plug-in-instagram-carousel-shuffle" "F9")\n(action "plug-in-instagram-carousel-keep" "F7")\n')
files = []
for n in range(1, 9):
    im = Image.effect_noise((3000, 2000) if n not in (3, 6) else (1600, 2000), 60).convert("RGB")
    im = Image.blend(im, Image.new("RGB", im.size, (n * 30, 255 - n * 30, n * 71 % 256)), .7)
    files.append(os.path.join(photos, f"Photo {n}.tif")); im.save(files[-1])
src = open(os.path.join(here, "..", "instagram_carousel", "instagram_carousel.py"), encoding="utf-8").read()
lf = os.path.join(out, "calls.txt"); tr = os.path.join(out, "trace.txt")
src = src.replace("Gimp.main(", f"import faulthandler\nif '-run' in sys.argv:\n    faulthandler.dump_traceback_later(70, file=open(r'{tr}', 'a'))\nGimp.main(")
src = src.replace("    def run_shuffle(self, procedure, _run_mode, image, _drawables, _config, _data):\n", f"    def run_shuffle(self, procedure, _run_mode, image, _drawables, _config, _data):\n        open(r'{lf}', 'a').write('start ')\n")
src = src.replace("    def success(procedure, notes=()):\n", f"    def success(procedure, notes=()):\n        open(r'{lf}', 'a').write('ok ')\n")
open(os.path.join(plug, "instagram_carousel.py"), "w", encoding="utf-8").write(src)
res = os.path.join(out, "res.txt"); u.GetGuiResources = u.GetGuiResources
def state(p):
    try:
        q = psutil.Process(p.pid); h = ctypes.windll.kernel32.OpenProcess(0x400, 0, p.pid)
        kids = [" ".join(os.path.basename(a)[:30] for a in c.cmdline()[:3]) + f" cpu{sum(c.cpu_times()[:2]):.0f}" for c in q.children(recursive=True)]
        return f"handles {q.num_handles()} threads {q.num_threads()} mem {q.memory_info().private // 2**20}MB gdi {u.GetGuiResources(h, 0)}/{u.GetGuiResources(h, 1)} kids {kids}"
    except Exception as e: return repr(e)
def main():
    count = 90
    env = dict(os.environ, RESULT=res, PHOTOS=";".join(files), COUNT=str(count))
    p = subprocess.Popen([exe, "--no-splash", "--batch-interpreter", "python-fu-eval", "-b", f"exec(open(r'{here}\\start.py').read())"],
        env=env, stdout=open(os.path.join(out, "gimp.log"), "w"), stderr=subprocess.STDOUT)
    last, n, seen_at, begin = "", 0, time.time(), time.time()
    while time.time() - begin < 1100:
        time.sleep(1); t = open(res).read() if os.path.exists(res) else ""
        if t != last:
            last, seen_at = t, time.time(); n = t.count("success")
            if n % 10 == 0 or "DONE" in t: say(n, t.strip().splitlines()[-1], state(p))
        if "DONE" in t: break
        if time.time() - seen_at > 100: say("STUCK after", n, state(p)); shot("stuck", True); break
    g = wait("Rec. 2020", 10)
    if g and "DONE" in last:
        for w in wins("Welcome"): u.PostMessageW(w, 0x10, 0, 0)
        u.ShowWindow(g, 3); time.sleep(2); q = rect(g); pyautogui.click((q[0] + q[2]) // 2, q[1] + 12); time.sleep(1)
        calls = lambda: open(lf).read().split()
        for i in range(25):
            c = len(calls()); pyautogui.press("f9"); t = time.time()
            if i in (4, 14):
                while time.time() - t < 80 and calls()[c:].count("ok") < 1: time.sleep(.3)
                time.sleep(1); c = len(calls()); pyautogui.press("f7"); k = wait("Keep Photos", 25); time.sleep(1); pyautogui.hotkey("alt", "h"); t = time.time()
                say("keep window", bool(k))
            while time.time() - t < 80 and calls()[c:].count("ok") < 1: time.sleep(.3)
            time.sleep(.7)
            if calls()[c:].count("ok") < 1: say("GUI STUCK at", i, calls()[c:], state(p)); shot("stuck", True); break
            if i % 6 == 0: say("gui", i, f"{time.time() - t:.1f}s", state(p))
    log = open(os.path.join(out, "gimp.log"), errors="replace").read(); say("log size", len(log), log[-700:])
    if os.path.exists(tr): say("TRACE", open(tr).read()[-1500:])
    subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True)
try: main()
except Exception: say(traceback.format_exc()[-1500:]); shot("error")
t = "|".join(lines).replace("\n", "|").replace("%", "%25")
for k in range(0, len(t), 3800): print(f"::notice title=windows{k}::" + t[k:k + 3800])
