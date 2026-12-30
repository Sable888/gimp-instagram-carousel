#!/usr/bin/env python3
"""Instagram Carousel for GIMP 3.2: canvas, photo layout and HDR-safe export."""

import base64
import json
import math
import os
import random
import re
import struct
import sys

import gi

gi.require_version("Gimp", "3.0")
from gi.repository import Gimp, Gio, GLib, GObject

MENU = "<Image>/Carousel"
PROC_NEW = "plug-in-instagram-carousel-new"
PROC_ADD = "plug-in-instagram-carousel-add-photos"
PROC_SHUFFLE = "plug-in-instagram-carousel-shuffle"
PROC_ARRANGE = "plug-in-instagram-carousel-arrange"
PROC_EXPORT = "plug-in-instagram-carousel-export"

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

PHOTO_TYPES = ("tif", "tiff", "psd", "exr", "jxl", "avif", "heic", "png", "jpg", "jpeg")

SHUFFLE_TRIES = 2000
MAX_ZOOM = 1.15
# Share of a photo's width that auto layout may cover up to save a whole slide.
MAX_TRIM = 0.05
# Photos at least this wide for their height are landscapes and can share a slide.
LANDSCAPE_RATIO = 1.2
# Auto picks a slide count that this share of the photos' width fills as backgrounds.
BACKGROUND_SHARE = 0.6
MAX_SMALL_PER_SLIDE = 3
# Size range of the small photos on top, as a share of the slide width.
SMALL_LANDSCAPE = (0.42, 0.70)
SMALL_PORTRAIT = (0.30, 0.50)
# Edge around photos on top: colour and width at Instagram size.
EDGES = {"black": ("black", 3), "white": ("white", 6)}
# How often a shuffle uses a full-height portrait on top, and overlapping small photos.
STRIP_CHANCE = 0.4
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


def photo_layers(image):
    """Visible photos, bottom of the layer stack first."""
    return [
        layer for layer in reversed(image.get_layers())
        if layer.get_visible() and not is_background(layer)
        # The old template's locked-size white layer
        and not (layer.get_name() == "Background"
                 and layer.get_width() == image.get_width()
                 and layer.get_height() == image.get_height())
    ]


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
    ratio = layer.get_width() / layer.get_height()

    new_width, new_height = placed_size(image, layout, ratio)
    fit_layer(layer, new_width, new_height)
    if layout == "row":
        layer.set_offsets(left, 0)
        return left + new_width

    slide_left = slide * slide_width
    x, y = (slide_width - new_width) // 2, (height - new_height) // 2
    if layout == "fill":
        # Trim the overhang so it can't cover the neighbouring slides.
        layer.resize(slide_width, height, x, y)
        x = y = 0
    layer.set_offsets(slide_left + x, y)
    return slide_left + slide_width


def set_scaling_quality():
    Gimp.context_set_interpolation(Gimp.InterpolationType.CUBIC)


def arrange(image, layout, wanted=0):
    layers = photo_layers(image)
    if not layers:
        raise CarouselError("There are no photos on this canvas yet.")
    slide_count(image)
    if layout == "auto":
        slides = shuffle(image, wanted)
        if wanted not in (0, slides):
            return [f"These photos can't fill {wanted} slides, so auto used {slides}."]
        return []
    image.undo_group_start()
    Gimp.context_push()
    try:
        set_scaling_quality()
        left = 0
        for slide, layer in enumerate(layers):
            left = place_layer(image, layer, layout, slide, left)
        grow_canvas(image, left)
    finally:
        Gimp.context_pop()
        image.undo_group_end()
    return []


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
        return layer, photo_is_hdr
    finally:
        for temporary in (photo, work):
            if temporary is not None:
                temporary.delete()


# --- Auto layout ------------------------------------------------------------


