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
photos = os.path.join(here, "Test photos"); os.makedirs(photos, exist_ok=True)
open(os.path.join(os.path.dirname(os.path.dirname(plug)), "shortcutsrc"), "w").write('(file-version 1)\n(action "plug-in-instagram-carousel-shuffle" "F8")\n(action "plug-in-instagram-carousel-keep" "F7")\n')
files = []
for n in range(1, 9):
    im = Image.effect_noise((6000, 4000) if n not in (3, 6) else (3200, 4000), 60).convert("RGB")
    im = Image.blend(im, Image.new("RGB", im.size, (n * 30, 255 - n * 30, n * 71 % 256)), .7)
    files.append(os.path.join(photos, f"Photo {n}.tif")); im.save(files[-1])
def go(name, source, new):
    say("==", name); shutil.copy(source, os.path.join(plug, "instagram_carousel.py"))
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
    pyautogui.press("f7"); k = wait("Keep Photos", 25); say("keep window", bool(k)); time.sleep(2)
    if new == "1": pyautogui.hotkey("alt", "f"); time.sleep(1); shot(name + "-keep", True); pyautogui.hotkey("alt", "f"); time.sleep(1)
    pyautogui.hotkey("alt", "h"); time.sleep(14); a = seen(); r = []
    for i in range(8):
        pyautogui.press("f8"); time.sleep(12 if i < 5 else 7); b = seen(); r.append(round(ImageStat.Stat(ImageChops.difference(a, b)).mean[0], 1)); a = b
    say("change on screen per shuffle", r, "messages", [title(h) for h in wins("Message")], "python processes", subprocess.run("tasklist | findstr /i python", shell=True, capture_output=True, text=True).stdout.count("gimp") , subprocess.run("wmic process where \"name like '%python%'\" get commandline", shell=True, capture_output=True, text=True).stdout.count("carousel"))
    shot(name + "-end", new == "1")
    subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True); time.sleep(4)
try:
    go("old", os.path.join(here, "v10.py"), "0")
    go("new", os.path.join(here, "..", "instagram_carousel", "instagram_carousel.py"), "1")
except Exception:
    say(traceback.format_exc()[-1500:]); shot("error")
print("::notice title=windows::" + "|".join(lines).replace("\n", "|").replace("%", "%25"))
n, d = next(((n, d) for n, d in pics if n == "new-end"), pics[-1])
for k in range(0, len(d), 3900):
    if k < 3900 * 8: print(f"::notice title=pic-{n}-{k // 3900}::{d[k:k + 3900]}")
