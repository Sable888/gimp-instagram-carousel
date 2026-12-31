#!/usr/bin/env python3
"""Instagram Carousel for GIMP 3.2: canvas, photo layout and HDR-safe export."""

import base64
import contextlib
import faulthandler
import hashlib
import json
import math
import os
import random
import re
import struct
import sys
import time

import gi

gi.require_version("Gimp", "3.0")
from gi.repository import Gimp, Gio, GLib, GObject

MENU = "<Image>/Carousel"
PROC_NEW = "plug-in-instagram-carousel-new"
PROC_ADD = "plug-in-instagram-carousel-add-photos"
PROC_SHUFFLE = "plug-in-instagram-carousel-shuffle"
PROC_ARRANGE = "plug-in-instagram-carousel-arrange"
PROC_KEEP = "plug-in-instagram-carousel-keep"
PROC_SLIDES = "plug-in-instagram-carousel-slides"
PROC_EXPORT = "plug-in-instagram-carousel-export"

# Shown in the window titles, to tell which version GIMP is running.
VERSION = "1.2 test 12"

LOG_NAME = "instagram-carousel.log"
LOG_LIMIT = 300_000
# A command that takes this many seconds over one step is stuck, and stops itself.
STUCK_AFTER = 150

SLIDE_WIDTH = 1080
RATIOS = {"4x5": 1350, "3x4": 1440}
MAX_SLIDES = 20

BACKGROUND_NAME = "Carousel background"
SLIDES_PARASITE = "instagram-carousel-slides"
METADATA_PARASITE = "instagram-carousel-metadata"
SOURCE_PARASITE = "instagram-carousel-source"
RATIO_PARASITE = "instagram-carousel-ratio"
AUTO_PARASITE = "instagram-carousel-settings"
EDGE_PARASITE = "instagram-carousel-edge"
KEEP_PARASITE = "instagram-carousel-keep"
STAMP_PARASITE = "instagram-carousel-stamp"
EDITED_PARASITE = "instagram-carousel-edited"
EDGE_SIZE_PARASITE = "instagram-carousel-edge-size"
PAIR_PARASITE = "instagram-carousel-pair"

# What shuffling does with a photo, as stored on its layer. Other photos are shuffled.
KEEP_PLACE = "place"
KEEP_START = "start"
START_HELP = ("The start photo always opens the carousel. A landscape covers the first two "
              "slides. A portrait covers only the first, so it isn't enlarged.")

SETTINGS_SHOWN = ["layout", "slides", "add-slides", "clear-first", "edge"]
PHOTO_TYPES = ("tif", "tiff", "psd", "exr", "jxl", "avif", "heic", "png", "jpg", "jpeg")

SHUFFLE_TRIES = 2000
# How often to look for a layout that differs from the current one.
SAME_TRIES = 25
PAIR_NOTE = ("There wasn't room to keep a chosen pair of photos side by side. More slides, or "
             "fewer photos kept in place, would help.")
SAME_NOTE = ("These photos only fit together in one way, so the shuffle changed nothing. Keep "
             "fewer photos in place with Carousel > Keep Photos, or add more photos.")
# Height of the small picture used to find quiet spots.
BUSY_ROWS = 60
MAX_ZOOM = 1.15
# Share of a photo's width that auto layout may cover up to save a whole slide.
MAX_TRIM = 0.05
# Photos at least this wide for their height are landscapes and can share a slide.
LANDSCAPE_RATIO = 1.2
# Auto picks a slide count that this share of the photos' width fills as backgrounds.
BACKGROUND_SHARE = 0.6
MAX_SMALL_PER_SLIDE = 3
# Gaps narrower than this share of a slide, beside photos kept in place, are left alone.
SMALLEST_GAP = 0.15
# Size range of the small photos on top, as a share of the slide width.
SMALL_LANDSCAPE = (0.42, 0.70)
SMALL_PORTRAIT = (0.30, 0.50)
SMALL_WIDE = (0.65, 1.00)
# Edge around photos on top: colour and width at Instagram size.
EDGES = {"black": ("black", 3), "white": ("white", 6)}
# How often a shuffle overlaps two small photos.
OVERLAP_CHANCE = 0.35

FLOAT_PRECISIONS = (
    Gimp.Precision.HALF_LINEAR,
    Gimp.Precision.HALF_NON_LINEAR,
    Gimp.Precision.HALF_PERCEPTUAL,
    Gimp.Precision.FLOAT_LINEAR,
    Gimp.Precision.FLOAT_NON_LINEAR,
    Gimp.Precision.FLOAT_PERCEPTUAL,
    Gimp.Precision.DOUBLE_LINEAR,
    Gimp.Precision.DOUBLE_NON_LINEAR,
    Gimp.Precision.DOUBLE_PERCEPTUAL,
)


class CarouselError(Exception):
    """A problem the user can fix; its text is shown to them."""


# --- Log and stuck commands -------------------------------------------------

log_file = None


def log(text):
    """Add a line to the log in GIMP's settings folder. Never stops the command."""
    global log_file
    try:
        if log_file is None:
            path = os.path.join(Gimp.directory(), LOG_NAME)
            mode = "w" if os.path.exists(path) and os.path.getsize(path) > LOG_LIMIT else "a"
            log_file = open(path, mode, buffering=1, encoding="utf-8")
        log_file.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} [{os.getpid()}] {text}\n")
    except OSError:
        pass


def step(text, show=True):
    """Report the next step of a command, and give it STUCK_AFTER seconds.

    If it takes longer, the log gets the line of code it was stuck at and the command ends.
    Otherwise it would keep its canvas blocked until GIMP is closed.
    """
    log(text)
    if log_file is not None:
        faulthandler.dump_traceback_later(STUCK_AFTER, exit=True, file=log_file)
    if show:
        Gimp.progress_init(text)


# --- Colour -----------------------------------------------------------------


def linear_rec2020_icc():
    """Build a linear Rec. 2020 ICC profile, the space Lightroom uses for HDR TIFFs."""

    def s15f16(*values):
        return b"".join(struct.pack(">i", round(v * 65536)) for v in values)

    def xyz(*values):
        return b"XYZ \0\0\0\0" + s15f16(*values)

    name = b"Linear Rec. 2020\0"
    description = b"desc\0\0\0\0" + struct.pack(">I", len(name)) + name + b"\0" * 78
    curve = b"curv\0\0\0\0" + struct.pack(">IH", 1, 0x0100)
    tags = [
        (b"cprt", b"text\0\0\0\0Public domain\0"),
        (b"desc", description),
        (b"wtpt", xyz(0.95047, 1.0, 1.08905)),
        (b"rXYZ", xyz(0.6734772, 0.2790375, -0.0019379)),
        (b"gXYZ", xyz(0.1656799, 0.6753540, 0.0299835)),
        (b"bXYZ", xyz(0.1250458, 0.0456085, 0.7968445)),
        (b"rTRC", curve),
        (b"gTRC", curve),
        (b"bTRC", curve),
    ]
    offset = 128 + 4 + 12 * len(tags)
    table = struct.pack(">I", len(tags))
    body = b""
    for signature, data in tags:
        table += struct.pack(">4sII", signature, offset + len(body), len(data))
        body += data + b"\0" * (-len(data) % 4)
    header = struct.pack(
        ">I4sI4s4s4s6H4s4sI4s4sQI12s4s44x",
        offset + len(body), b"\0\0\0\0", 0x02100000, b"mntr", b"RGB ", b"XYZ ",
        2026, 1, 1, 0, 0, 0, b"acsp", b"\0\0\0\0", 0, b"\0\0\0\0", b"\0\0\0\0", 0, 0,
        s15f16(0.9642, 1.0, 0.8249), b"\0\0\0\0",
    )
    return header + table + body


# --- Carousel geometry ------------------------------------------------------


def read_text(item, name):
    parasite = item.get_parasite(name)
    if parasite is None:
        return None
    return base64.b64decode(bytes(parasite.get_data())).decode("utf-8")


def write_text(item, name, text):
    # Stored as base64 because GIMP's Python bindings only accept ASCII parasite data.
    item.attach_parasite(Gimp.Parasite.new(
        name, Gimp.PARASITE_PERSISTENT, base64.b64encode(text.encode("utf-8"))))


