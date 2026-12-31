# Instagram Carousel for GIMP

A GIMP plug-in for laying out seamless Instagram carousels and exporting the slides as TIFFs that keep HDR highlights, wide colour and copyright info. It adds its own **Carousel** tab to GIMP's menu bar.

![Five slides: a purple sunset, a ring of coloured moons, two small bordered photos overlapping, and a stacked pair](docs/images/example-night-sky.jpg)

*Six photos on five slides, laid out by one shuffle. The dotted lines show where the slides split and aren't part of the export.*

- Blank 4:5 or 3:4 canvases, up to 20 slides, with guides in place
- One-click random layouts that you can still adjust by hand
- HDR from Lightroom to GIMP and back

Works with GIMP 3.2. Tested with 3.2.8 on Windows, Linux and Mac (macOS 15, Apple silicon and Intel). The Mac test was automated and used made-up HDR photos, so please open an issue if something looks wrong on yours.

## Install

1. Open the [latest release](https://github.com/Sable888/gimp-instagram-carousel/releases/latest). Under **Assets**, download the zip whose name starts with `instagram_carousel`, not "Source code".
2. Unzip it and find the folder called `instagram_carousel`. Windows may put it inside another folder named after the zip, so open that one first.
3. Close GIMP, then drag that `instagram_carousel` folder into your GIMP plug-ins folder (see below for where it is).
4. Open GIMP. **Carousel** appears in the menu bar.

When it's in the right place, the plug-ins folder looks like this:

```
plug-ins
└── instagram_carousel
    └── instagram_carousel.py
```

### Where the plug-ins folder is

**Windows:** paste `%appdata%\GIMP\3.2\plug-ins\` into the File Explorer address bar to open the folder.

**Mac:** in Finder, choose **Go > Go to Folder** and paste `~/Library/Application Support/GIMP/3.2/plug-ins/`. If the folder doesn't exist, open GIMP once first.

**Linux:** the folder is `~/.config/GIMP/3.2/plug-ins/`.

### If the Carousel tab doesn't appear on a Mac

GIMP ignores plug-ins that aren't marked as runnable. The download already has that mark, but some unzip apps drop it. To set it again, open Terminal, paste this and restart GIMP:

```sh
chmod +x ~/Library/"Application Support"/GIMP/3.2/plug-ins/instagram_carousel/instagram_carousel.py
```

If macOS asks whether GIMP may use your Desktop, Documents or Downloads folder, allow it so the plug-in can read your photos and save the slides.

On Linux, the same `chmod +x` fix applies to the file in the Linux folder.

### Good to know

`instagram_carousel.py` must stay inside its `instagram_carousel` folder. If you had the old plug-ins, delete `batcher`, `slice_by_guides`, `Scale_and_Center_Layers` and `instagram_add_19_guides` from the plug-ins folder.

### If Carousel gets stuck

A command that hangs on one step stops by itself after two and a half minutes, and GIMP says the plug-in crashed. Use Edit > Undo if the canvas looks half done, then try again. The log in `instagram-carousel.log`, in the folder above `plug-ins`, shows where it got stuck. The version you are running is in the title of each Carousel window.

## Use

Everything is in the **Carousel** tab at the top of GIMP:

![The Carousel tab circled in GIMP's menu bar, above a shuffled carousel](docs/images/carousel-tab.jpg)

1. **New Canvas:** pick 4:5 or 3:4 and up to 20 slides. Guides mark where each slide starts.

   ![The New Canvas window, set to 3:4 and 10 slides](docs/images/new-canvas.png)

2. **Add Photos:** drag photos or a whole folder onto the window that opens, from File Explorer, Finder or any other file manager. Or click **Browse** to pick them. Pick a start photo if you want one (see [Keep Photos](#keep-photos)), then choose a layout.
   - *Auto:* shuffles the photos into a mix of big photos, stacked pairs and small photos on top, with no gaps. See below.
   - *Side by side, full height:* photos flow across the slides in file-name order. If they are too long for the canvas, they are made smaller to fit.
   - *One photo per slide, cropped to fill:* the overhang is trimmed off.
   - *One photo per slide, whole photo:* nothing is cropped.

   The canvas keeps the number of slides you chose, in every layout. Turn on **Add slides if the photos need more room** to let it grow, up to 20.
3. **Shuffle Again:** a new random auto layout, with one click and the same settings.
4. **Keep Photos:** choose photos that stay in place, stay side by side, or always open the carousel.
5. **Change Layout:** switches the photos already on the canvas to another layout from the list under **Add Photos**, such as one photo per slide, or changes its settings. The layouts other than auto move every photo, in layer order, bottom layer first.
6. **Change Slides:** adds or removes slides at the right end. The photos stay where they are, unless you turn on **Shuffle the photos to fit**.
7. **Export for Lightroom:** saves one flat TIFF per slide, with no layers. See [Lightroom settings](#lightroom-settings). Slides with no photo are skipped, and earlier exports are never overwritten.

### Auto layout

Each shuffle mixes three things, chosen at random:

- **Big photos** fill the full height, edge to edge. A 3:2 landscape covers about two slides and a portrait about one.
- **Stacked pairs** are two landscapes one above the other, about one slide wide.
- **Small photos** sit on top of the big ones at different sizes. About half cross a slide line. Sometimes two overlap at a corner; otherwise they keep clear of each other and of the stacked pairs. They prefer quiet parts of the photo underneath, which is a rough guess at keeping subjects clear.

A big portrait always stays within one slide and is never enlarged across two. Small photos, portraits included, can cross a slide line.

Small photos with a thin black line, some of them crossing slide lines:

![Five slides of red skies, a purple pylon and a red moon, with a small photo crossing the first slide line](docs/images/example-sunset.jpg)

Small photos with a white border:

![Five slides of a bonfire, light trails and glowing mushrooms, with two small bordered photos overlapping](docs/images/example-city-lights.jpg)

Auto prefers to open with a big photo and to keep the middle of big photos off the slide lines, when the sizes allow it. Edges between photos land on a slide line or between lines at random. Up to 5% of a photo's width may be tucked under the next photo.

Settings, in Add Photos and Change Layout:

- **Slides:** how many slides the canvas gets. Fewer slides means more small photos on top. If there are too few photos to fill them all, the slides at the end stay empty and aren't exported.
- **Add slides if the photos need more room:** lets auto use more slides than that when there are many photos. Off unless you turn it on.
- **Only a big photo on the first slide:** keeps small photos and stacked pairs off the first slide, with or without a start photo. It is also in Keep Photos.
- **Edge of photos on top:** a thin black line, a white border or none.

To adjust a photo, drag it with the Move tool. Photos aren't cropped, so any part that is covered or hangs off the canvas is still there. Shuffling again moves it, unless you keep it in place, and Edit > Undo brings it back.

Text, logos and other layers you add yourself are never moved or resized, and they stay on top. To have a photo shuffled, add it with **Add Photos**.

### Keep Photos

This window lists every photo with what a shuffle does to it:

- **Shuffle:** moves it. This is the normal setting.
- **Keep in place:** it stays exactly where it is, at the same size, and the others are shuffled around it.
- **Start photo:** it always opens the carousel. A landscape fills the first two slides. A portrait fills only the first, because two would crop more than half of it. Only one photo can be the start.
- **Leave out (hidden):** turns the layer's eye off. Hidden photos aren't shuffled or exported.

To keep two photos side by side, find the left one in the list and pick the other under **Photo to its right**. Shuffles then move them together, as two big photos or as two small ones on top. If one of them is the start photo or a big photo kept in place, the other goes right beside it. If there isn't room, the plug-in says so and shuffles them separately.

If an earlier version of this plug-in left some of your photos hidden, set them back to **Shuffle** here.

### Editing photos

You can paint on a photo, change its colours or add a mask, and shuffling keeps that. Photos you haven't edited are reloaded from their original files at each new size, so they stay sharp. Leave those files where they were. An edited photo is resized from the canvas instead, so it is softer if it was small and gets bigger. Edit it while it is big, or keep it in place.

Any part of a slide that isn't covered by a photo shows the background, which is white. Unlock the `Carousel background` layer to paint it another colour.

| Shape | One slide | 20 slides |
| --- | --- | --- |
| 4:5 | 1080 x 1350 | 21600 x 1350 |
| 3:4 | 1080 x 1440 | 21600 x 1440 |

*Double size* makes everything twice as large, for more editing in Lightroom before the final 1080px export.

## Lightroom settings

**1. From Lightroom to GIMP.** Edit your photos in HDR, then export them with custom settings:

| Setting | Choose |
| --- | --- |
| Image type | TIFF |
| HDR Output | On |
| Colour space | HDR Rec. 2020 |
| Save Transparency | Off. Photos have no see-through parts, so it only adds an extra channel |

GIMP shows anything brighter than white as plain white, but the detail is still there and is kept in the export. If you don't edit in HDR, ordinary photos work too.

**2. From GIMP to Lightroom.** Use **Carousel > Export for Lightroom**, not GIMP's own File > Export As. It saves each slide as one flat TIFF with no layers and no transparency, so there's nothing to merge first. Your GIMP canvas keeps its layers, so save it as an `.xcf` if you want to change the layout later.

**3. From Lightroom to Instagram.** Import the slides and export them again:

| Setting | Choose |
| --- | --- |
| Image type | JPEG |
| HDR Output | On |
| Maximize Compatibility | On, so screens without HDR get a normal version |
| Colour space | HDR sRGB works, but strong colours can shift a little. HDR P3 holds more colour, so try one post with it first |
| Size | Keep the slide size, 1080 px wide |

When you post, pick the original ratio instead of Instagram's default crop.

### Good to know about HDR

Lightroom's Content Credentials are stored as an extra TIFF page with no picture in it. If you open such a photo with File > Open, GIMP may say "Couldn't read page 2 of 2. Image might be corrupt" or "TIFF directory is missing required ImageLength field". The photo is fine. Add Photos and Shuffle Again check that the file is complete and keep those messages off screen; damaged files still show an error.

HDR canvases are 32-bit float in linear Rec. 2020, the format Lightroom uses for HDR TIFFs. Turning HDR off makes a 16-bit Adobe RGB canvas.

## Older version

The original plug-ins, canvas and export preset are in `legacy/`. They cut off HDR highlights, and the bundled Batcher doesn't load in GIMP 3.2.

## License

The plug-in is free to use, change and share under the [MIT License](LICENSE), as long as you keep the copyright notice.

These parts are not covered by it:

- **Photos and screenshots** in `docs/images/`: all rights reserved. Please don't reuse them.
- **Older files** in `legacy/`: kept for reference only. The bundled Batcher is by Kamil Burda, under its own [BSD 3-Clause license](legacy/BATCHER_LICENSE.txt).
