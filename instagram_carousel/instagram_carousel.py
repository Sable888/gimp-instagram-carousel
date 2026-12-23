#!/usr/bin/env python3
"""Instagram Carousel for GIMP 3.2: canvas, photo layout and HDR-safe export."""

import base64
import os
import re
import struct
import sys

import gi

gi.require_version("Gimp", "3.0")
from gi.repository import Gimp, Gio, GLib, GObject

MENU = "<Image>/Carousel"
PROC_NEW = "plug-in-instagram-carousel-new"
PROC_ADD = "plug-in-instagram-carousel-add-photos"
PROC_ARRANGE = "plug-in-instagram-carousel-arrange"
PROC_EXPORT = "plug-in-instagram-carousel-export"

SLIDE_WIDTH = 1080
RATIOS = {"4x5": 1350, "3x4": 1440}
MAX_SLIDES = 20

BACKGROUND_NAME = "Carousel background"
SLIDES_PARASITE = "instagram-carousel-slides"
METADATA_PARASITE = "instagram-carousel-metadata"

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

    for index in range(1, slides):
        image.add_vguide(index * slide_width)
    image.attach_parasite(Gimp.Parasite.new(
        SLIDES_PARASITE, Gimp.PARASITE_PERSISTENT, str(slides).encode("ascii")))
    image.undo_enable()
    image.clean_all()
    return image


def fit_layer(layer, width, height):
    if (layer.get_width(), layer.get_height()) != (width, height):
        layer.scale(width, height, False)


def place_layer(image, layer, layout, slide, left):
    """Scale and position one photo. Returns the x position where the next one starts."""
    height = image.get_height()
    slide_width = image.get_width() // slide_count(image)
    ratio = layer.get_width() / layer.get_height()

    if layout == "row":
        width = max(1, round(height * ratio))
        fit_layer(layer, width, height)
        layer.set_offsets(left, 0)
        return left + width

    slide_left = slide * slide_width
    wider = ratio > slide_width / height
    if (layout == "fill") == wider:
        new_width, new_height = max(1, round(height * ratio)), height
    else:
        new_width, new_height = slide_width, max(1, round(slide_width / ratio))
    fit_layer(layer, new_width, new_height)
    x, y = (slide_width - new_width) // 2, (height - new_height) // 2
    if layout == "fill":
        # Trim the overhang so it can't cover the neighbouring slides.
        layer.resize(slide_width, height, x, y)
        x = y = 0
    layer.set_offsets(slide_left + x, y)
    return slide_left + slide_width


def set_scaling_quality():
    Gimp.context_set_interpolation(Gimp.InterpolationType.CUBIC)


def arrange(image, layout):
    layers = photo_layers(image)
    if not layers:
        raise CarouselError("There are no photos on this canvas yet.")
    slide_count(image)
    image.undo_group_start()
    Gimp.context_push()
    try:
        set_scaling_quality()
        left = 0
        for slide, layer in enumerate(layers):
            left = place_layer(image, layer, layout, slide, left)
    finally:
        Gimp.context_pop()
        image.undo_group_end()
    return left


def add_photos(image, files, layout):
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
            photo = Gimp.file_load(Gimp.RunMode.NONINTERACTIVE, file)
            if photo is None:
                raise CarouselError(
                    f"GIMP couldn't open {file.get_parse_name()}. "
                    f"{Gimp.get_pdb().get_last_error() or ''}".strip())
            try:
                photo.flatten() if len(photo.get_layers()) > 1 else None
                clipped_hdr |= is_hdr(photo) and not is_hdr(image)
                metadata = photo.get_metadata()
                layer = Gimp.Layer.new_from_drawable(photo.get_layers()[0], image)
            finally:
                photo.delete()
            layer.set_name(os.path.splitext(file.get_basename())[0])
            layer.set_visible(True)
            image.insert_layer(layer, None, 0)
            if metadata is not None:
                layer.attach_parasite(Gimp.Parasite.new(
                    METADATA_PARASITE, Gimp.PARASITE_PERSISTENT,
                    base64.b64encode(metadata.serialize().encode("utf-8"))))
            left = place_layer(image, layer, layout, slide + index, left)
            Gimp.progress_update((index + 1) / len(files))
    finally:
        Gimp.context_pop()
        image.undo_group_end()

    notes = []
    if clipped_hdr:
        notes.append("This canvas isn't HDR, so highlights brighter than white were cut "
                     "off. Make an HDR canvas with Carousel > New Canvas to keep them.")
    if left > image.get_width():
        notes.append("The photos are wider than the canvas. Anything past the last slide "
                     "won't be exported.")
    return notes


