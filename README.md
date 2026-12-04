# Hachure Relief for QGIS

Draw engraved hachures and extract ridge and valley lines from a digital elevation model. Open an elevation file or download a model for the part of the map you want to draw.

Adam Old developed the plugin’s drawing method for a western springs atlas. His illustrated account follows the experiments that shaped the pen, from placing rows along contours to keeping small tributaries open and choosing stroke lengths for different map scales. [Shadow Hachures for a Western Springs Atlas](https://adamold.net/shadow-hachures-for-a-western-springs-atlas/).

## Install and draw

1. For version 0.5.4, [build the installer](#build-the-installer). A [prebuilt 0.5.3 installer](dist/hachure_relief-0.5.3.zip?raw=1) is also available. In QGIS, go to **Plugins → Manage and Install Plugins → Install from ZIP** and select the plugin ZIP. Use the same steps to upgrade.
2. Click the hachure button on the Plugins toolbar, or choose **Plugins → Hachure Relief → Draw hachures…**.
3. Pick a project elevation layer, **Open file…**, or a downloadable model. **Download area** uses your current map view or a rectangle you choose. For a loaded DEM, **Draw area** also offers **Entire loaded DEM**.
4. Choose a **Preset** and watch it redraw the preview terrain. Adjust **Shape**, **Thickness**, **Length** or **Spacing** to fine-tune the pen. Click **Draw hachures**, or **Download and draw** for an online model. The window can stay open while you pan the map or compare settings.

![Drawing window with an elevation source, an area selector, a north-up terrain preview and the four main pen controls.](docs/drawing-window.png)

The drawing appears as a temporary polygon layer. To keep it, right-click the layer and choose **Make Permanent…**. A downloaded DEM is added to the project and selected for the next drawing. To keep the elevation too, export it as a GeoTIFF, or use the separate **Download DEM for an area…** command and choose a filename before downloading.

To draw guides, select a DEM in the Layers panel and choose **Plugins → Hachure Relief → Extract ridgelines and valleys**. This adds separate red ridge and blue valley lines. You can draw hachures directly from the DEM without running this step.

## Elevation sources

| Online model | Coverage and use | Output cell size |
| --- | --- | --- |
| USGS 3DEP | Bare-earth elevations where the U.S. service has coverage. Native resolution varies by location. [USGS service](https://elevation.nationalmap.gov/arcgis/rest/services/3DEPElevation/ImageServer) | 10 m |
| Copernicus GLO-30 | Land in North America and other released areas. Includes vegetation and buildings. [Dataset](https://registry.opendata.aws/copernicus-dem/) | 30 m |
| Copernicus GLO-90 | Global land coverage. A coarser surface model for a larger map extent. [Dataset](https://registry.opendata.aws/copernicus-dem/) | 90 m |

The downloader uses public data without an API key. It requests a USGS cutout or downloads the intersecting one-degree Copernicus tiles, clips them to the selected area and writes a standalone, metre-based GeoTIFF. Missing coverage remains NoData. Output metadata records the dataset and attribution. Reopen that file later to work offline.

All three algorithms are also available in **Processing Toolbox → Hachure Relief**. The QGIS Python environment needs GDAL, NumPy and SciPy.

## Pen presets

| Preset | Appearance | Thickness | Base length | Spacing | Row interval |
| --- | --- | ---: | ---: | ---: | ---: |
| Little Caliente | The Springs Map engraved pen, with long strokes on gentle ground | 3 m | 65 m | 19.2 m | 14 m |
| Fine engraving | Closely spaced rows of fine, pointed strokes for detailed terrain | 1.8 m | 40 m | 12 m | 9 m |
| Light basemap | Short, widely spaced tapers leave room for springs, roads and names | 2.2 m | 42 m | 34 m | 22 m |
| Bold woodcut | Thick, blunt-ended strokes with a uniform nib | 6.5 m | 72 m | 21 m | 16 m |
| Regional atlas | Larger engraved marks and broader spacing for a zoomed-out map | 6 m | 125 m | 42 m | 24 m |

The preset also sets the tip width and gentle-slope extension. Your DEM, map extent, elevation units, illumination and terrain thresholds carry across styles. Editing a pen value shows **Custom**. Select a named preset to restore its values. Click **Draw hachures** to apply the current settings to your DEM.

![Five pen presets compared on the same terrain at Panum Crater.](docs/pen-presets.png)

## Adjust the drawing

Open **More settings** for tip width, illumination and terrain rules. Width, length and spacing are measured in ground metres. Each time you open the drawing window it chooses a random landscape. The location stays fixed while you compare presets or change the pen. **Another location** selects a different landscape with the same settings. The north-up preview fills the frame, with the place name and a ground-distance scale over the map. Clear **Show hillshade in preview** to see just the ink.

The preview uses small, offline elevation grids. The preview uses the map’s stroke tracer, with a minimum 4 m row interval and 10 m spacing to keep closely spaced strokes legible. [Preview elevation sources](hachure_relief/preview_dems/SOURCES.txt).

| Control | What changes |
| --- | --- |
| Reference stroke thickness | Head width in ground metres. Slope and exposure modulate the width of individual marks. |
| Maximum base length | Ground distance along each curved stroke before any gentle-slope extension. A bank, flat, sharp turn or the next elevation band can shorten it. |
| Pen shape and tip width | Choose the rounded engraved shoulder, a linear taper or a uniform nib. For the first two shapes, a tip width of 0% gives a point and 50% gives half the head width. |
| Spacing along contours | Decrease to place more strokes side by side. The illuminated side receives wider spacing. |
| Vertical interval | Decrease to place contour rows closer together vertically. At 14 m, a base stroke can descend up to 11.2 m before the next row. |
| Extra length on gentle slopes | The default extends the foot below 22° of slope. Zero turns the extension off. |
| Open-bank clearance | Ground metres of clearance around the extracted valley axes, measured to the stroke centerline on the raster grid. Local hollows also clip strokes in small tributaries. Zero turns both checks off. |
| Light direction and minimum slope | Rotate the illumination clockwise from grid north. Raise the minimum slope to leave gentler terrain blank. |
| Minimum contributing area | Controls the density of headwaters and spur starts. The default is 1.1 hectares. A lower value picks up smaller terrain features. |

The default 14 m contour interval and approximately 19 m shaded-side spacing are adapted from the Springs Map 1:25,000 web design. The output has real ground dimensions. For a different map scale, generate a layer with its own spacing, width and length, then set scale visibility in QGIS. The polygon attributes record centerline length, pen width, starting contour elevation, slope and exposure. Built-in QGIS layer opacity controls the strength of the ink over other map layers.

## Choosing an area

For **Download USGS 3DEP**, zoom to your site and select **Current map view**, or use **Choose an area…** to draw a rectangle. The plugin downloads a 10 m GeoTIFF covering that area. The next time you use that raster, **Entire loaded DEM** covers the footprint of that GeoTIFF, even if you have zoomed in. **Current map view** draws only the part of the raster visible on the map.

The analysis uses the underlying elevation band, including when the DEM is styled as hillshade. A rendered hillshade stores brightness. When opening a local raster, check its elevation units and set the tools’ elevation conversion to 0.3048 for international feet.

Allow a margin around the final map frame because drainage accumulation depends on surrounding terrain. The tools process up to four million cells per area. A square at that limit spans 20 km with a 10 m grid, 60 km with a 30 m grid or 180 km with a 90 m grid. The downloader selects a local metric projection for the area.

## How it draws

The ridge tool builds uphill catchments, joins summits at supported high passes and tests for relief on both flanks of a spur. The valley tool fills depressions on a routing copy, follows the steepest of eight neighboring cells and continues qualifying headwaters through confluences. Both tools work from a smoothed elevation surface. The 85 m cross-profile, 5 m flank relief and 90 m pruning distance were calibrated around Little Caliente. These are cartographic guides. A valley reach can mark a dry drainage.

The drawing tool spaces starts along elevation contours and follows the downhill gradient, testing for open banks, shallow toes and sharp turns. It uses the valley network and local cross-valley curvature. The exported ridge lines serve as a visual check. The engraved pen has a rounded head and a shoulder 43% of the way down. A polygon stores each finished pen stroke, so the taper survives export.

The ridge method builds on Finn Krogstad’s 1998 paper on uphill routing and saddle connections. [COFE proceedings, pp. 58–60](https://cofe.org/wp-content/uploads/2013/08/COFE_1998.pdf#page=60).

Valley extraction uses the eight-neighbor drainage method described by J. F. O’Callaghan and D. M. Mark in 1984. [The extraction of drainage networks from digital elevation data](https://doi.org/10.1016/S0734-189X(84)80011-0).

## License

Copyright © 2026 Adam Old. You may use, modify and redistribute the Hachure Relief code under the GNU General Public License, version 3 or any later version (`GPL-3.0-or-later`). [Full license text](LICENSE).

You may publish and sell maps you draw with Hachure Relief. The elevation data and other material you use in a map remain subject to their own terms. [USGS and Copernicus preview data notices](hachure_relief/preview_dems/SOURCES.txt).

## Build the installer

Run `python3 package.py` from this folder. The installer appears in `dist/`. QGIS Processing algorithm IDs are `hachurerelief:download_dem`, `hachurerelief:terrain_guides` and `hachurerelief:draw_hachures`.
