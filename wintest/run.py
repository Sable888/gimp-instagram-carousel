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
open(os.path.join(os.path.dirname(os.path.dirname(plug)), "shortcutsrc"), "w").write('(file-version 1)\n(action "plug-in-instagram-carousel-shuffle" "F9")\n(action "plug-in-instagram-carousel-keep" "F7")\n(action "plug-in-instagram-carousel-add-photos" "F6")\n(action "plug-in-instagram-carousel-new" "F5")\n')
files = []
import numpy as np, tifffile
rng = np.random.default_rng(1); big = os.environ.get("BIG", "1") == "1"
for n in range(1, 9):
    h, w = (4000, 6000) if n not in (3, 6) else (5000, 4000)
    a = np.empty((h, w, 3), np.float32); a[:] = np.array([n * .1, 1 - n * .1, n * .37 % 1], np.float32) ; a += rng.random((h, w, 1), np.float32) * .6
    a[:, :, 0] += np.linspace(0, 2, w, dtype=np.float32); files.append(os.path.join(photos, f"Photo{n}.tif")); tifffile.imwrite(files[-1], a, photometric="rgb")
del a
src = open(os.path.join(here, "..", "instagram_carousel", "instagram_carousel.py"), encoding="utf-8").read()
lf = os.path.join(out, "calls.txt"); tr = os.path.join(out, "trace.txt")
src = src.replace("Gimp.main(", f"import faulthandler\nif '-query' not in sys.argv:\n    pass\nGimp.main(")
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
    p = subprocess.Popen([exe, "--no-splash", "--batch-interpreter", "python-fu-eval", "-b", f"exec(open(r'{here}\\start.py').read())"],
        env=dict(os.environ, RESULT=res, PHOTOS=";".join(files), COUNT="0"), stdin=subprocess.DEVNULL, creationflags=8)
    end = time.time() + 300
    while time.time() < end and "DONE" not in (open(res).read() if os.path.exists(res) else ""): time.sleep(1)
    say(open(res).read(), state(p)); g = wait("Rec. 2020", 10)
    for w in wins("Welcome"): u.PostMessageW(w, 0x10, 0, 0)
    u.ShowWindow(g, 3); time.sleep(2); q = rect(g); pyautogui.click((q[0] + q[2]) // 2, q[1] + 12); time.sleep(1)
    calls = lambda: open(lf).read().split() if os.path.exists(lf) else []
    rnd = __import__("random").Random(5)
    def finish(c, what, secs=130):
        t = time.time()
        while time.time() - t < secs:
            if calls()[c:].count("ok"): return True
            time.sleep(.3)
        say("STUCK:", what, calls()[c:], state(p), "windows", [title(h) for h in wins("") if title(h)][:12]); shot("stuck", True); return False
    begin = time.time(); n = 0
    def shuffle_():
        c = len(calls()); t = time.time(); pyautogui.press("f9"); ok = finish(c, f"shuffle {n}"); time.sleep(.5); return ok, time.time() - t
    def keep(rows):
        c = len(calls()); pyautogui.press("f7"); k = wait("Keep Photos", 40)
        if not k: say("no keep window", state(p)); shot("nokeep", True); return False
        time.sleep(1.5); x = rect(k)
        for r_, down in rows:
            cx, cy = x[2] - 266, x[1] + 194 + 74 * r_
            pyautogui.click(cx, cy); time.sleep(.7)
            if n < 8 and r_ == rows[0][0]: shot("popup", True)
            pyautogui.click(cx, cy + 29 * (1 if down else -1)); time.sleep(.6)
        if n < 8: shot("keep", True)
        pyautogui.hotkey("alt", "h"); ok = finish(c, f"keep {n} {rows}"); time.sleep(.5); return ok
    ok = True
    while ok and time.time() - begin < 110:
        for _ in range(rnd.randint(2, 5)):
            ok, sec = shuffle_(); n += 1
            if not ok: break
        if ok: say(n, f"{sec:.1f}s", state(p)); rows = [(r_, rnd.choice((1, 1, 0))) for r_ in rnd.sample(range(4), 2)]; ok = keep(rows)
    for again in range(2):
        if not ok: break
        pyautogui.press("f5"); k = wait("New Canvas", 30); time.sleep(1.5); pyautogui.press("enter"); time.sleep(7); pyautogui.click((q[0] + q[2]) // 2, q[1] + 12); time.sleep(1)
        pyautogui.click(426, 43); time.sleep(1.5); pyautogui.press("down"); time.sleep(.2); pyautogui.press("down"); time.sleep(.2); pyautogui.press("enter"); k = wait("Add Photos", 30)
        if not k: shot("noadd", True); ok = False; break
        
        say("add window", bool(k)); time.sleep(2)
        pyautogui.hotkey("alt", "b"); b = wait("Choose photos", 20); time.sleep(3); pyautogui.write(" ".join(f'"{f}"' for f in files), interval=0.01); pyautogui.press("enter"); time.sleep(4); shot("add", True)
        c = len(calls()); pyautogui.hotkey("alt", "a"); time.sleep(5); shot("settings", True); pyautogui.press("enter"); t = time.time(); ok = finish(c, "add on new canvas", 200); say("added", ok, f"{time.time() - t:.0f}s", state(p))
        if ok: ok, sec = shuffle_(); say("shuffled", ok)
    lp = os.path.join(os.path.dirname(os.path.dirname(plug)), "instagram-carousel.log")
    say("LOG", open(lp).read()[-900:] if os.path.exists(lp) else "none")
    if os.path.exists(tr): say("TRACE", open(tr).read()[-3000:])
    subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True)
try: main()
except Exception: say(traceback.format_exc()[-1500:]); shot("error")
t = "|".join(lines).replace("\n", "|").replace("%", "%25")
for n_, d in pics[-1:]:
    for k in range(0, min(len(d), 3900 * 6), 3900): print(f"::notice title=pic-{n_}-{k // 3900}::{d[k:k + 3900]}")
for k in range(0, len(t), 3800): print(f"::notice title=windows{k}::" + t[k:k + 3800])
