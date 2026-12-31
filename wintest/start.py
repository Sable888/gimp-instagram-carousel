import gi, os, time, base64
gi.require_version("Gimp", "3.0")
from gi.repository import Gimp
pdb = Gimp.get_pdb(); out = open(os.environ["RESULT"], "w", buffering=1)
def run(name, **args):
    p = pdb.lookup_procedure("plug-in-instagram-carousel-" + name); c = p.create_config()
    for k, v in args.items(): c.set_property(k.replace("_", "-"), v)
    return p.run(c)
def pos(): return {l.get_name(): l.get_offsets()[1:] for l in im.get_layers()}
N = Gimp.RunMode.NONINTERACTIVE
try:
    im = run("new", run_mode=N, ratio="4x5", slides=7).index(1); Gimp.Display.new(im)
    fs = os.environ["PHOTOS"].split(";"); extra = {"clear_first": True} if os.environ["NEW"] == "1" else {}
    run("add-photos", run_mode=N, image=im, files="\n".join(fs), layout="auto", start=fs[0], **extra)
    L = [l for l in im.get_layers() if l.get_name() not in ("Photo 1",) and "back" not in l.get_name()]
    for l in L[:2]: l.attach_parasite(Gimp.Parasite.new("instagram-carousel-keep", 1, base64.b64encode(b"place")))
    for k in range(10):
        a = pos(); t = time.time(); r = run("shuffle", run_mode=N, image=im); b = pos()
        out.write(f"{k}:{r.index(0).value_nick},{time.time()-t:.1f}s,moved {sum(a[x]!=b[x] for x in a)} ")
except Exception as e: out.write(repr(e))
out.write("DONE"); out.close()
