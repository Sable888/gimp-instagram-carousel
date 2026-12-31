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
open(os.path.join(os.path.dirname(os.path.dirname(plug)), "shortcutsrc"), "w").write('(file-version 1)\n(action "plug-in-instagram-carousel-add-photos" "F9")\n(action "plug-in-instagram-carousel-shuffle" "F8")\n(action "plug-in-instagram-carousel-keep" "F7")\n')
photos = os.path.join(here, "Test photos"); os.makedirs(photos, exist_ok=True)
for n in (1, 2, 3): Image.new("RGB", (1500, 1000), (80 * n, 40, 90)).save(os.path.join(photos, f"Photo {n}.jpg"))

def go(name, source, drag):
    say("==", name); shutil.copy(source, os.path.join(plug, "instagram_carousel.py"))
    res = os.path.join(out, name + ".txt"); env = dict(os.environ, RESULT=res)
    p = subprocess.Popen([exe, "--no-splash", "--batch-interpreter", "python-fu-eval", "-b",
        f"exec(open(r'{here}\\start.py').read())"], env=env, stdout=open(os.path.join(out, name + ".log"), "w"), stderr=subprocess.STDOUT)
    g = wait("Rec. 2020", 150)
    if not g: shot(name + "-nogimp", True); say("GIMP window did not open"); p.kill(); return
    time.sleep(5); q = rect(g); pyautogui.click((q[0] + q[2]) // 2, q[1] + 12); time.sleep(1); pyautogui.press("f9")
    d = wait("Add Photos", 30)
    if not d: shot(name + "-none", True); say("window did not open"); p.kill(); return
    time.sleep(3); st = lambda: "topmost" if u.GetWindowLongW(d, -20) & 8 else "not topmost"
    say("opened", rect(d), st(), visible(d), "taskbar", not (u.GetWindowLongW(d, -20) & 0x80) and not u.GetWindow(d, 4))
    b4 = u.GetForegroundWindow(); say("in front when opened:", "drop window" if b4 == d else title(b4)[:60])
    q = rect(g); pyautogui.click((q[0] + q[2]) // 2, q[3] - 8); time.sleep(2); say("GIMP clicked:", visible(d))
    subprocess.Popen(["explorer", photos]); e = wait("Test photos", 40); time.sleep(3)
    u.ShowWindow(e, 3); time.sleep(1); pyautogui.press("alt"); u.SetForegroundWindow(e); time.sleep(1)
    x = rect(e); pyautogui.click(x[2] - 60, x[3] - 60); time.sleep(3)
    say("File Explorer full screen in front:", u.GetForegroundWindow() == e, st(), visible(d), "shown" if u.IsWindowVisible(d) else "HIDDEN"); shot(name + "-explorer", True)
    if drag:
        items = [c for c in auto.ControlFromHandle(e).GetChildren()]
        found = []
        def walk(c, depth=0):
            if c.ControlTypeName == "ListItemControl" and c.Name.startswith("Photo "): found.append(c)
            elif depth < 14:
                for k in c.GetChildren(): walk(k, depth + 1)
        walk(auto.ControlFromHandle(e)); say("files seen", [f.Name for f in found])
        W, H = pyautogui.size()
        def move(x, y): u.mouse_event(0x8001, int(x * 65536 / W), int(y * 65536 / H), 0, 0); time.sleep(.06)
        r = found[0].BoundingRectangle; x0, y0 = r.left + 60, r.ycenter()
        found[0].GetSelectionItemPattern().Select()
        for f in found[1:]: f.GetSelectionItemPattern().AddToSelection()
        time.sleep(1); l, t, rr, b = rect(d); move(x0, y0); time.sleep(.5); u.mouse_event(2, 0, 0, 0, 0); time.sleep(.6)
        for i in range(1, 41): move(x0 + ((l + rr) // 2 - x0) * i / 40, y0 + ((t + b) // 2 - y0) * i / 40)
        time.sleep(.5); cls = ctypes.create_unicode_buffer(99); drags = []
        def cb(h, _):
            u.GetClassNameW(h, cls, 99)
            if u.IsWindowVisible(h) and "drag" in cls.value.lower(): drags.append(cls.value)
            return True
        u.EnumWindows(ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)(cb), 0)
        say("accepts files:", bool(u.GetWindowLongW(d, -20) & 16), "drag picture on screen:", drags)
        shot(name + "-dragging"); u.mouse_event(4, 0, 0, 0, 0); time.sleep(3); shot(name + "-dropped", True)
        say("elevated:", ctypes.windll.shell32.IsUserAnAdmin(), subprocess.run(["powershell", "-c", "(Get-Process explorer | ForEach-Object {$_.Id}) -join ','; whoami /groups | Select-String Label; (Get-ItemProperty HKLM:/SOFTWARE/Microsoft/Windows/CurrentVersion/Policies/System).EnableLUA"], capture_output=True, text=True).stdout.split())
        pyautogui.click(rr - 159, b - 41); s = wait("Add Photos", 8, (d,))
        say("after Add: drop window", "still open" if u.IsWindowVisible(d) else "closed", "| in front:", title(u.GetForegroundWindow())[:50])
        if not s and u.IsWindowVisible(d):
            say("mouse drag gave no photos; sending the drop message directly")
            names = "".join(os.path.join(photos, f"Photo {n}.jpg") + "\0" for n in (1, 2, 3)) + "\0"
            blob = struct.pack("<IiiII", 20, 100, 100, 0, 1) + names.encode("utf-16-le")
            k = ctypes.windll.kernel32; k.GlobalAlloc.restype = ctypes.c_void_p; k.GlobalLock.restype = ctypes.c_void_p
            k.GlobalLock.argtypes = k.GlobalUnlock.argtypes = [ctypes.c_void_p]
            m = k.GlobalAlloc(0x42, ctypes.c_size_t(len(blob))); ctypes.memmove(k.GlobalLock(m), blob, len(blob)); k.GlobalUnlock(m)
            u.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, ctypes.c_void_p, ctypes.c_void_p]
            say("posted", bool(u.PostMessageW(d, 0x233, m, None))); time.sleep(3); shot(name + "-dropped2", True)
            pyautogui.click(rr - 159, b - 41); s = wait("Add Photos", 20, (d,))
            say("after Add: drop window", "still open" if u.IsWindowVisible(d) else "closed", "| in front:", title(u.GetForegroundWindow())[:50])
        time.sleep(3); say("drop window now", "open" if u.IsWindowVisible(d) else "closed"); shot(name + "-settings", True)
        say("layout window after Add:", bool(s))
        if s:
            q = rect(s); say("layout window", visible(s)); pyautogui.click(q[2] - 158, q[3] - 41)
            time.sleep(15); say("GIMP title:", title(g)); u.ShowWindow(e, 6); time.sleep(2); shot(name + "-done")
            pyautogui.press("alt"); u.SetForegroundWindow(g); time.sleep(1)
            q = rect(g); pyautogui.click((q[0] + q[2]) // 2, q[1] + 12); time.sleep(1)
            pyautogui.press("f8"); time.sleep(.4); pyautogui.press("f8"); time.sleep(12)
            say("messages after two quick shuffles:", [title(h) for h in wins("Message")]); shot(name + "-shuffled")
            pyautogui.press("f7"); k = wait("Keep Photos", 20); time.sleep(2)
            say("keep window", bool(k), k and visible(k), k and rect(k)); shot(name + "-keep", True)
            pyautogui.hotkey("alt", "h"); time.sleep(12)
            say("keep window closed:", not wins("Keep Photos"), "messages:", [title(h) for h in wins("Message")]); shot(name + "-end")
    u.PostMessageW(e, 0x10, 0, 0)
    subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True); time.sleep(4)
try:
    go("new", os.path.join(here, "..", "instagram_carousel", "instagram_carousel.py"), True)
except Exception:
    say(traceback.format_exc()[-1500:]); shot("error")
print("::notice title=windows::" + "|".join(lines).replace("\n", "|").replace("%", "%25"))

n, d = next(((n, d) for n, d in pics if n == "new-keep"), pics[-1])
for k in range(0, len(d), 3900):
    if k < 3900 * 8: print(f"::notice title=pic-{n}-{k // 3900}::{d[k:k + 3900]}")