def set_slides(image, slides):
    image.attach_parasite(Gimp.Parasite.new(
        SLIDES_PARASITE, Gimp.PARASITE_PERSISTENT, str(slides).encode("ascii")))
    guide = image.find_next_guide(0)
    while guide:
        following = image.find_next_guide(guide)
        if image.get_guide_orientation(guide) == Gimp.OrientationType.VERTICAL:
            image.delete_guide(guide)
        guide = following
    for index in range(1, slides):
        image.add_vguide(index * image.get_width() // slides)


def slide_count(image):
    """Number of slides: as recorded by New Canvas, else worked out from the size."""
    width, height = image.get_width(), image.get_height()
    parasite = image.get_parasite(SLIDES_PARASITE)
    if parasite is not None:
        count = int(bytes(parasite.get_data()).decode("ascii").strip("\0"))
        if count > 0 and width % count == 0:
            return count
    for slide_height in RATIOS.values():
        count, remainder = divmod(width * slide_height, height * SLIDE_WIDTH)
        if remainder == 0 and 1 <= count <= MAX_SLIDES:
            return count
    raise CarouselError(
        "This image isn't a carousel canvas. Use Carousel > New Canvas to make one."
    )


def is_background(layer):
    return layer.get_name() == BACKGROUND_NAME


def is_hdr(image):
    return image.get_precision() in FLOAT_PRECISIONS


def visible_layers(image):
    """Every visible layer except the background, bottom of the layer stack first."""
    return [
        layer for layer in reversed(image.get_layers())
        if layer.get_visible() and not is_background(layer)
        # The old template's locked-size white layer
        and not (layer.get_name() == "Background"
                 and layer.get_width() == image.get_width()
                 and layer.get_height() == image.get_height())
    ]


def is_photo(layer):
    """True for layers made by Add Photos, so text, logos and drawings are left alone."""
    return read_text(layer, RATIO_PARASITE) is not None


def photo_layers(image):
    """Visible photos, bottom of the layer stack first."""
    layers = [layer for layer in visible_layers(image) if is_photo(layer)]
    if not layers:
        raise CarouselError(
            "There are no photos to place. Add them with Carousel > Add Photos, "
            "and check that their eye icons are on in the Layers list.")
    return layers


def start_first(layers):
    """The layers with the start photo, if there is one, moved to the front."""
    return sorted(layers, key=lambda layer: read_text(layer, KEEP_PARASITE) != KEEP_START)


def photo_pairs(layers):
    """Pairs of positions in layers whose photos belong side by side, left one first."""
    left, right = {}, {}
    for index, layer in enumerate(layers):
        name, _, side = (read_text(layer, PAIR_PARASITE) or "").partition(" ")
        if name:
            (left if side == "left" else right).setdefault(name, index)
    return [(left[name], right[name]) for name in left if name in right]


def horizontal_span(layer):
    _, left, _ = layer.get_offsets()
    return left, left + layer.get_width()


# --- Actions ----------------------------------------------------------------


def new_canvas(ratio, slides, scale, hdr):
    slide_width = SLIDE_WIDTH * scale
    width, height = slide_width * slides, RATIOS[ratio] * scale
    precision = Gimp.Precision.FLOAT_LINEAR if hdr else Gimp.Precision.U16_NON_LINEAR
    image = Gimp.Image.new_with_precision(width, height, Gimp.ImageBaseType.RGB, precision)
    image.undo_disable()
    if hdr:
        profile = Gimp.ColorProfile.new_from_icc_profile(linear_rec2020_icc())
    else:
        profile = Gimp.ColorProfile.new_rgb_adobe()
    image.set_color_profile(profile)

    background = Gimp.Layer.new(
        image, BACKGROUND_NAME, width, height, Gimp.ImageType.RGB_IMAGE, 100,
        Gimp.LayerMode.NORMAL,
    )
    image.insert_layer(background, None, 0)
    background.fill(Gimp.FillType.WHITE)
    background.set_lock_content(True)
    background.set_lock_position(True)

    set_slides(image, slides)
    image.undo_enable()
    image.clean_all()
    return image


def fit_layer(layer, width, height):
    if (layer.get_width(), layer.get_height()) != (width, height):
        layer.scale(width, height, False)


def placed_size(image, layout, ratio):
    """How big a layout makes a photo of this shape, before any trimming."""
    slide_width, height = image.get_width() // slide_count(image), image.get_height()
    wider = ratio > slide_width / height
    if layout == "row" or (layout == "fill") == wider:
        return max(1, round(height * ratio)), height
    return slide_width, max(1, round(slide_width / ratio))


def place_layer(image, layer, layout, slide, left):
    """Scale and position one photo. Returns the x position where the next one starts."""
    height = image.get_height()
    slide_width = image.get_width() // slide_count(image)

    new_width, new_height = placed_size(image, layout, photo_ratio(layer))
    layer = resized_photo(image, layer, new_width, new_height)
    if layout == "row":
        layer.set_offsets(left, 0)
        return left + new_width

    slide_left = slide * slide_width
    x, y = (slide_width - new_width) // 2, (height - new_height) // 2
    if layout == "fill":
        # Trim the overhang so it can't cover the neighbouring slides.
        layer.resize(slide_width, height, x, y)
        stamp(layer)
        x = y = 0
    layer.set_offsets(slide_left + x, y)
    return slide_left + slide_width


def fit_row(image, layers):
    """Shrink a row of photos that is too long, so all of them fit on the canvas."""
    ratios = [photo_ratio(layer) for layer in layers]
    height = math.floor(image.get_width() / sum(ratios))
    left, top = 0, (image.get_height() - height) // 2
    for layer, ratio in zip(layers, ratios):
        width = max(1, round(height * ratio))
        resized_photo(image, layer, width, height).set_offsets(left, top)
        left += width


def check_slides(needed, slides):
    if needed > slides:
        raise CarouselError(
            f"One photo per slide needs {needed} slides, but this canvas has {slides}. "
            f"Choose {needed} slides, turn on the option to add slides, or use another layout."
            if needed <= MAX_SLIDES else
            f"Instagram allows {MAX_SLIDES} slides, which is too few for one photo per slide "
            "here. Use another layout.")


def set_scaling_quality():
    Gimp.context_set_interpolation(Gimp.InterpolationType.CUBIC)


def arrange(image, layout, wanted=0):
    """Place every photo again. Returns notes for the user."""
    layers = start_first(photo_layers(image))
    if layout == "auto":
        return shuffle(image, wanted)
    grow = auto_settings(image)["grow"]
    slides = wanted or slide_count(image)
    slide_width = image.get_width() // slide_count(image)
    if layout != "row" and not grow:
        check_slides(len(layers), slides)
    image.undo_group_start()
    Gimp.context_push()
    try:
        set_scaling_quality()
        resize_canvas(image, slides, slide_width)
        left = 0
        for slide, layer in enumerate(layers):
            left = place_layer(image, layer, layout, slide, left)
        return finish_layout(image, layout, left, grow)
    finally:
        Gimp.context_pop()
        image.undo_group_end()


def finish_layout(image, layout, right, grow):
    """Deal with photos that reach past the last slide. Returns notes for the user."""
    if grow:
        grow_canvas(image, right)
    if right <= image.get_width():
        return []
    if layout == "row":
        fit_row(image, start_first(photo_layers(image)))
        return [f"At full height these photos are longer than {slide_count(image)} slides, "
                "so they were made smaller to fit. For full height, use more slides or the "
                "auto layout."]
    return [f"The photos need more than {MAX_SLIDES} slides. Anything past the last slide "
            "won't be exported."]


def has_harmless_extra_page(path):
    """True for an intact TIFF with an extra page that holds data, not a picture.

    Lightroom stores Content Credentials that way. GIMP loads the photo correctly but warns
    that the image might be corrupt.
    """
    try:
        size = os.path.getsize(path)
        with open(path, "rb") as file:
            order = {b"II*\0": "<", b"MM\0*": ">"}.get(file.read(4))
            if order is None:
                return False

            def read(offset, layout):
                file.seek(offset)
                return struct.unpack(order + layout, file.read(struct.calcsize(order + layout)))

            pages, offset = [], read(4, "I")[0]
            while offset and len(pages) < 16:
                count = read(offset, "H")[0]
                tags = {}
                for index in range(count):
                    entry = offset + 2 + 12 * index
                    tag, kind, length = read(entry, "HHI")
                    if tag in (256, 257):
                        tags[tag] = True
                    elif tag in (273, 279, 324, 325) and kind in (3, 4):
                        code = "H" if kind == 3 else "I"
                        inline = struct.calcsize(code) * length <= 4
                        start = entry + 8 if inline else read(entry + 8, "I")[0]
                        tags[tag] = read(start, f"{length}{code}")
                pages.append(tags)
                offset = read(offset + 2 + 12 * count, "I")[0]
    except (OSError, struct.error):
        return False
    if not pages or not {256, 257} <= pages[0].keys():
        return False
    starts = pages[0].get(273) or pages[0].get(324) or ()
    lengths = pages[0].get(279) or pages[0].get(325) or ()
    complete = len(starts) == len(lengths) > 0 and all(
        start + length <= size for start, length in zip(starts, lengths))
    return complete and any(not page.keys() & {256, 257} for page in pages[1:])


def open_quietly(file):
    """Open a photo, keeping GIMP's false alarm about Lightroom's extra page off screen."""
    path = file.get_path()
    if path is None or not has_harmless_extra_page(path):
        return Gimp.file_load(Gimp.RunMode.NONINTERACTIVE, file)
    handler = Gimp.message_get_handler()
    Gimp.message_set_handler(Gimp.MessageHandlerType.CONSOLE)
    try:
        return Gimp.file_load(Gimp.RunMode.NONINTERACTIVE, file)
    finally:
        Gimp.message_set_handler(handler)


def load_photo(image, file, layout=None, size=None):
    """Open a photo as a new layer for this canvas, converted to its colour space.

    The photo is scaled for the layout, or to the given size, before it reaches the canvas.
    Scaling it there would keep the full-size original in the undo history, and a few HDR
    photos are enough to fill GIMP's memory and slow it to a crawl.
    """
    photo = open_quietly(file)
    if photo is None:
        raise CarouselError(
            f"GIMP couldn't open {file.get_parse_name()}. "
            f"{Gimp.get_pdb().get_last_error() or ''}".strip())
    work = None
    try:
        photo.undo_disable()
        photo.policy_rotate(False)
        if len(photo.get_layers()) > 1:
            photo.flatten()
        original = photo.get_layers()[0]
        width, height = original.get_width(), original.get_height()
        ratio = width / height
        photo_is_hdr = is_hdr(photo)
        metadata = photo.get_metadata()

        work = Gimp.Image.new_with_precision(
            width, height, Gimp.ImageBaseType.RGB, image.get_precision())
        work.undo_disable()
        work.set_color_profile(image.get_effective_color_profile())
        scaled = Gimp.Layer.new_from_drawable(original, work)
        work.insert_layer(scaled, None, 0)
        photo.delete()
        photo = None
        fit_layer(scaled, *(size or placed_size(image, layout, ratio)))

        layer = Gimp.Layer.new_from_drawable(scaled, image)
        layer.set_name(os.path.splitext(file.get_basename())[0])
        layer.set_visible(True)
        write_text(layer, SOURCE_PARASITE, file.get_uri())
        write_text(layer, RATIO_PARASITE, repr(ratio))
        if metadata is not None:
            write_text(layer, METADATA_PARASITE, metadata.serialize())
        stamp(layer)
        return layer, photo_is_hdr
    finally:
        for temporary in (photo, work):
            if temporary is not None:
                temporary.delete()


# --- Edits made to a photo in GIMP -------------------------------------------


def pixels(layer, area=None, scale=1.0, pixel_format=None):
    gi.require_version("Gegl", "0.4")
    from gi.repository import Gegl

    Gegl.init(None)
    left, top, width, height = area or (0, 0, layer.get_width(), layer.get_height())
    return bytes(layer.get_buffer().get(
        Gegl.Rectangle.new(left, top, width, height), scale, pixel_format,
        Gegl.AbyssPolicy.CLAMP))


def pixel_blocks(layer, margin):
    """Averages of 8-pixel blocks as RGBA bytes, without some blocks around the outside.

    Returns them with the number of blocks in a row.
    """
    columns = max(1, layer.get_width() // 8 - 2 * margin)
    rows = max(1, layer.get_height() // 8 - 2 * margin)
    return pixels(layer, (margin, margin, columns, rows), 0.125, "R'G'B'A u8"), columns


def fingerprint(layer):
    digest = hashlib.blake2b(pixels(layer), digest_size=16).hexdigest()
    return f"{layer.get_width()} {layer.get_height()} {digest}"


def stamp(layer):
    """Remember what the photo looks like now, to notice later if it was edited."""
    write_text(layer, STAMP_PARASITE, fingerprint(layer))


def edge_width(layer):
    """Thickness of the photo's thin edge, also if the layer was resized by hand."""
    edge = read_text(layer, EDGE_PARASITE)
    if edge not in EDGES:
        return 0
    thickness, _, width = (read_text(layer, EDGE_SIZE_PARASITE) or "").partition(" ")
    if not width:
        # Placed by a version that didn't store the thickness.
        image = layer.get_image()
        slide_width = image.get_width() // slide_count(image)
        return round(EDGES[edge][1] * slide_width / SLIDE_WIDTH)
    return round(int(thickness) * layer.get_width() / int(width))


def is_edited(image, layer):
    """True if the photo was changed in GIMP, other than by moving or resizing it.

    Such a photo is never reloaded from its file, because that would undo the changes.
    """
    if read_text(layer, EDITED_PARASITE):
        return True
    known = read_text(layer, STAMP_PARASITE)
    changed = (layer.get_mask() is not None or layer.get_filters()
               or layer.get_opacity() < 100 or layer.get_mode() != Gimp.LayerMode.NORMAL)
    if not changed and known and known != fingerprint(layer):
        changed = not only_resized(image, layer)
    if not changed and not known and layer_is_whole(layer):
        # Placed by a version that didn't stamp photos.
        changed = source_file(layer) is not None and not only_resized(image, layer)
    if changed:
        write_text(layer, EDITED_PARASITE, "1")
    return bool(changed)


def layer_is_whole(layer):
    """True if the layer has the shape of the photo in the file, so no layout cropped it."""
    inset = edge_width(layer)
    width, height = layer.get_width() - 2 * inset, layer.get_height() - 2 * inset
    return abs(width / height / float(read_text(layer, RATIO_PARASITE)) - 1) <= 0.02


def only_resized(image, layer):
    """True if the photo still matches its file once that is brought to the same size."""
    file, inset = source_file(layer), edge_width(layer)
    width, height = layer.get_width() - 2 * inset, layer.get_height() - 2 * inset
    if file is None or min(width, height) < 16 or not layer_is_whole(layer):
        return False
    fresh, _ = load_photo(image, file, size=(width, height))
    scratch = Gimp.Image.new_with_precision(
        layer.get_width(), layer.get_height(), Gimp.ImageBaseType.RGB, image.get_precision())
    try:
        scratch.undo_disable()
        scratch.set_color_profile(image.get_effective_color_profile())
        copy = Gimp.Layer.new_from_drawable(fresh, scratch)
        scratch.insert_layer(copy, None, 0)
        # Averages of 8-pixel blocks hardly depend on how the photo was resized. Both need the
        # same blocks, so give the fresh one the same edge, and then skip it in both.
        copy.resize(layer.get_width(), layer.get_height(), inset, inset)
        margin = -(-inset // 8)
        ours, columns = pixel_blocks(layer, margin)
        theirs, _ = pixel_blocks(copy, margin)
    finally:
        scratch.delete()
        fresh.delete()
    return len(ours) == len(theirs) and looks_alike(ours, theirs, columns)


def looks_alike(ours, theirs, columns, tolerance=12):
    """Compare two small RGBA pictures, allowing for detail that moved by under a pixel."""
    row = 4 * columns
    around = [y + x for y in (-row, 0, row) for x in (-4, 0, 4)]
    for index, value in enumerate(ours):
        if abs(value - theirs[index]) <= tolerance:
            continue
        near = [theirs[index + step] for step in around if 0 <= index + step < len(theirs)]
        if not min(near) - tolerance <= value <= max(near) + tolerance:
            return False
    return True


# --- Auto layout ------------------------------------------------------------


def gaps_between(walls, total, smallest):
    """The stretches from 0 to total that no wall, a (left, right) pair, covers."""
    gaps, position = [], 0
    for left, right in sorted(walls) + [(total, total)]:
        left = min(left, total)
        if left - position >= smallest:
            gaps.append((position, left))
        position = max(position, right)
    return gaps


def make_blocks(ratios, widths, free, height, slide_width, zoom, pairs, limits, keep_big,
                together):
    """Shuffle the free photos into blocks, as (photos, width, least, most, portrait).

    A block is one full-height photo, or two landscapes one above the other. It can be shown
    a little narrower than its width, with the next block covering the difference, or
    enlarged by up to zoom. Returns lists of blocks that belong side by side, most of them
    with one block. together holds the photos that have to be, as (left, right), and the ones
    that can't be stacked, as (photo,).
    """
    paired = {index for unit in together for index in unit}
    landscapes = [i for i in free
                  if ratios[i] >= LANDSCAPE_RATIO and i not in keep_big and i not in paired]
    stacked = random.sample(landscapes, min(len(landscapes) // 2, pairs) * 2)
    blocks = []
    for index in free:
        width, portrait = widths[index], ratios[index] < 1
        if index in stacked or width > limits.get(index, width):
            continue
        least, most = math.ceil(width * (1 - MAX_TRIM)), math.floor(width * zoom)
        if portrait and width <= 1.3 * slide_width:
            least = min(least, slide_width)
        blocks.append(([index], width, least, max(least, most), portrait))
    for top, bottom in zip(stacked[::2], stacked[1::2]):
        width = round(height / (1 / ratios[top] + 1 / ratios[bottom]))
        if all(width <= limits.get(index, width) for index in (top, bottom)):
            blocks.append(([top, bottom], width, math.ceil(width * (1 - MAX_TRIM)),
                           math.floor(width * zoom), False))
    single = {block[0][0]: block for block in blocks if len(block[0]) == 1}
    groups = [[block] for block in blocks if block[0][0] not in paired]
    groups += [[single[index] for index in unit] for unit in together
               if all(index in single for index in unit)]
    random.shuffle(groups)
    return groups


def place_blocks(blocks, start, end, slide_width):
    """Randomly choose where each block starts so that they fill the gap from start to end.

    Some edges land on slide lines and others between them, but a portrait never crosses a
    line. Returns [(block, left, width), ...], or None if this order can't do it.
    """
    placed, left = [], start
    for number, block in enumerate(blocks):
        rest = blocks[number + 1:]
        lowest = max(left + block[2], end - sum(other[3] for other in rest))
        highest = min(left + block[3], end - sum(other[2] for other in rest))
        if block[4]:
            highest = min(highest, (left // slide_width + 1) * slide_width)
        if lowest > highest:
            return None
        lines = range(-(-lowest // slide_width) * slide_width, highest + 1, slide_width)
        if lines and ((rest and rest[0][4]) or random.random() < 0.5):
            edge = random.choice(lines)
        else:
            edge = random.randint(lowest, highest)
        placed.append((block, left, edge - left))
        left = edge
    return placed


def plan_backgrounds(ratios, widths, free, gaps, slides, height, slide_width, zoom,
                     small_limit, limits, keep_big, clear_first=False, together=(),
                     after=None, before=None):
    """Randomly choose which photos fill the gaps, and where, leaving no space between them.

    Returns [((photos, width, ...), left, width), ...] from left to right, or None if nothing
    fits. Photos that aren't used go on top at a small size. Most results have both a stacked
    pair and small photos, but the mix changes from one call to the next. Of several random
    plans it takes the one that best opens with a big photo and keeps the middle of the big
    photos, where the subject often is, away from the slide lines. With clear_first, one big
    photo covers the whole first slide. together holds (left, right) photos that go side by
    side. after and before give the photo that has to start or end the gap at some position.
    """
    length = sum(end - start for start, end in gaps)
    if sum(widths[i] for i in free) * zoom < length:
        return None
    after, before = after or {}, before or {}
    placed_first = {after[start] for start, _ in gaps if start in after}
    placed_last = {before[end] for _, end in gaps if end in before} - placed_first
    if len(placed_first | placed_last) < len(after) + len(before):
        return None
    want_pair, want_small = random.random() < 0.85, random.random() < 0.9
    plans = []
    for attempt in range(SHUFFLE_TRIES):
        # Zero stays possible: some slide counts can only be filled without a pair.
        pairs = random.randint(0, 1 + slides // 6) if want_pair else 0
        ends = placed_first | placed_last
        groups = make_blocks(ratios, widths, free, height, slide_width, zoom, pairs, limits,
                             keep_big, [*together, *((index,) for index in ends)])
        fixed_ends = {group[0][0][0]: group[0] for group in groups if group[0][0][0] in ends}
        groups = [group for group in groups if group[0][0][0] not in ends]
        if len(fixed_ends) < len(ends):
            continue
        plan = []
        for start, end in gaps:
            chosen = [fixed_ends[after[start]]] if start in after else []
            last = [fixed_ends[before[end]]] if end in before else []
            least = sum(block[2] for block in chosen + last)
            most = sum(block[3] for block in chosen + last)
            for group in list(groups):
                if most >= end - start and chosen + last and random.random() < 0.5:
                    break
                if least + sum(block[2] for block in group) <= end - start:
                    chosen += group
                    groups.remove(group)
                    least += sum(block[2] for block in group)
                    most += sum(block[3] for block in group)
                # Stop early at random, so photos that just fit aren't always used up.
                if most >= end - start and random.random() < 0.5:
                    break
            chosen += last
            placed = place_blocks(chosen, start, end, slide_width) if chosen else None
            if not placed:
                plan = None
                break
            plan += placed
        if plan is None:
            continue
        used = {index for block, _, _ in plan for index in block[0]}
        small = len(free) - len(used)
        if small > small_limit or not keep_big <= used:
            continue
        if clear_first and any(
                left < slide_width and (len(block[0]) > 1 or left + width < slide_width)
                for block, left, width in plan):
            continue
        on_line = [left % slide_width == 0 for _, left, _ in plan[1:]]
        cut_middles = sum(
            1 for block, left, width in plan
            if len(block[0]) == 1 and not block[4]
            and abs((left + width / 2) / slide_width
                    - round((left + width / 2) / slide_width)) < 0.15)
        has_pair = any(len(block[0]) == 2 for block, _, _ in plan)
        faults = (has_pair != want_pair or (small > 0) != want_small,
                  not (any(on_line) and not all(on_line)),
                  bool(plan) and len(plan[0][0][0]) == 2, cut_middles)
        plans.append((faults, attempt, plan))
        if sum(not fault[0] for fault, _, _ in plans) == 30:
            break
    return min(plans, key=lambda item: item[:2])[2] if plans else None


def choose_backgrounds(ratios, widths, free, walls, slides, height, slide_width, limits,
                       keep_big, clear_first=False, together=(), after=None, before=None):
    """Plan the backgrounds as (slides filled, plan).

    Fills every slide if there are enough photos, else as many as possible from the left.
    Returns None if the photos that belong side by side can't be.
    """
    def attempt(filled, zoom, small_limit, limits, keep_big, clear_first):
        gaps = gaps_between(walls, filled * slide_width, SMALLEST_GAP * slide_width)
        if not gaps:
            fits = len(free) <= small_limit and not keep_big and not after and not before
            return [] if fits else None
        return plan_backgrounds(ratios, widths, free, gaps, filled, height, slide_width, zoom,
                                small_limit, limits, keep_big, clear_first, together, after,
                                before)

    # Edited photos should keep about their size, if there is any way to do that.
    wishes = [(limits, keep_big, clear_first), (limits, keep_big, False),
              ({}, set(), clear_first), ({}, set(), False)]
    wishes = [wish for number, wish in enumerate(wishes) if wish not in wishes[:number]]
    for zooms in ((MAX_ZOOM, 1.3), (1.6,)):
        for filled in range(slides, 0, -1):
            for zoom in zooms:
                for small_limit in (MAX_SMALL_PER_SLIDE * filled, len(free)):
                    for wish in wishes:
                        plan = attempt(filled, zoom, small_limit, *wish)
                        if plan is not None:
                            return filled, plan
    if together or after or before:
        return None
    raise CarouselError("These photos don't fit together on this canvas. Use another number "
                        "of slides, or keep fewer photos in place.")


def resize_canvas(image, slides, slide_width):
    """Change the number of slides, extending the background in its own colour."""
    width, height = slides * slide_width, image.get_height()
    if width != image.get_width():
        image.resize(width, height, 0, 0)
        for layer in image.get_layers():
            if is_background(layer):
                Gimp.context_set_background(layer.get_pixel(layer.get_width() - 1, 0))
                layer.set_lock_content(False)
                layer.set_lock_position(False)
                layer.resize(width, height, 0, 0)
                layer.set_lock_content(True)
                layer.set_lock_position(True)
    set_slides(image, slides)


def grow_canvas(image, right):
    """Add slides, up to Instagram's limit, so photos reaching this far are exported."""
    slides = slide_count(image)
    slide_width = image.get_width() // slides
    needed = min(MAX_SLIDES, -(-right // slide_width))
    if needed > slides:
        resize_canvas(image, needed, slide_width)


def source_file(layer):
    """The file a photo was added from, if it is still there."""
    uri = read_text(layer, SOURCE_PARASITE)
    file = Gio.File.new_for_uri(uri) if uri else None
    return file if file is not None and file.query_exists(None) else None


def photo_ratio(layer):
    """Width over height of the whole photo, even if a layout has cropped the layer."""
    stored = read_text(layer, RATIO_PARASITE)
    if stored and source_file(layer) is not None and not read_text(layer, EDITED_PARASITE):
        return float(stored)
    edge = edge_width(layer)
    return (layer.get_width() - 2 * edge) / (layer.get_height() - 2 * edge)


def resized_photo(image, layer, width, height):
    """The photo at a new size, reloaded from its file so shuffling never softens it.

    A photo that was edited in GIMP is resized as it is, to keep the edits.
    """
    edited = is_edited(image, layer)
    edge = edge_width(layer)
    file = source_file(layer)
    if edited or file is None:
        if edge:
            layer.resize(layer.get_width() - 2 * edge, layer.get_height() - 2 * edge,
                         -edge, -edge)
            layer.detach_parasite(EDGE_PARASITE)
        fit_layer(layer, width, height)
        stamp(layer)
        return layer
    if not edge and (layer.get_width(), layer.get_height()) == (width, height):
        return layer
    uncropped = abs(layer.get_width() - layer.get_height() * photo_ratio(layer)) <= 2
    if uncropped and not edge and layer.get_height() >= max(height, image.get_height()):
        # Shrinking a full-height photo once is sharp enough, and much faster than reloading.
        fit_layer(layer, width, height)
        stamp(layer)
        return layer
    fresh, _ = load_photo(image, file, size=(width, height))
    name = layer.get_name()
    choices = {parasite: read_text(layer, parasite)
               for parasite in (KEEP_PARASITE, PAIR_PARASITE)}
    image.insert_layer(fresh, None, image.get_item_position(layer))
    image.remove_layer(layer)
    fresh.set_name(name)
    for parasite, text in choices.items():
        if text:
            write_text(fresh, parasite, text)
    return fresh


def busy_map(image, without, columns, rows):
    """How eye-catching each part of the canvas is, as a summed-area table.

    Edges and colours unlike the rest of their surroundings count as eye-catching, which is
    a rough guide to where the subject is. The layers in without are left out. Returns None
    if the pixels can't be read.
    """
    try:
        gi.require_version("Gegl", "0.4")
        from gi.repository import Gegl
    except (ImportError, ValueError):
        return None
    Gegl.init(None)
    copy = image.duplicate()
    try:
        copy.undo_disable()
        # Hide them in the copy only. Hiding them on the canvas would leave them hidden, and
        # out of every later shuffle, if this one was stopped halfway.
        left_out = {layer.get_id() for layer in without}
        for ours, theirs in zip(image.get_layers(), copy.get_layers()):
            if ours.get_id() in left_out:
                theirs.set_visible(False)
        layer = copy.flatten()
        layer.scale(columns, rows, False)
        data = layer.get_buffer().get(
            Gegl.Rectangle.new(0, 0, columns, rows), 1.0, "R'G'B' u8", Gegl.AbyssPolicy.CLAMP)
    finally:
        copy.delete()

    def pixel(x, y):
        start = 3 * (y * columns + x)
        return data[start:start + 3]

    def difference(a, b):
        return sum(abs(p - q) for p, q in zip(a, b))

    table = [[0] * (columns + 1) for _ in range(rows + 1)]
    reach = max(1, rows // 3)
    for y in range(rows):
        running = 0
        for x in range(columns):
            here = pixel(x, y)
            edges = (difference(here, pixel(min(x + 1, columns - 1), y))
                     + difference(here, pixel(x, min(y + 1, rows - 1))))
            around = (difference(here, pixel(max(x - reach, 0), y))
                      + difference(here, pixel(min(x + reach, columns - 1), y)))
            running += 2 * edges + around
            table[y + 1][x + 1] = table[y][x + 1] + running
    return table


def busyness(table, scale, left, top, width, height):
    """Average of the busy map under a rectangle given in canvas pixels."""
    rows, columns = len(table) - 1, len(table[0]) - 1
    x1, y1 = max(0, int(left * scale)), max(0, int(top * scale))
    x2 = min(columns, max(x1 + 1, round((left + width) * scale)))
    y2 = min(rows, max(y1 + 1, round((top + height) * scale)))
    total = table[y2][x2] - table[y1][x2] - table[y2][x1] + table[y1][x1]
    return total / ((x2 - x1) * (y2 - y1))


def plan_small_photos(ratios, slides, slide_width, height, table, pairs, obstacles=(),
                      sizes=None, clear_left=0):
    """Choose sizes and places for the small photos, as (left, top, width, height).

    They are spread along the carousel, sometimes with two overlapping at a corner and
    otherwise without touching each other or the obstacles, which are the photos kept in
    place. About half cross a slide line, and quieter parts of the backgrounds are preferred.
    pairs holds the (left, right) of stacked photos, which are kept clear if possible because
    they are small already. sizes can give the width of some photos, by position. Nothing is
    placed left of clear_left.
    """
    for crowding, avoid in ((1, obstacles),) * 5 + ((0.75, obstacles),) * 3 + (
            (0.55, obstacles),) * 3 + ((0.55, ()),) * 3:
        placed = try_small_photos(ratios, slides, slide_width, height, table, pairs,
                                  list(avoid), sizes or {}, crowding, clear_left)
        if placed is not None:
            return placed
    raise CarouselError("There isn't room for this many small photos. Use more slides, or "
                        "hide some of the photo layers.")


def try_small_photos(ratios, slides, slide_width, height, table, pairs, obstacles, sizes,
                     crowding, clear_left):
    canvas_width, margin = slides * slide_width, round(0.04 * slide_width)
    scale = (len(table) - 1) / height if table else 0
    room = canvas_width - clear_left
    stretch = room / max(1, len(ratios))
    stretches = random.sample(range(len(ratios)), len(ratios))
    placed = []
    overlaps = len(ratios) > 1 and random.random() < OVERLAP_CHANCE
    for number, (ratio, section) in enumerate(zip(ratios, stretches)):
        crosses = slides > 1 and random.random() < 0.5
        # The second small photo joins the first one when this shuffle has an overlap.
        partner = placed[0] if overlaps and len(placed) == 1 else None
        options = []
        for attempt in range(600):
            # Give up the finer wishes one by one if the space is tight.
            shrink = crowding if attempt < 300 else 0.75 * crowding
            low, high = (SMALL_WIDE if ratio >= 2.4 else
                         SMALL_LANDSCAPE if ratio >= 1 else SMALL_PORTRAIT)
            width = round(random.uniform(low, high) * slide_width * shrink)
            if number in sizes and attempt < 450:
                width = sizes[number]
            photo_height = round(width / ratio)
            if photo_height > 0.6 * height:
                photo_height = round(0.6 * height)
                width = round(photo_height * ratio)
            width = min(width, room - 2 * margin)
            spread = stretch if attempt < 450 else room
            middle = clear_left + (section + 0.5) * stretch + random.uniform(-0.5, 0.5) * spread
            left = round(min(max(middle - width / 2, clear_left + margin),
                             canvas_width - margin - width))
            top = random.randint(margin, max(margin, height - margin - photo_height))
            if partner and attempt < 450:
                x, y, w, h = partner
                left = random.choice((x - width + round(0.3 * w), x + round(0.7 * w)))
                top = random.choice((y - photo_height + round(0.35 * h), y + round(0.65 * h)))
                if not (clear_left + margin <= left <= canvas_width - margin - width
                        and margin <= top <= height - margin - photo_height):
                    continue
            others = placed if not partner or attempt >= 450 else []
            if any(left < x + w + margin and x < left + width + margin
                   and top < y + h + margin and y < top + photo_height + margin
                   for x, y, w, h in others + obstacles):
                continue
            if attempt < 450 and any(left < right and start < left + width
                                     for start, right in pairs):
                continue
            line = round((left + width / 2) / slide_width) * slide_width
            # At least a quarter of the photo shows on each side of the line.
            on_line = left + width / 4 <= line <= left + width * 3 / 4
            inside = (left // slide_width == (left + width) // slide_width
                      and left % slide_width >= margin
                      and (left + width) % slide_width <= slide_width - margin)
            if attempt < 450 and not partner and not (on_line if crosses else inside):
                continue
            options.append((left, top, width, photo_height))
            if len(options) == 40:
                break
        if not options:
            return None
        if table:
            options.sort(key=lambda box: busyness(table, scale, *box))
        # One of the quietest places, not always the same one.
        placed.append(random.choice(options[:max(1, len(options) // 6)]))
    return placed


def add_edge(layer, edge, slide_width):
    """Add a thin edge that is part of the layer, so it moves with the photo."""
    gi.require_version("Gegl", "0.4")
    from gi.repository import Gegl

    colour, thickness = EDGES[edge]
    thickness = round(thickness * slide_width / SLIDE_WIDTH)
    Gimp.context_set_background(Gegl.Color.new(colour))
    layer.resize(layer.get_width() + 2 * thickness, layer.get_height() + 2 * thickness,
                 thickness, thickness)
    write_text(layer, EDGE_PARASITE, edge)
    write_text(layer, EDGE_SIZE_PARASITE, f"{thickness} {layer.get_width()}")
    stamp(layer)


def auto_settings(image):
    settings = {"edge": "black", "grow": False, "clear_first": False}
    settings.update(json.loads(read_text(image, AUTO_PARASITE) or "{}"))
    return settings


def start_box(ratio, slides, slide_width, height):
    """Slides the start photo covers, and its (left, top, width, height)."""
    covers = 1
    if ratio >= LANDSCAPE_RATIO:
        covers = min(slides, max(2, int(height * ratio / slide_width)))
    width = max(covers * slide_width, round(height * ratio))
    photo_height = max(height, round(width / ratio))
    return covers, ((covers * slide_width - width) // 2, (height - photo_height) // 2,
                    width, photo_height)


def shuffle(image, wanted=0):
    """Lay the photos out as a new random collage. Returns notes for the user.

    Some photos fill the height, some landscapes are stacked in pairs, and the others go on
    top at a small size. Photos kept in place stay as they are and the rest go around them.
    The canvas keeps its slide count, or takes the wanted one. It only gets more slides than
    that if the settings allow it.
    """
    layers = photo_layers(image)
    keeps = [read_text(layer, KEEP_PARASITE) for layer in layers]
    fixed = [index for index, keep in enumerate(keeps) if keep == KEEP_PLACE]
    first = keeps.index(KEEP_START) if KEEP_START in keeps else None
    free = [index for index in range(len(layers)) if index not in fixed and index != first]
    if not free and first is None:
        raise CarouselError("Every photo is set to stay in place, so there is nothing to "
                            "shuffle. Change that with Carousel > Keep Photos.")

    slide_width, height = image.get_width() // slide_count(image), image.get_height()
    settings = auto_settings(image)
    notes = []
    step("Shuffling photos")
    image.undo_group_start()
    Gimp.context_push()
    try:
        set_scaling_quality()
        edited = set()
        for index in free:
            step(f"Checking photo {index + 1} for edits", show=False)
            if is_edited(image, layers[index]):
                edited.add(index)
        ratios = [photo_ratio(layer) for layer in layers]
        widths = [round(height * ratio) for ratio in ratios]
        slides = wanted or slide_count(image)
        if settings["grow"]:
            ideal = round(sum(widths) * BACKGROUND_SHARE / slide_width)
            slides = min(MAX_SLIDES, max(slides, ideal))

        # Photos kept in place: full-height ones split the canvas, others lie on top.
        walls, fixed_big, fixed_small, obstacles = [], [], [], []
        for index in fixed:
            layer = layers[index]
            left, top = layer.get_offsets()[1:]
            box = (left, top, layer.get_width(), layer.get_height())
            is_wall = top <= 0 and top + box[3] >= height
            (fixed_big if is_wall else fixed_small).append(index)
            if is_wall:
                walls.append((left, left + box[2]))
            if box[2] < 1.2 * slide_width:
                obstacles.append(box)
        if first is not None:
            covers, first_box = start_box(ratios[first], slides, slide_width, height)
            walls.append((0, covers * slide_width))

        sizes_now = {
            index: layers[index].get_width() - 2 * edge_width(layers[index])
            for index in edited}
        limits = {index: round(MAX_ZOOM * width) for index, width in sizes_now.items()}
        keep_big = {
            index for index in edited if layers[index].get_height() >= 0.95 * height}
        clear_first = settings["clear_first"] and slides > 1
        # With few photos left to move, chance often picks the layout that is already there.
        now = {index: layers[index].get_offsets()[1] for index in range(len(layers))}
        # Any layout is new if the canvas or the start photo changes.
        is_new = bool(wanted) or (
            first is not None and abs(now[first] - first_box[0]) > 0.02 * slide_width)
        together, after, before = [], {}, {}
        for left, right in photo_pairs(layers):
            if left in free and right in free:
                together.append((left, right))
            elif right in free and (left == first or left in fixed_big):
                end = (covers * slide_width if left == first else
                       now[left] + layers[left].get_width())
                after[end] = right
            elif left in free and right in fixed_big:
                before[now[right]] = left
            elif right in free or left in free:
                notes.append(PAIR_NOTE)
        for _ in range(SAME_TRIES):
            chosen = choose_backgrounds(
                ratios, widths, free, walls, slides, height, slide_width, limits, keep_big,
                clear_first, together, after, before)
            if chosen is None:
                notes.append(PAIR_NOTE)
                together, after, before = [], {}, {}
                chosen = choose_backgrounds(
                    ratios, widths, free, walls, slides, height, slide_width, limits,
                    keep_big, clear_first)
            filled, plan = chosen
            used = {index for block, _, _ in plan for index in block[0]}
            small = [index for index in free if index not in used]
            if is_new or small or any(
                    abs(now[index] - left) > 0.02 * slide_width
                    for block, left, _ in plan for index in block[0]):
                break
        else:
            notes.append(SAME_NOTE)
        pairs = [(left, left + width) for block, left, width in plan if len(block[0]) == 2]

        # A pair of small photos is placed as one photo.
        units = [pair for pair in together if pair[0] in small]
        units += [(index,) for index in small if not any(index in pair for pair in units)]

        def plan_small(table):
            boxes = plan_small_photos(
                [sum(ratios[index] for index in unit) for unit in units], filled, slide_width,
                height, table, pairs, obstacles,
                {position: sum(sizes_now[index] for index in unit)
                 for position, unit in enumerate(units)
                 if all(index in edited and index not in keep_big for index in unit)},
                slide_width if clear_first and filled > 1 else 0)
            split = []
            for unit, (left, top, width, photo_height) in zip(units, boxes):
                for index in unit:
                    part = width if len(unit) == 1 else round(photo_height * ratios[index])
                    split.append((index, (left, top, part, photo_height)))
                    left += part
            return split

        # Try it before anything moves, so a canvas that is too full stays as it was.
        boxes = plan_small(None)

        stack = image.get_layers()
        lowest_photo = max(stack.index(layer) for layer in layers)
        on_top = [layer for layer in stack[:lowest_photo]
                  if not is_photo(layer) and not is_background(layer)]

        resize_canvas(image, slides, slide_width)
        done, total = 0, len(layers) - len(fixed)

        def place(index, left, top, width, photo_height):
            nonlocal done
            step(f"Placing photo {done + 1} of {total}")
            layer = resized_photo(image, layers[index], width, photo_height)
            layer.set_offsets(left, top)
            image.reorder_item(layer, None, 0)
            layers[index] = layer
            done += 1
            Gimp.progress_update(done / total)
            return layer

        # Each layer goes on top of the ones before, so this is also the order in the list.
        if first is not None:
            place(first, *first_box)
        for number, ((photos, full_width, *_), left, shown) in enumerate(plan):
            # A trimmed block keeps its full size; its right edge goes under the next one.
            width = max(shown, full_width)
            heights = [round(width / ratios[index]) for index in photos]
            # Rounding can leave the block a pixel short of the bottom.
            heights[-1] += max(0, height - sum(heights))
            # Extra height hangs off the canvas, so the photo can still be moved up or down.
            top = (height - sum(heights)) // 2
            for index, photo_height in zip(photos, heights):
                layer = place(index, left, top, width, photo_height)
                if width > shown and number == len(plan) - 1 and filled < slides:
                    # No photo covers the overhang here, and the next slide is meant to be empty.
                    layer.resize(shown, photo_height, 0, 0)
                    stamp(layer)
                top += photo_height
        for index in fixed_big:
            image.reorder_item(layers[index], None, 0)

        if small:
            step("Looking for quiet spots", show=False)
            table = busy_map(image, [layers[index] for index in small + fixed_small] + on_top,
                             round(image.get_width() * BUSY_ROWS / height), BUSY_ROWS)
            with contextlib.suppress(CarouselError):
                boxes = plan_small(table)
        for index, box in sorted(boxes, key=lambda item: item[1]):
            layer = place(index, *box)
            if settings["edge"] in EDGES:
                add_edge(layer, settings["edge"], slide_width)
        for layer in [layers[index] for index in fixed_small] + on_top[::-1]:
            image.reorder_item(layer, None, 0)
    finally:
        Gimp.context_pop()
        image.undo_group_end()
    if filled < slides:
        notes.append(f"These photos fill {filled} of the {slides} slides. The empty slides at "
                     "the end won't be exported.")
    return notes


def set_start_photo(image, chosen):
    """Make one photo the start photo, or none."""
    for layer in image.get_layers():
        if chosen is not None and layer.get_id() == chosen.get_id():
            write_text(layer, KEEP_PARASITE, KEEP_START)
        elif read_text(layer, KEEP_PARASITE) == KEEP_START:
            layer.detach_parasite(KEEP_PARASITE)


def add_photos(image, files, layout, wanted=0, start=None):
    """Load photos after the ones already placed, each scaled as it arrives.

    start is the one of the files that should open the carousel. Returns notes for the user.
    """
    slide_width = image.get_width() // slide_count(image)
    slides = wanted or slide_count(image)
    grow = auto_settings(image)["grow"]
    left = max([horizontal_span(layer)[1] for layer in visible_layers(image)
                if is_photo(layer)], default=0)
    slide = -(-left // slide_width)
    if layout in ("fill", "fit") and not grow:
        check_slides(slide + len(files), slides)
    if start is not None:
        files = sorted(files, key=lambda file: not file.equal(start))
    clipped_hdr = False

    image.undo_group_start()
    Gimp.context_push()
    try:
        set_scaling_quality()
        resize_canvas(image, slides, slide_width)
        for index, file in enumerate(files):
            step(f"Adding photo {index + 1} of {len(files)}")
            # Auto layout sizes the photos itself once they are all here.
            first_layout = "row" if layout == "auto" else layout
            layer, photo_is_hdr = load_photo(image, file, first_layout)
            clipped_hdr |= photo_is_hdr and not is_hdr(image)
            image.insert_layer(layer, None, 0)
            if start is not None and file.equal(start):
                set_start_photo(image, layer)
            left = place_layer(image, layer, first_layout, slide + index, left)
            Gimp.progress_update((index + 1) / len(files))
        if layout == "auto":
            notes = shuffle(image, slides)
        else:
            notes = finish_layout(image, layout, left, grow)
    finally:
        Gimp.context_pop()
        image.undo_group_end()

    if clipped_hdr:
        notes.append("This canvas isn't HDR, so highlights brighter than white were cut "
                     "off. Make an HDR canvas with Carousel > New Canvas to keep them.")
    return notes


def change_slides(image, slides):
    """Add or remove slides at the end. Returns notes for the user."""
    slide_width = image.get_width() // slide_count(image)
    image.undo_group_start()
    Gimp.context_push()
    try:
        resize_canvas(image, slides, slide_width)
    finally:
        Gimp.context_pop()
        image.undo_group_end()
    cut_off = sum(horizontal_span(layer)[1] > image.get_width() + 0.1 * slide_width
                  for layer in visible_layers(image) if is_photo(layer))
    if cut_off:
        return [f"{cut_off} photo{'s reach' if cut_off > 1 else ' reaches'} past the last "
                "slide now. Use Shuffle Again to fit everything in, or move them by hand."]
    return []


@contextlib.contextmanager
def only_one(image):
    """Refuse to start while another Carousel command still works on the same canvas.

    Two at once would each move photos the other one is replacing. The lock belongs to this
    process, so it can't be left behind if the command is stopped.
    """
    path = os.path.join(GLib.get_tmp_dir(),
                        f"instagram-carousel-{os.getppid()}-{image.get_id()}.lock")
    with open(path, "a+b") as lock:
        try:
            if os.name == "nt":
                import msvcrt
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise CarouselError("Carousel is still working on this canvas. Try again when it "
                                "has finished.") from None
        step("Preparing")
        try:
            yield
        finally:
            faulthandler.cancel_dump_traceback_later()
            # Windows can take a while to release a lock that is only closed.
            if os.name == "nt":
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)


def slide_metadata(layers, left, right):
    """Metadata of the photo that covers most of the slide."""
    best, best_cover = None, 0
    for layer in layers:
        start, end = horizontal_span(layer)
        cover = min(end, right) - max(start, left)
        text = read_text(layer, METADATA_PARASITE)
        if cover > best_cover and text:
            best, best_cover = text, cover
    return Gimp.Metadata.deserialize(best) if best else None


def free_prefix(folder, prefix):
    """The prefix, numbered if needed so no earlier export is overwritten."""
    try:
        existing = os.listdir(folder)
    except OSError as error:
        raise CarouselError(f"Can't open the export folder: {error.strerror}.") from error
    candidate, number = prefix, 2
    while any(re.fullmatch(re.escape(candidate) + r"_\d\d\.tif", name, re.IGNORECASE)
              for name in existing):
        candidate, number = f"{prefix}-{number}", number + 1
    return candidate


def export_tiff(image, path):
    procedure = Gimp.get_pdb().lookup_procedure("file-tiff-export")
    config = procedure.create_config()
    for name, value in {
        "run-mode": Gimp.RunMode.NONINTERACTIVE,
        "image": image,
        "file": Gio.File.new_for_path(path),
        "include-color-profile": True,
        "include-exif": True,
        "include-iptc": True,
        "include-xmp": True,
        # A thumbnail is stored as a second page, which other apps can mistake for the photo.
        "include-thumbnail": False,
    }.items():
        config.set_property(name, value)
    result = procedure.run(config)
    if result.index(0) != Gimp.PDBStatusType.SUCCESS:
        raise CarouselError(f"GIMP couldn't write {path}.")


def export_slides(image, folder, prefix):
    slides = slide_count(image)
    slide_width, height = image.get_width() // slides, image.get_height()
    layers = visible_layers(image)
    used = [
        slide for slide in range(slides)
        if any(start < (slide + 1) * slide_width and end > slide * slide_width
               for start, end in map(horizontal_span, layers))
    ]
    if not used:
        raise CarouselError("There are no photos on this canvas yet.")
    prefix = re.sub(r'[<>:"/\\|?*]', "_", prefix.strip()) or "carousel"
    prefix = free_prefix(folder, prefix)

    paths = []
    for number, slide in enumerate(used, 1):
        Gimp.progress_init(f"Exporting slide {number} of {len(used)}")
        left = slide * slide_width
        copy = image.duplicate()
        try:
            copy.undo_disable()
            copy.crop(slide_width, height, left, 0)
            copy.flatten()
            metadata = slide_metadata(layers, left, left + slide_width)
            if metadata is not None:
                copy.set_metadata(metadata)
            path = os.path.join(folder, f"{prefix}_{number:02d}.tif")
            export_tiff(copy, path)
            paths.append(path)
        finally:
            copy.delete()
        Gimp.progress_update(number / len(used))
    return paths


# --- GIMP plumbing ----------------------------------------------------------


def choice(*items):
    result = Gimp.Choice.new()
    for index, (nick, label) in enumerate(items):
        result.add(nick, index, label, "")
    return result


def layout_choice():
    return choice(
        ("auto", "Auto: big photos, stacked pairs and small photos on top"),
        ("row", "Side by side, full height"),
        ("fill", "One photo per slide, cropped to fill"),
        ("fit", "One photo per slide, whole photo"),
    )


def ask(procedure, config, fields=None, previous=None):
    """Show the standard settings window. True if the user pressed OK.

    A previous window is closed only once this one is up. Closing it first would bring another
    app to the front on Windows, and GIMP hides its settings windows when that happens.
    """
    gi.require_version("GimpUi", "3.0")
    from gi.repository import GimpUi

    title = re.sub(r"^_\d\. |\.\.\.$", "", procedure.get_menu_label())
    GimpUi.init("instagram_carousel")
    dialog = GimpUi.ProcedureDialog.new(
        procedure, config, f"{title} - Carousel {VERSION}")
    dialog.fill(fields)
    if previous is not None:
        def close_previous():
            dialog.present()
            previous.destroy()
            return GLib.SOURCE_REMOVE

        dialog.connect("map", lambda _dialog: GLib.idle_add(close_previous))
    accepted = dialog.run()
    close(dialog)
    log("Settings window closed")
    return accepted


def close(window):
    """Close a window right away, before the long work starts."""
    from gi.repository import Gtk

    window.destroy()
    while Gtk.events_pending():
        Gtk.main_iteration_do(False)


def natural_order(file):
    """Sort key that puts photo 2 before photo 10."""
    return [int(part) if part.isdigit() else part.lower()
            for part in re.split(r"(\d+)", file.get_basename())]


def photos_in(files):
    """The photos among some files. A folder counts as the photos directly inside it."""
    photos = []
    for file in files:
        path = file.get_path()
        if path is None:
            continue
        if os.path.isdir(path):
            try:
                paths = [os.path.join(path, name) for name in os.listdir(path)]
            except OSError:
                continue
        else:
            paths = [path]
        photos += [
            Gio.File.new_for_path(item) for item in paths
            if os.path.isfile(item) and not os.path.basename(item).startswith(".")
            and os.path.splitext(item)[1][1:].lower() in PHOTO_TYPES]
    return photos


def browse_photos(parent):
    from gi.repository import Gtk

    chooser = Gtk.FileChooserNative.new(
        "Choose photos", parent, Gtk.FileChooserAction.OPEN, "Choose", "Cancel")
    chooser.set_select_multiple(True)
    photos = Gtk.FileFilter()
    photos.set_name("Photos")
    for extension in PHOTO_TYPES:
        photos.add_pattern(f"*.{extension}")
        photos.add_pattern(f"*.{extension.upper()}")
    chooser.add_filter(photos)
    chosen = chooser.get_files() if chooser.run() == Gtk.ResponseType.ACCEPT else []
    chooser.destroy()
    return chosen


def ask_photos():
    """Show a window to drop photos on.

    Returns the photos in file-name order, the one to start with or None, and the window,
    which is still open. There are no photos and no window if the user cancelled.
    """
    gi.require_version("Gtk", "3.0")
    gi.require_version("Gdk", "3.0")
    gi.require_version("GimpUi", "3.0")
    from gi.repository import Gdk, GimpUi, Gtk, Pango

    GimpUi.init("instagram_carousel")
    chosen = {}

    window = Gtk.Dialog(title=f"Add Photos - Carousel {VERSION}")
    window.set_default_size(460, 440)
    # Stay in sight while photos are dragged over from another window. Don't tie this window
    # to GIMP's with GimpUi.window_set_transient: on Windows, GIMP then stops keeping it on
    # top as soon as another app comes to the front.
    window.set_keep_above(True)
    window.set_position(Gtk.WindowPosition.CENTER)
    window.add_button("_Cancel", Gtk.ResponseType.CANCEL)
    add_button = window.add_button("_Add", Gtk.ResponseType.OK)
    # Windows puts the main button first, as in the settings window that follows.
    window.set_alternative_button_order_from_array(
        [Gtk.ResponseType.OK, Gtk.ResponseType.CANCEL])
    window.set_default_response(Gtk.ResponseType.OK)

    area = window.get_content_area()
    area.set_border_width(12)
    area.set_spacing(12)
    heading = Gtk.Label()
    heading.set_markup("<span size='x-large' weight='bold'>Drop photos here</span>")
    status = Gtk.Label()
    status.set_line_wrap(True)
    names = Gtk.Label(xalign=0, yalign=0, margin=8)
    scroller = Gtk.ScrolledWindow()
    scroller.set_shadow_type(Gtk.ShadowType.IN)
    scroller.add(names)
    buttons = Gtk.Box(spacing=6, halign=Gtk.Align.CENTER)
    browse_button = Gtk.Button.new_with_mnemonic("_Browse...")
    clear_button = Gtk.Button.new_with_mnemonic("C_lear")
    buttons.add(browse_button)
    buttons.add(clear_button)
    start_row = Gtk.Box(spacing=8)
    start_label = Gtk.Label.new_with_mnemonic("_Start photo:")
    start_box = Gtk.ComboBoxText(hexpand=True)
    start_label.set_mnemonic_widget(start_box)
    start_row.pack_start(start_label, False, False, 0)
    start_row.pack_start(start_box, True, True, 0)
    start_help = Gtk.Label(label=START_HELP, xalign=0, wrap=True, max_width_chars=60)
    # A long file name shouldn't widen the window.
    for cell in start_box.get_cells():
        cell.set_property("ellipsize", Pango.EllipsizeMode.MIDDLE)
    area.pack_start(heading, False, False, 0)
    area.pack_start(status, False, False, 0)
    area.pack_start(scroller, True, True, 0)
    area.pack_start(buttons, False, False, 0)
    area.pack_start(start_row, False, False, 0)
    area.pack_start(start_help, False, False, 0)

    def show(note=""):
        photos = sorted(chosen.values(), key=natural_order)
        names.set_text("\n".join(photo.get_basename() for photo in photos))
        count = len(photos)
        start = start_box.get_active_id()
        start_box.remove_all()
        start_box.append("", "None, shuffle every photo")
        for photo in photos:
            start_box.append(photo.get_uri(), photo.get_basename())
        start_box.set_active_id(start if start in chosen else "")
        start_row.set_sensitive(count > 0)
        text = (f"{count} photo{'' if count == 1 else 's'} ready. You can keep adding more."
                if count else "Drag them in from any folder window, or use Browse.")
        status.set_text(f"{text}\n{note}" if note else text)
        add_button.set_sensitive(count > 0)
        clear_button.set_sensitive(count > 0)

    def take(files):
        photos = photos_in(files)
        chosen.update((photo.get_uri(), photo) for photo in photos)
        show("" if photos or not files else "Nothing there was a photo this can open.")

    def dropped(_widget, _context, _x, _y, data, _info, _time):
        take([Gio.File.new_for_uri(uri) for uri in data.get_uris() or []])

    def clear(_button):
        chosen.clear()
        show()

    # The whole window takes drops, so there is no small target to hit.
    window.drag_dest_set(Gtk.DestDefaults.ALL, [], Gdk.DragAction.COPY)
    window.drag_dest_add_uri_targets()
    window.connect("drag-data-received", dropped)
    browse_button.connect("clicked", lambda _button: take(browse_photos(window)))
    clear_button.connect("clicked", clear)

    show()
    window.show_all()
    if window.run() != Gtk.ResponseType.OK:
        window.destroy()
        return [], None, None
    window.set_sensitive(False)
    return (sorted(chosen.values(), key=natural_order),
            chosen.get(start_box.get_active_id()), window)


def ask_keep(image):
    """Show the photos with what a shuffle does with each.

    Returns ({layer: choice}, [(left layer, right layer)] to keep side by side, whether only a
    big photo may be on the first slide, whether to shuffle now), or None if cancelled. The
    choices are KEEP_PLACE, KEEP_START, "hidden" and "" for shuffled.
    """
    gi.require_version("Gtk", "3.0")
    gi.require_version("GimpUi", "3.0")
    from gi.repository import GimpUi, Gtk, Pango

    photos = [layer for layer in image.get_layers() if is_photo(layer)]
    if not photos:
        raise CarouselError("There are no photos on this canvas yet. Use Carousel > Add "
                            "Photos first.")
    photos.sort(key=lambda layer: (layer.get_offsets()[1], layer.get_offsets()[2]))
    selected = {layer.get_id() for layer in image.get_selected_layers()}

    GimpUi.init("instagram_carousel")
    window = Gtk.Dialog(title=f"Keep Photos - Carousel {VERSION}")
    window.set_default_size(700, 600)
    window.set_keep_above(True)
    window.set_position(Gtk.WindowPosition.CENTER)
    window.add_button("_Cancel", Gtk.ResponseType.CANCEL)
    window.add_button("_Save", Gtk.ResponseType.APPLY)
    window.add_button("Save and S_huffle", Gtk.ResponseType.OK)
    window.set_alternative_button_order_from_array(
        [Gtk.ResponseType.OK, Gtk.ResponseType.APPLY, Gtk.ResponseType.CANCEL])
    window.set_default_response(Gtk.ResponseType.OK)

    area = window.get_content_area()
    area.set_border_width(12)
    area.set_spacing(12)
    area.pack_start(Gtk.Label(
        label="Choose what Shuffle Again does with each photo. They are listed from left to "
              "right, and the selected layer is in bold.\n" + START_HELP + "\nTo keep two photos "
              "side by side, find the left one and pick the photo to its right.",
        xalign=0, wrap=True, max_width_chars=80), False, False, 0)
    grid = Gtk.Grid(row_spacing=6, column_spacing=12, margin=8)
    scroller = Gtk.ScrolledWindow()
    scroller.set_shadow_type(Gtk.ShadowType.IN)
    scroller.add(grid)
    area.pack_start(scroller, True, True, 0)
    clear_box = Gtk.CheckButton.new_with_mnemonic("Only a big photo on the _first slide")
    clear_box.set_tooltip_text("Small photos and stacked pairs stay off the first slide.")
    clear_box.set_active(auto_settings(image)["clear_first"])
    area.pack_start(clear_box, False, False, 0)

    boxes, neighbours = {}, {}

    def changed(box):
        # Only one photo can be at the start.
        if box.get_active_id() == KEEP_START:
            for other in boxes.values():
                if other is not box and other.get_active_id() == KEEP_START:
                    other.set_active_id("")

    def pair_changed(box):
        # A photo can only be in one pair.
        if not box.get_active_id():
            return
        layer = next(layer for layer in photos if neighbours[layer] is box)
        pair = {str(layer.get_id()), box.get_active_id()}
        for other in photos:
            if other is not layer and pair & {
                    neighbours[other].get_active_id(),
                    str(other.get_id()) if neighbours[other].get_active_id() else None}:
                neighbours[other].set_active_id("")

    for column, text in ((2, "When shuffling"), (3, "Photo to its right")):
        grid.attach(Gtk.Label(label=text, xalign=0), column, 0, 1, 1)
    for row, layer in enumerate(photos):
        shape = layer.get_width() / layer.get_height()
        picture = Gtk.Image.new_from_pixbuf(layer.get_thumbnail(
            max(1, round(64 * min(1, shape))), max(1, round(64 / max(1, shape))),
            Gimp.PixbufTransparency.KEEP_ALPHA))
        picture.set_size_request(72, 68)
        name = Gtk.Label(label=layer.get_name(), xalign=0, hexpand=True)
        name.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
        if layer.get_id() in selected:
            name.set_markup(f"<b>{GLib.markup_escape_text(layer.get_name())}</b>")
        box = Gtk.ComboBoxText(valign=Gtk.Align.CENTER)
        for choice_id, label in (("", "Shuffle"), (KEEP_PLACE, "Keep in place"),
                                 (KEEP_START, "Start photo"), ("hidden", "Leave out (hidden)")):
            box.append(choice_id, label)
        box.set_active_id("hidden" if not layer.get_visible()
                          else read_text(layer, KEEP_PARASITE) or "")
        boxes[layer] = box
        box.connect("changed", changed)
        neighbour = Gtk.ComboBoxText(valign=Gtk.Align.CENTER)
        neighbour.append("", "Any photo")
        for other in photos:
            if other is not layer:
                neighbour.append(str(other.get_id()), other.get_name())
        for cell in neighbour.get_cells():
            cell.set_property("ellipsize", Pango.EllipsizeMode.MIDDLE)
            cell.set_property("width-chars", 16)
        neighbour.set_active_id("")
        neighbours[layer] = neighbour
        for column, widget in enumerate((picture, name, box, neighbour)):
            grid.attach(widget, column, row + 1, 1, 1)

    for left, right in photo_pairs(photos):
        neighbours[photos[left]].set_active_id(str(photos[right].get_id()))
    for neighbour in neighbours.values():
        neighbour.connect("changed", pair_changed)

    window.show_all()
    response = window.run()
    choices = {layer: box.get_active_id() for layer, box in boxes.items()}
    clear_first = clear_box.get_active()
    by_id = {str(layer.get_id()): layer for layer in photos}
    side_by_side = [(layer, by_id[neighbour.get_active_id()])
                    for layer, neighbour in neighbours.items() if neighbour.get_active_id()]
    close(window)
    log("Keep Photos window closed")
    if response not in (Gtk.ResponseType.OK, Gtk.ResponseType.APPLY):
        return None
    return choices, side_by_side, clear_first, response == Gtk.ResponseType.OK


def keep_photos(image, choices, side_by_side, clear_first):
    """Store what a shuffle should do with each photo and with the first slide."""
    write_text(image, AUTO_PARASITE,
               json.dumps({**auto_settings(image), "clear_first": clear_first}))
    for layer, choice_id in choices.items():
        layer.set_visible(choice_id != "hidden")
        if choice_id in (KEEP_PLACE, KEEP_START):
            write_text(layer, KEEP_PARASITE, choice_id)
        elif read_text(layer, KEEP_PARASITE):
            layer.detach_parasite(KEEP_PARASITE)
        if read_text(layer, PAIR_PARASITE):
            layer.detach_parasite(PAIR_PARASITE)
    for number, (left, right) in enumerate(side_by_side):
        write_text(left, PAIR_PARASITE, f"{number} left")
        write_text(right, PAIR_PARASITE, f"{number} right")


class InstagramCarousel(Gimp.PlugIn):
    def do_set_i18n(self, _name):
        return False

    def do_query_procedures(self):
        return [PROC_NEW, PROC_ADD, PROC_SHUFFLE, PROC_KEEP, PROC_ARRANGE,
                PROC_SLIDES, PROC_EXPORT]

    def do_create_procedure(self, name):
        flags = GObject.ParamFlags.READWRITE
        if name == PROC_NEW:
            procedure = Gimp.Procedure.new(
                self, name, Gimp.PDBProcType.PLUGIN, self.run_new, None)
            procedure.add_enum_argument(
                "run-mode", "Run mode", "", Gimp.RunMode, Gimp.RunMode.INTERACTIVE, flags)
            label, summary = "_1. New Canvas...", "Make a blank carousel canvas with slide guides"
            procedure.add_choice_argument(
                "ratio", "_Shape", "", choice(("4x5", "4:5 (1080 x 1350)"),
                                              ("3x4", "3:4 (1080 x 1440)")), "4x5", flags)
            procedure.add_int_argument(
                "slides", "S_lides", "", 1, MAX_SLIDES, MAX_SLIDES, flags)
            procedure.add_choice_argument(
                "size", "Si_ze", "", choice(("1x", "Instagram size"),
                                            ("2x", "Double size, for more editing")), "1x", flags)
            procedure.add_boolean_argument(
                "hdr", "_HDR", "Keep highlights brighter than white", True, flags)
            procedure.add_image_return_value("image", "Image", "", False, flags)
        else:
            run, label, summary = {
                PROC_ADD: (self.run_add, "_2. Add Photos...",
                           "Load photos onto the canvas and place them"),
                PROC_SHUFFLE: (self.run_shuffle, "_3. Shuffle Again",
                               "Lay the photos out in a new random order"),
                PROC_KEEP: (self.run_keep, "_4. Keep Photos...",
                            "Choose photos that stay in place or start the carousel"),
                PROC_ARRANGE: (self.run_arrange, "_5. Change Layout...",
                               "Switch between auto, side by side and one photo per slide"),
                PROC_SLIDES: (self.run_slides, "_6. Change Slides...",
                              "Add or remove slides at the end of the canvas"),
                PROC_EXPORT: (self.run_export, "_7. Export for Lightroom...",
                              "Save each slide as a TIFF that keeps HDR and colour"),
            }[name]
            procedure = Gimp.ImageProcedure.new(
                self, name, Gimp.PDBProcType.PLUGIN, run, None)
            procedure.set_image_types("RGB*")
            procedure.set_sensitivity_mask(
                Gimp.ProcedureSensitivityMask.DRAWABLE
                | Gimp.ProcedureSensitivityMask.DRAWABLES
                | Gimp.ProcedureSensitivityMask.NO_DRAWABLES)
            if name in (PROC_ADD, PROC_ARRANGE):
                procedure.add_choice_argument(
                    "layout", "_Layout", "", layout_choice(), "auto", flags)
                procedure.add_int_argument(
                    "slides", "_Slides", "The canvas gets this many slides. 0 keeps its count.",
                    0, MAX_SLIDES, 0, flags)
                procedure.add_boolean_argument(
                    "add-slides", "A_dd slides if the photos need more room",
                    "When this is off, the canvas always keeps the number of slides you chose.",
                    False, flags)
                procedure.add_boolean_argument(
                    "clear-first", "Auto: only a big photo on the _first slide",
                    "Small photos and stacked pairs stay off the first slide.", False, flags)
                procedure.add_choice_argument(
                    "edge", "Auto: edge of photos on _top", "",
                    choice(("black", "Thin black line"), ("white", "White border"),
                           ("none", "None")), "black", flags)
            if name == PROC_ADD:
                procedure.add_string_argument(
                    "files", "Files", "Paths, one per line (for scripts)", "", flags)
                procedure.add_string_argument(
                    "start", "Start photo", "Path of one of the files (for scripts)", "", flags)
            if name == PROC_SLIDES:
                procedure.add_int_argument(
                    "slides", "_Slides", "Slides are added or removed on the right.",
                    1, MAX_SLIDES, 10, flags)
                procedure.add_boolean_argument(
                    "shuffle", "S_huffle the photos to fit",
                    "When this is off, the photos stay where they are.", False, flags)
            if name == PROC_EXPORT:
                procedure.add_file_argument(
                    "folder", "_Folder", "", Gimp.FileChooserAction.SELECT_FOLDER, False,
                    Gio.File.new_for_path(
                        GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_PICTURES)
                        or GLib.get_home_dir()), flags)
                procedure.add_string_argument(
                    "prefix", "File _name", "", "carousel", flags)
        procedure.set_menu_label(label)
        procedure.add_menu_path(MENU)
        procedure.set_documentation(summary, summary, name)
        procedure.set_attribution("Sable888", "Sable888", "2026")
        return procedure

    @staticmethod
    def finish(procedure, action):
        """Run an action and turn problems into a message GIMP shows."""
        log(f"{procedure.get_name()} started, version {VERSION}")
        try:
            result = action()
            log("Finished")
            return result
        except (CarouselError, GLib.Error, OSError) as error:
            message = error.message if isinstance(error, GLib.Error) else str(error)
            log(f"Failed: {message}")
            return procedure.new_return_values(
                Gimp.PDBStatusType.EXECUTION_ERROR,
                GLib.Error.new_literal(
                    GLib.quark_from_string("instagram-carousel"), message, 0))

    @staticmethod
    def cancelled(procedure):
        return procedure.new_return_values(Gimp.PDBStatusType.CANCEL, None)

    @staticmethod
    def success(procedure, notes=()):
        for note in notes:
            Gimp.message(note)
        Gimp.displays_flush()
        return procedure.new_return_values(Gimp.PDBStatusType.SUCCESS, None)

    def run_new(self, procedure, config, _data):
        interactive = config.get_property("run-mode") == Gimp.RunMode.INTERACTIVE
        if interactive and not ask(procedure, config, ["ratio", "slides", "size", "hdr"]):
            return self.cancelled(procedure)
        image = new_canvas(
            config.get_property("ratio"), config.get_property("slides"),
            2 if config.get_property("size") == "2x" else 1, config.get_property("hdr"))
        if interactive:
            Gimp.Display.new(image)
        result = self.success(procedure)
        result.remove(1)
        result.insert(1, image)
        return result

    def run_add(self, procedure, run_mode, image, _drawables, config, _data):
        def action():
            slide_count(image)
            if run_mode == Gimp.RunMode.INTERACTIVE:
                files, start, window = ask_photos()
                config.set_property("slides", slide_count(image))
                if not files or not ask(
                        procedure, config, SETTINGS_SHOWN, window):
                    return self.cancelled(procedure)
            else:
                files = [Gio.File.new_for_path(path)
                         for path in config.get_property("files").splitlines() if path]
                start = config.get_property("start")
                start = Gio.File.new_for_path(start) if start else None
            with only_one(image):
                self.remember_auto(image, config)
                notes = add_photos(image, files, config.get_property("layout"),
                                   config.get_property("slides"), start)
            return self.success(procedure, notes)
        return self.finish(procedure, action)

    @staticmethod
    def remember_auto(image, config):
        """Shuffle Again has no window, so it reuses the last choices."""
        write_text(image, AUTO_PARASITE, json.dumps({
            "grow": config.get_property("add-slides"),
            "edge": config.get_property("edge"),
            "clear_first": config.get_property("clear-first"),
        }))

    def run_shuffle(self, procedure, _run_mode, image, _drawables, _config, _data):
        def action():
            with only_one(image):
                # Notes about the slides were shown when the photos were added.
                notes = [note for note in shuffle(image) if note in (SAME_NOTE, PAIR_NOTE)]
            return self.success(procedure, notes)
        return self.finish(procedure, action)

    def run_keep(self, procedure, run_mode, image, _drawables, _config, _data):
        def action():
            slide_count(image)
            if run_mode != Gimp.RunMode.INTERACTIVE:
                raise CarouselError("Keep Photos needs its window.")
            answer = ask_keep(image)
            if answer is None:
                return self.cancelled(procedure)
            choices, side_by_side, clear_first, shuffle_now = answer
            notes = []
            with only_one(image):
                image.undo_group_start()
                try:
                    keep_photos(image, choices, side_by_side, clear_first)
                    if shuffle_now:
                        notes = shuffle(image)
                finally:
                    image.undo_group_end()
            return self.success(procedure, notes)
        return self.finish(procedure, action)

    def run_arrange(self, procedure, run_mode, image, _drawables, config, _data):
        def action():
            slides = slide_count(image)
            if run_mode == Gimp.RunMode.INTERACTIVE:
                config.set_property("slides", slides)
                if not ask(procedure, config, SETTINGS_SHOWN):
                    return self.cancelled(procedure)
            with only_one(image):
                self.remember_auto(image, config)
                notes = arrange(image, config.get_property("layout"),
                                config.get_property("slides"))
            return self.success(procedure, notes)
        return self.finish(procedure, action)

    def run_slides(self, procedure, run_mode, image, _drawables, config, _data):
        def action():
            slides = slide_count(image)
            if run_mode == Gimp.RunMode.INTERACTIVE:
                config.set_property("slides", slides)
                if not ask(procedure, config, ["slides", "shuffle"]):
                    return self.cancelled(procedure)
            with only_one(image):
                # Someone who sets the count by hand wants to keep it.
                write_text(image, AUTO_PARASITE,
                           json.dumps({**auto_settings(image), "grow": False}))
                change = shuffle if config.get_property("shuffle") else change_slides
                notes = change(image, config.get_property("slides"))
            return self.success(procedure, notes)
        return self.finish(procedure, action)

    def run_export(self, procedure, run_mode, image, _drawables, config, _data):
        def action():
            if run_mode == Gimp.RunMode.INTERACTIVE and not ask(procedure, config):
                return self.cancelled(procedure)
            folder = config.get_property("folder").get_path()
            paths = export_slides(image, folder, config.get_property("prefix"))
            Gimp.message(f"Exported {len(paths)} slides to {folder}")
            return self.success(procedure)
        return self.finish(procedure, action)


Gimp.main(InstagramCarousel.__gtype__, sys.argv)