def slide_metadata(layers, left, right):
    """Metadata of the photo that covers most of the slide."""
    best, best_cover = None, 0
    for layer in layers:
        start, end = horizontal_span(layer)
        cover = min(end, right) - max(start, left)
        parasite = layer.get_parasite(METADATA_PARASITE)
        if cover > best_cover and parasite is not None:
            best, best_cover = parasite, cover
    if best is None:
        return None
    # Stored as base64 because GIMP's Python bindings only accept ASCII parasite data.
    return Gimp.Metadata.deserialize(base64.b64decode(bytes(best.get_data())).decode("utf-8"))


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
        ("row", "Side by side, full height"),
        ("fill", "One photo per slide, cropped to fill"),
        ("fit", "One photo per slide, whole photo"),
    )


def ask(procedure, config, fields=None):
    """Show the standard settings window. True if the user pressed OK."""
    gi.require_version("GimpUi", "3.0")
    from gi.repository import GimpUi

    title = re.sub(r"^_\d\. |\.\.\.$", "", procedure.get_menu_label())
    GimpUi.init("instagram_carousel")
    dialog = GimpUi.ProcedureDialog.new(procedure, config, title)
    dialog.fill(fields)
    accepted = dialog.run()
    dialog.destroy()
    return accepted


def ask_photos():
    gi.require_version("Gtk", "3.0")
    gi.require_version("GimpUi", "3.0")
    from gi.repository import GimpUi, Gtk

    GimpUi.init("instagram_carousel")
    chooser = Gtk.FileChooserNative.new(
        "Choose photos, in any order (they are placed by file name)", None,
        Gtk.FileChooserAction.OPEN, "Add", "Cancel")
    chooser.set_select_multiple(True)
    photos = Gtk.FileFilter()
    photos.set_name("Photos")
    for extension in ("tif", "tiff", "psd", "exr", "jxl", "avif", "heic", "png", "jpg", "jpeg"):
        photos.add_pattern(f"*.{extension}")
        photos.add_pattern(f"*.{extension.upper()}")
    chooser.add_filter(photos)
    chosen = chooser.get_files() if chooser.run() == Gtk.ResponseType.ACCEPT else []
    chooser.destroy()

    def natural(file):
        return [int(part) if part.isdigit() else part.lower()
                for part in re.split(r"(\d+)", file.get_basename())]

    return sorted(chosen, key=natural)


class InstagramCarousel(Gimp.PlugIn):
    def do_set_i18n(self, _name):
        return False

    def do_query_procedures(self):
        return [PROC_NEW, PROC_ADD, PROC_ARRANGE, PROC_EXPORT]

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
                PROC_ARRANGE: (self.run_arrange, "_3. Rearrange Photos...",
                               "Scale and place every photo again, in layer order"),
                PROC_EXPORT: (self.run_export, "_4. Export for Lightroom...",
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
                    "layout", "_Layout", "", layout_choice(), "row", flags)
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
                files = ask_photos()
                if not files or not ask(procedure, config, ["layout"]):
                    return self.cancelled(procedure)
            else:
                files = [Gio.File.new_for_path(path)
                         for path in config.get_property("files").splitlines() if path]
            for note in add_photos(image, files, config.get_property("layout")):
                Gimp.message(note)
            return self.success(procedure)
        return self.finish(procedure, action)

    def run_arrange(self, procedure, run_mode, image, _drawables, config, _data):
        def action():
            if run_mode == Gimp.RunMode.INTERACTIVE and not ask(procedure, config):
                return self.cancelled(procedure)
            arrange(image, config.get_property("layout"))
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
