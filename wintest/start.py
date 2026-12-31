import gi, os, time, base64, traceback
gi.require_version("Gimp", "3.0")
from gi.repository import Gimp
pdb = Gimp.get_pdb(); out = open(os.environ["RESULT"], "a", buffering=1)
def run(name, **args):
    p = pdb.lookup_procedure("plug-in-instagram-carousel-" + name); c = p.create_config()
    for k, v in args.items(): c.set_property(k.replace("_", "-"), v)
    return p.run(c)
N = Gimp.RunMode.NONINTERACTIVE
try:
    fs = os.environ["PHOTOS"].split(";")
    im = run("new", run_mode=N, ratio="4x5", slides=7).index(1); Gimp.Display.new(im)
    run("add-photos", run_mode=N, image=im, files="\n".join(fs), layout="auto", start=fs[0])
    out.write("READY\n")
    for k in range(int(os.environ["COUNT"])):
        t = time.time(); r = run("shuffle", run_mode=N, image=im)
        out.write(f"{k} {r.index(0).value_nick} {time.time()-t:.1f}\n")
except Exception: out.write(traceback.format_exc())
out.write("DONE\n"); out.close()