def pick_backgrounds(ratios, widths, height, slides, slide_width):
    """Randomly choose what fills the slides from edge to edge.

    Returns blocks as [(photo indexes from top to bottom, narrowest width that fills the
    height)], or None if nothing fits. A block is one full-height photo, or two landscapes
    one above the other. Photos in no block go on top at a small size. Most results have
    both a pair and small photos, but the mix changes from one call to the next.
    """
    total = slides * slide_width
    landscapes = [i for i, ratio in enumerate(ratios) if ratio >= LANDSCAPE_RATIO]
    want_pair, want_small = random.random() < 0.85, random.random() < 0.9
    for zoom in (MAX_ZOOM, 1.3):
        fallback = None
        for _ in range(SHUFFLE_TRIES):
            most_pairs = min(len(landscapes) // 2, 1 + slides // 6)
            # Zero stays possible: some slide counts can only be filled without a pair.
            pairs = random.randint(0, most_pairs) if want_pair else 0
            stacked = random.sample(landscapes, 2 * pairs)
            blocks = [([i], widths[i]) for i in range(len(ratios)) if i not in stacked]
            for top, bottom in zip(stacked[::2], stacked[1::2]):
                blocks.append(([top, bottom],
                               round(height / (1 / ratios[top] + 1 / ratios[bottom]))))
            random.shuffle(blocks)
            chosen, used = [], 0
            for photos, width in blocks:
                if (used + width) * (1 - MAX_TRIM) <= total:
                    chosen.append((photos, width))
                    used += width
                # Stop early at random, so photos that just fit aren't always used up.
                if used * zoom >= total and random.random() < 0.5:
                    break
            small = len(ratios) - sum(len(photos) for photos, _ in chosen)
            if used * zoom < total or small > MAX_SMALL_PER_SLIDE * slides:
                continue
            has_pair = any(len(photos) == 2 for photos, _ in chosen)
            if has_pair == want_pair and (small > 0) == want_small:
                return chosen
            fallback = fallback or chosen
        if fallback:
            return fallback
    return None


def choose_slides(ratios, widths, height, slide_width, wanted):
    """Pick the slide count and what fills it, as (slides, blocks).

    Uses the wanted count if the photos can fill it, else the best count for them.
    """
    ideal = min(MAX_SLIDES, max(1, round(sum(widths) * BACKGROUND_SHARE / slide_width)))
    others = sorted(range(1, MAX_SLIDES + 1), key=lambda n: abs(n - ideal))
    for slides in [wanted] + others:
        blocks = pick_backgrounds(ratios, widths, height, slides, slide_width)
        if blocks:
            return slides, blocks
    raise CarouselError(
        f"These photos don't fit on {MAX_SLIDES} slides. Hide some of the photo layers.")


def plan_backgrounds(blocks, slide_width, slides):
    """Randomly order blocks and choose where each starts, leaving no gaps.

    Returns [(block index, left, width), ...] from left to right. Each block is enlarged a
    little to use up the spare space, so some edges land on slide lines and others between
    them. If the blocks are slightly too wide, they come out narrower than their width and
    the next one covers the difference.

    Of several random plans it takes the one that best opens with a big photo and keeps the
    middle of the big photos, where the subject often is, away from the slide lines.
    """
    widths = [width for _, width in blocks]
    total = slides * slide_width
    if sum(widths) > total:
        # Trim a little more than needed, to leave room for varied edges.
        keep = max(1 - MAX_TRIM, 0.97 * total / sum(widths))
        widths = [math.floor(width * keep) for width in widths]
    spare = total - sum(widths)

    def random_plan():
        order = random.sample(range(len(widths)), len(widths))
        cuts = sorted(random.randint(0, spare) for _ in order[1:])
        edges, used = [0], 0
        for index, cut in zip(order, cuts):
            used += widths[index]
            narrowest = edges[-1] + widths[index]
            edge = max(narrowest, used + cut)
            line = round(edge / slide_width) * slide_width
            # Snap about half of the edges that can reach a slide line.
            if narrowest <= line <= used + spare and random.random() < 0.5:
                edge = line
            edges.append(edge)
        edges.append(total)
        return [(index, start, end - start)
                for index, start, end in zip(order, edges, edges[1:])]

    def faults(plan):
        zoom = max(width / widths[index] for index, _, width in plan)
        on_line = [left % slide_width == 0 for _, left, _ in plan[1:]]
        cut_middles = 0
        for index, left, width in plan:
            middle = (left + width / 2) / slide_width
            if len(blocks[index][0]) == 1 and abs(middle - round(middle)) < 0.15:
                cut_middles += 1
        return (max(zoom, MAX_ZOOM), not (any(on_line) and not all(on_line)),
                len(blocks[plan[0][0]][0]) == 2, cut_middles)

    plans = (random_plan() for _ in range(SHUFFLE_TRIES))
    good, best = [], random_plan()
    for plan in plans:
        if faults(plan)[0] == MAX_ZOOM:
            good.append(plan)
            if len(good) == 30:
                break
        elif not good and faults(plan) < faults(best):
            best = plan
    return min(good, key=faults) if good else best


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
    """Width over height of the whole photo, even if the layer has been cropped."""
    stored = read_text(layer, RATIO_PARASITE)
    if stored and source_file(layer) is not None:
        return float(stored)
    return layer.get_width() / layer.get_height()


def resized_photo(image, layer, width, height):
    """The photo at a new size, reloaded from its file so shuffling never softens it."""
    if (layer.get_width(), layer.get_height()) == (width, height):
        return layer
    uncropped = abs(layer.get_width() - layer.get_height() * photo_ratio(layer)) <= 2
    if (uncropped and layer.get_height() >= max(height, image.get_height())
            and read_text(layer, EDGE_PARASITE) is None):
        # Shrinking a full-height photo once is sharp enough, and much faster than reloading.
        fit_layer(layer, width, height)
        return layer
    file = source_file(layer)
    if file is None:
        fit_layer(layer, width, height)
        return layer
    fresh, _ = load_photo(image, file, size=(width, height))
    name = layer.get_name()
    image.insert_layer(fresh, None, image.get_item_position(layer))
    image.remove_layer(layer)
    fresh.set_name(name)
    return fresh


def busy_map(image, columns, rows):
    """How eye-catching each part of the canvas is, as a summed-area table.

    Edges and colours unlike the rest of their surroundings count as eye-catching, which is
    a rough guide to where the subject is. Returns None if the pixels can't be read.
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


def plan_strip(ratio, big_photos, slide_width, height, table):
    """Place a full-height portrait on a big photo that stays visible on both sides.

    big_photos holds their (left, right). Returns (left, top, width, height) or None.
    """
    width, visible = round(height * ratio), round(0.2 * slide_width)
    options = []
    for start, end in big_photos:
        room = (start + visible, end - visible - width)
        if room[0] <= room[1]:
            options += [(random.randint(*room), 0, width, height) for _ in range(6)]
    if not options:
        return None
    if table:
        scale = (len(table) - 1) / height
        options.sort(key=lambda box: busyness(table, scale, *box))
    return random.choice(options[:max(1, len(options) // 3)])


def plan_small_photos(ratios, slides, slide_width, height, table, pairs, strip=None,
                      retries=5):
    """Choose sizes and places for the small photos, as (left, top, width, height).

    They are spread along the carousel, sometimes with two overlapping at a corner and
    otherwise without touching each other or the strip. About half cross a slide
    line, and quieter parts of the backgrounds are preferred. pairs holds the (left, right)
    of stacked photos, which are kept clear if possible because they are small already.
    """
    canvas_width, margin = slides * slide_width, round(0.04 * slide_width)
    scale = (len(table) - 1) / height if table else 0
    stretch = canvas_width / max(1, len(ratios))
    stretches = random.sample(range(len(ratios)), len(ratios))
    placed = []
    overlaps = len(ratios) > 1 and random.random() < OVERLAP_CHANCE
    for ratio, section in zip(ratios, stretches):
        crosses = slides > 1 and random.random() < 0.5
        # The second small photo joins the first one when this shuffle has an overlap.
        partner = placed[0] if overlaps and len(placed) == 1 else None
        options = []
        for attempt in range(600):
            # Give up the finer wishes one by one if the space is tight.
            shrink = 1 if attempt < 300 else 0.75
            low, high = SMALL_LANDSCAPE if ratio >= 1 else SMALL_PORTRAIT
            width = round(random.uniform(low, high) * slide_width * shrink)
            photo_height = round(width / ratio)
            if photo_height > 0.6 * height:
                photo_height = round(0.6 * height)
                width = round(photo_height * ratio)
            width = min(width, canvas_width - 2 * margin)
            spread = stretch if attempt < 450 else canvas_width
            middle = (section + 0.5) * stretch + random.uniform(-0.5, 0.5) * spread
            left = round(min(max(middle - width / 2, margin), canvas_width - margin - width))
            top = random.randint(margin, max(margin, height - margin - photo_height))
            if partner and attempt < 450:
                x, y, w, h = partner
                left = random.choice((x - width + round(0.3 * w), x + round(0.7 * w)))
                top = random.choice((y - photo_height + round(0.35 * h), y + round(0.65 * h)))
                if not (margin <= left <= canvas_width - margin - width
                        and margin <= top <= height - margin - photo_height):
                    continue
            others = placed if not partner or attempt >= 450 else []
            if any(left < x + w + margin and x < left + width + margin
                   and top < y + h + margin and y < top + photo_height + margin
                   for x, y, w, h in others + ([strip] if strip else [])):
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
        if not options and retries:
            return plan_small_photos(ratios, slides, slide_width, height, table, pairs,
                                     strip, retries - 1)
        if not options:
            raise CarouselError("There isn't room for this many small photos. "
                                "Use more slides, or hide some of the photo layers.")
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


def auto_settings(image):
    settings = {"wide_portraits": False, "edge": "black"}
    settings.update(json.loads(read_text(image, AUTO_PARASITE) or "{}"))
    return settings


def shuffle(image, wanted=0):
    """Lay every photo out as a new random collage. Returns the number of slides.

    Some photos fill the height, some landscapes are stacked in pairs, and the others go on
    top at a small size.
    The canvas keeps its slide count, or takes the wanted one, if the photos can fill it.
    """
    layers = photo_layers(image)
    if not layers:
        raise CarouselError("There are no photos on this canvas yet.")
    slide_width, height = image.get_width() // slide_count(image), image.get_height()
    settings = auto_settings(image)
    ratios = [photo_ratio(layer) for layer in layers]
    widths = [
        2 * slide_width if settings["wide_portraits"] and ratio < 1 else round(height * ratio)
        for ratio in ratios
    ]
    slides, blocks = choose_slides(
        ratios, widths, height, slide_width, wanted or slide_count(image))
    large = {index for photos, _ in blocks for index in photos}
    small = [index for index in range(len(layers)) if index not in large]
    plan = plan_backgrounds(blocks, slide_width, slides)

    image.undo_group_start()
    Gimp.context_push()
    try:
        set_scaling_quality()
        resize_canvas(image, slides, slide_width)
        for index in small:
            layers[index].set_visible(False)
        done = 0
        pairs, big_photos = [], []
        for position, left, width in plan:
            photos, full_width = blocks[position]
            (pairs if len(photos) == 2 else big_photos).append((left, left + width))
            # A trimmed block keeps its full size; its right edge goes under the next one.
            width = max(width, full_width)
            heights = [round(width / ratios[index]) for index in photos]
            # Rounding can leave the block a pixel short of the bottom.
            heights[-1] += max(0, height - sum(heights))
            # Extra height hangs off the canvas, so the photo can still be moved up or down.
            top = (height - sum(heights)) // 2
            for index, photo_height in zip(photos, heights):
                Gimp.progress_init(f"Placing photo {done + 1} of {len(layers)}")
                layer = resized_photo(image, layers[index], width, photo_height)
                layer.set_offsets(left, top)
                top += photo_height
                # Keep the layer list in slide order, the first photo lowest.
                image.reorder_item(layer, None, 0)
                done += 1
                Gimp.progress_update(done / len(layers))

        rows = 60
        table = busy_map(image, round(image.get_width() * rows / height), rows) if small else None
        boxes = {}
        portraits = [index for index in small if ratios[index] < 1]
        if portraits and random.random() < STRIP_CHANCE:
            index = random.choice(portraits)
            strip = plan_strip(ratios[index], big_photos, slide_width, height, table)
            if strip:
                boxes[index] = strip
        rest = [index for index in small if index not in boxes]
        boxes.update(zip(rest, plan_small_photos(
            [ratios[index] for index in rest], slides, slide_width, height, table, pairs,
            next(iter(boxes.values()), None))))
        for index, (left, top, width, photo_height) in sorted(
                boxes.items(), key=lambda item: item[1]):
            Gimp.progress_init(f"Placing photo {done + 1} of {len(layers)}")
            layer = resized_photo(image, layers[index], width, photo_height)
            layer.set_offsets(left, top)
            layer.set_visible(True)
            if settings["edge"] in EDGES and read_text(layer, EDGE_PARASITE) is None:
                add_edge(layer, settings["edge"], slide_width)
            image.reorder_item(layer, None, 0)
            done += 1
            Gimp.progress_update(done / len(layers))
    finally:
        for index in small:
            # Only still hidden if something went wrong before they were placed.
            if layers[index].is_valid():
                layers[index].set_visible(True)
        Gimp.context_pop()
        image.undo_group_end()
    return slides


def add_photos(image, files, layout, wanted=0):
    """Load photos after the ones already placed, each scaled as it arrives."""
    slides = slide_count(image)
    slide_width = image.get_width() // slides
    left = max([horizontal_span(layer)[1] for layer in photo_layers(image)], default=0)
    slide = -(-left // slide_width)
    clipped_hdr = False

    image.undo_group_start()
    Gimp.context_push()
    try:
        set_scaling_quality()
        for index, file in enumerate(files):
            Gimp.progress_init(f"Adding photo {index + 1} of {len(files)}")
            # Auto layout sizes the photos itself once they are all here.
            first_layout = "row" if layout == "auto" else layout
            layer, photo_is_hdr = load_photo(image, file, first_layout)
            clipped_hdr |= photo_is_hdr and not is_hdr(image)
            image.insert_layer(layer, None, 0)
            left = place_layer(image, layer, first_layout, slide + index, left)
            Gimp.progress_update((index + 1) / len(files))
        if layout == "auto":
            slides, left = shuffle(image, wanted), 0
        else:
            grow_canvas(image, left)
    finally:
        Gimp.context_pop()
        image.undo_group_end()

    notes = []
    if layout == "auto" and wanted not in (0, slides):
        notes.append(f"These photos can't fill {wanted} slides, so auto used {slides}.")
    if clipped_hdr:
        notes.append("This canvas isn't HDR, so highlights brighter than white were cut "
                     "off. Make an HDR canvas with Carousel > New Canvas to keep them.")
    if left > image.get_width():
        notes.append(f"The photos need more than {MAX_SLIDES} slides. Anything past the "
                     "last slide won't be exported.")
    return notes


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
    layers = photo_layers(image)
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
    dialog = GimpUi.ProcedureDialog.new(procedure, config, title)
    dialog.fill(fields)
    if previous is not None:
        def close_previous():
            dialog.present()
            previous.destroy()
            return GLib.SOURCE_REMOVE

        dialog.connect("map", lambda _dialog: GLib.idle_add(close_previous))
    accepted = dialog.run()
    dialog.destroy()
    return accepted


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

    Returns the photos in file-name order and the window, which is still open. There are no
    photos and no window if the user cancelled.
    """
    gi.require_version("Gtk", "3.0")
    gi.require_version("Gdk", "3.0")
    gi.require_version("GimpUi", "3.0")
    from gi.repository import Gdk, GimpUi, Gtk

    GimpUi.init("instagram_carousel")
    chosen = {}

    window = Gtk.Dialog(title="Add Photos")
    window.set_default_size(460, 380)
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
    area.pack_start(heading, False, False, 0)
    area.pack_start(status, False, False, 0)
    area.pack_start(scroller, True, True, 0)
    area.pack_start(buttons, False, False, 0)

    def show(note=""):
        photos = sorted(chosen.values(), key=natural_order)
        names.set_text("\n".join(photo.get_basename() for photo in photos))
        count = len(photos)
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
        return [], None
    window.set_sensitive(False)
    return sorted(chosen.values(), key=natural_order), window


class InstagramCarousel(Gimp.PlugIn):
    def do_set_i18n(self, _name):
        return False

    def do_query_procedures(self):
        return [PROC_NEW, PROC_ADD, PROC_SHUFFLE, PROC_ARRANGE, PROC_EXPORT]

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
                PROC_ARRANGE: (self.run_arrange, "_4. Rearrange Photos...",
                               "Scale and place every photo again, in layer order"),
                PROC_EXPORT: (self.run_export, "_5. Export for Lightroom...",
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
                    "slides", "Auto: _slides (0 = same as canvas)",
                    "If the photos can't fill this many, the closest good count is used.",
                    0, MAX_SLIDES, 0, flags)
                procedure.add_choice_argument(
                    "edge", "Auto: edge of photos on _top", "",
                    choice(("black", "Thin black line"), ("white", "White border"),
                           ("none", "None")), "black", flags)
                procedure.add_boolean_argument(
                    "wide-portraits", "Auto: _enlarge background portraits across two slides",
                    "Crops the top and bottom of those portraits.", False, flags)
            if name == PROC_ADD:
                procedure.add_string_argument(
                    "files", "Files", "Paths, one per line (for scripts)", "", flags)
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
        try:
            return action()
        except (CarouselError, GLib.Error, OSError) as error:
            message = error.message if isinstance(error, GLib.Error) else str(error)
            return procedure.new_return_values(
                Gimp.PDBStatusType.EXECUTION_ERROR,
                GLib.Error.new_literal(
                    GLib.quark_from_string("instagram-carousel"), message, 0))

    @staticmethod
    def cancelled(procedure):
        return procedure.new_return_values(Gimp.PDBStatusType.CANCEL, None)

    @staticmethod
    def success(procedure):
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
                files, window = ask_photos()
                if not files or not ask(
                        procedure, config, ["layout", "slides", "edge", "wide-portraits"],
                        window):
                    return self.cancelled(procedure)
            else:
                files = [Gio.File.new_for_path(path)
                         for path in config.get_property("files").splitlines() if path]
            self.remember_auto(image, config)
            for note in add_photos(image, files, config.get_property("layout"),
                                   config.get_property("slides")):
                Gimp.message(note)
            return self.success(procedure)
        return self.finish(procedure, action)

    @staticmethod
    def remember_auto(image, config):
        """Shuffle Again has no window, so it reuses the last choices."""
        write_text(image, AUTO_PARASITE, json.dumps({
            "wide_portraits": config.get_property("wide-portraits"),
            "edge": config.get_property("edge"),
        }))

    def run_shuffle(self, procedure, _run_mode, image, _drawables, _config, _data):
        def action():
            shuffle(image)
            return self.success(procedure)
        return self.finish(procedure, action)

    def run_arrange(self, procedure, run_mode, image, _drawables, config, _data):
        def action():
            if run_mode == Gimp.RunMode.INTERACTIVE and not ask(procedure, config):
                return self.cancelled(procedure)
            self.remember_auto(image, config)
            for note in arrange(image, config.get_property("layout"),
                                config.get_property("slides")):
                Gimp.message(note)
            return self.success(procedure)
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
