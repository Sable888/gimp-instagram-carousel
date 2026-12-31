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
        pics[:] = [x for x in pics if x[0] != n]; pics.append((n, base64.b64encode(b.getvalue()).decode()))
def title(h):
    b = ctypes.create_unicode_buffer(300); u.GetWindowTextW(h, b, 300); return b.value

exe = [e for e in glob.glob(r"C:\Program Files\GIMP*\bin\gimp-3*.exe") + glob.glob(os.path.expandvars(r"%LOCALAPPDATA%\Programs\GIMP*\bin\gimp-3*.exe")) if "console" not in e and "debug" not in e and "test" not in e][0]
con = exe.replace("gimp-3", "gimp-console-3")
say(exe, subprocess.run([con, "--version"], capture_output=True, text=True).stdout.strip())
subprocess.run([con, "-i", "--quit"], timeout=300, capture_output=True)
ver = os.listdir(os.path.expandvars(r"%APPDATA%\GIMP"))[0]
plug = os.path.join(os.path.expandvars(r"%APPDATA%\GIMP"), ver, "plug-ins", "instagram_carousel"); os.makedirs(plug, exist_ok=True)
open(os.path.join(os.path.dirname(os.path.dirname(plug)), "shortcutsrc"), "w").write('(file-version 1)\n(action "plug-in-instagram-carousel-add-photos" "F9")\n')
photos = os.path.join(here, "Test photos"); os.makedirs(photos, exist_ok=True)
open(os.path.join(os.path.dirname(os.path.dirname(plug)), "shortcutsrc"), "w").write('(file-version 1)\n(action "plug-in-instagram-carousel-shuffle" "F8")\n(action "plug-in-instagram-carousel-keep" "F7")\n')
files = []
for n in range(1, 9):
    im = Image.effect_noise((6000, 4000) if n not in (3, 6) else (3200, 4000), 60).convert("RGB")
    im = Image.blend(im, Image.new("RGB", im.size, (n * 30, 255 - n * 30, n * 71 % 256)), .7)
    files.append(os.path.join(photos, f"Photo {n}.tif")); im.save(files[-1])
def go(name, source, new):
    say("==", name); src = open(source, encoding="utf-8").read(); lf = os.path.join(out, name + "-calls.txt")
    src = src.replace("    def run_shuffle(self, procedure, _run_mode, image, _drawables, _config, _data):\n", f"    def run_shuffle(self, procedure, _run_mode, image, _drawables, _config, _data):\n        open(r'{lf}', 'a').write('start ')\n")
    src = src.replace("    def cancelled(procedure):\n", f"    def cancelled(procedure):\n        open(r'{lf}', 'a').write('cancelled ')\n").replace("    def success(procedure, notes=()):\n", f"    def success(procedure, notes=()):\n        open(r'{lf}', 'a').write('ok ')\n")
    open(os.path.join(plug, "instagram_carousel.py"), "w", encoding="utf-8").write(src)
    res = os.path.join(out, name + ".txt"); env = dict(os.environ, RESULT=res, PHOTOS=";".join(files), NEW=new)
    p = subprocess.Popen([exe, "--no-splash", "--batch-interpreter", "python-fu-eval", "-b",
        f"exec(open(r'{here}\\start.py').read())"], env=env, stdout=open(os.path.join(out, name + ".log"), "w"), stderr=subprocess.STDOUT)
    end = time.time() + 280
    while time.time() < end and not (os.path.exists(res) and "DONE" in open(res).read()): time.sleep(2)
    say(open(res).read() if os.path.exists(res) else "no result")
    g = wait("Rec. 2020", 10)
    if not g: say("no window"); p.kill(); return
    for w in wins("Welcome"): u.PostMessageW(w, 0x10, 0, 0)
    u.ShowWindow(g, 3); time.sleep(3); q = rect(g); pyautogui.click((q[0] + q[2]) // 2, q[1] + 12); time.sleep(1)
    def seen(): return pyautogui.screenshot().crop((int(q[2] * .25), int(q[3] * .15), int(q[2] * .7), int(q[3] * .9))).convert("L").resize((200, 120))
    from PIL import ImageChops, ImageStat
    lg = os.path.join(out, name + "-calls.txt"); calls = lambda: open(lg).read().replace("\n", " ") if os.path.exists(lg) else ""
    fg = lambda: title(u.GetForegroundWindow())[:40]
    def step(what, act, secs=12):
        a, c = seen(), len(calls()); act(); time.sleep(secs); b = seen()
        say(what, "| change", round(ImageStat.Stat(ImageChops.difference(a, b)).mean[0], 1), "| calls", calls()[c:], "| in front:", fg(), "| gimp enabled", bool(u.IsWindowEnabled(g)))
    f8 = lambda: pyautogui.press("f8")
    def menu():
        pyautogui.press("esc"); pyautogui.click(int(q[2] * .417) if q[2] < 1100 else 427, q[1] + 43 - min(0, q[1])); time.sleep(1.5); shot(name + "-menu", new == "1")
        for _ in range(3): pyautogui.press("down"); time.sleep(.2)
        pyautogui.press("enter")
    step("f8 before keep", f8); step("menu before keep", menu)
    def keep():
        pyautogui.press("f7"); k = wait("Keep Photos", 25); time.sleep(2); say("keep window", bool(k), "in front:", fg()); pyautogui.hotkey("alt", "h")
    step("keep", keep, 15)
    step("f8 after keep", f8); step("menu after keep", menu); step("menu again", menu)
    pyautogui.click((q[0] + q[2]) // 2, q[1] + 12); step("f8 after click", f8); step("f8 again", f8)
    say("messages", [title(h) for h in wins("Message")])
    shot(name + "-end", new == "1")
    subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True); time.sleep(4)
try:
    go("old", os.path.join(here, "v10.py"), "0")
    go("new", os.path.join(here, "..", "instagram_carousel", "instagram_carousel.py"), "1")
except Exception:
    say(traceback.format_exc()[-1500:]); shot("error")
print("::notice title=windows::" + "|".join(lines).replace("\n", "|").replace("%", "%25"))
n, d = next(((n, d) for n, d in pics if n == "new-menu"), pics[-1])
for k in range(0, len(d), 3900):
    if k < 3900 * 8: print(f"::notice title=pic-{n}-{k // 3900}::{d[k:k + 3900]}")
