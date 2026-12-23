# Instagram Carousel for GIMP

A GIMP plug-in for laying out seamless Instagram carousels and exporting the slides as TIFFs that keep HDR highlights, wide colour and copyright info. It adds its own **Carousel** tab to GIMP's menu bar.

Tested with GIMP 3.2.8.

## Install

1. Close GIMP.
2. Copy the whole `instagram_carousel` folder into your GIMP plug-ins folder:
   - **Windows:** `%appdata%\GIMP\3.2\plug-ins\`
   - **Mac:** `~/Library/Application Support/GIMP/3.2/plug-ins/`
   - **Linux:** `~/.config/GIMP/3.2/plug-ins/`
3. On Mac and Linux, make the plug-in runnable, or GIMP will ignore it: `chmod +x instagram_carousel/instagram_carousel.py`
4. Open GIMP. **Carousel** appears in the menu bar.

`instagram_carousel.py` must stay inside its `instagram_carousel` folder. If you had the old plug-ins, delete `batcher`, `slice_by_guides`, `Scale_and_Center_Layers` and `instagram_add_19_guides` from the plug-ins folder.

## Use

1. **New Canvas:** pick 4:5 or 3:4 and up to 20 slides. Guides mark where each slide starts.
2. **Add Photos:** pick your photos. They are placed in file-name order, after any already on the canvas.
   - *Side by side, full height:* photos flow across the slides.
   - *One photo per slide, cropped to fill:* the overhang is trimmed off.
   - *One photo per slide, whole photo:* nothing is cropped.
3. **Rearrange Photos** (optional): places every photo again, bottom layer first. Use it after reordering layers. Photos already shrunk or cropped don't regain detail.
4. **Export for Lightroom:** saves one TIFF per slide. Slides with no photo are skipped, and earlier exports are never overwritten.

Any part of a slide that isn't covered by a photo shows the background, which is white. Unlock the `Carousel background` layer to paint it another colour.

| Shape | One slide | 20 slides |
| --- | --- | --- |
| 4:5 | 1080 x 1350 | 21600 x 1350 |
| 3:4 | 1080 x 1440 | 21600 x 1440 |

*Double size* makes everything twice as large, for more editing in Lightroom before the final 1080px export.

## HDR photos from Lightroom

Export from Lightroom as **TIFF** with **HDR Output** on, in **HDR Rec. 2020**. GIMP shows anything brighter than white as plain white, but the detail is still there and is kept in the export.

If GIMP says "Couldn't read page 2 of 2. Image might be corrupt", press OK. The photo is fine: that page holds Lightroom's Content Credentials, not a picture. Turning Content Credentials off when you export from Lightroom should stop the message.

HDR canvases are 32-bit float in linear Rec. 2020, the format Lightroom uses for HDR TIFFs. Turning HDR off makes a 16-bit Adobe RGB canvas.

## Older version

The original plug-ins, canvas and export preset are in `legacy/`. They cut off HDR highlights, and the bundled Batcher doesn't load in GIMP 3.2.
