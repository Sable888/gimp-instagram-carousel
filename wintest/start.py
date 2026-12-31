import gi, os
gi.require_version("Gimp", "3.0")
from gi.repository import Gimp
pdb = Gimp.get_pdb()
def run(name, **args):
    p = pdb.lookup_procedure("plug-in-instagram-carousel-" + name); c = p.create_config()
    for k, v in args.items(): c.set_property(k.replace("_", "-"), v)
    return p.run(c)
im = run("new", run_mode=Gimp.RunMode.NONINTERACTIVE, ratio="3x4", slides=4).index(1)
Gimp.Display.new(im)
