# Hachure Relief for QGIS

Draw editable, engraved hachures from a digital elevation model (DEM). Two tools turn the Springs Map experiments around Little Caliente, California into a repeatable QGIS workflow. The sample below is a QGIS render of the bundled terrain.

![Engraved strokes tracing the slopes and leaving open banks around Little Caliente Spring, California](docs/little-caliente.png)

## Try it in QGIS

Download the [QGIS installer ZIP](dist/hachure_relief-0.1.0.zip?raw=1). Leave it zipped.

1. Open **Plugins → Manage and Install Plugins → Install from ZIP** and select `hachure_relief-0.1.0.zip`.
2. Choose **Plugins → Hachure Relief → Load Little Caliente example**. QGIS adds a small USGS elevation raster displayed as hillshade.
3. Choose **Plugins → Hachure Relief → Draw engraved hachures**, select **Little Caliente · USGS elevation** and click **Run**. Turn off the sample hillshade to see the strokes alone. Use the output selector to save the polygons to a GeoPackage.
4. Choose **Extract ridgelines and valleys** to inspect the red crests and blue drainage axes. Run it with the same DEM, extent and contributing area to reproduce the valley guides used by the drawing tool. Each tool can run independently.

Both tools also appear under **Processing Toolbox → Hachure Relief → Terrain engraving**. The ZIP includes the sample. The Python environment that runs QGIS needs GDAL, NumPy and SciPy.

## Adjust the drawing

| Control | What changes |
| --- | --- |
| Reference stroke thickness | Head width in ground metres. Slope and exposure modulate the width of individual marks. |
| Maximum base length | Ground distance along each curved stroke before any gentle-slope extension. A bank, flat, sharp turn or the next elevation band can shorten it. |
| Pen shape and tip width | Choose the rounded engraved shoulder, a linear taper or a uniform nib. For the first two shapes, a tip fraction of 0 gives a point and 0.5 gives half the head width. |
| Spacing along contours | Decrease to place more strokes side by side. The illuminated side receives wider spacing. |
| Vertical interval | Decrease to place contour rows closer together vertically. At 14 m, a base stroke can descend up to 11.2 m before the next row. |
| Extra length on gentle slopes | The default extends the foot below 22° of slope. Zero turns the extension off. |
| Open-bank clearance | Ground metres of clearance around the extracted valley axes, measured to the stroke centerline on the raster grid. Local hollows also clip strokes in small tributaries. Zero turns both checks off. |
| Light direction and minimum slope | Rotate the illumination clockwise from grid north. Raise the minimum slope to leave gentler terrain blank. |
| Minimum contributing area | Controls the density of headwaters and spur starts. The Caliente setting is 1.1 hectares. A lower value picks up smaller terrain features. |

The default 14 m contour interval and approximately 19 m shaded-side spacing are adapted from the Springs Map 1:25,000 web design. The output has real ground dimensions. For a different map scale, generate a layer with its own spacing, width and length, then set scale visibility in QGIS. The polygon attributes record centerline length, pen width, starting contour elevation, slope and exposure. Built-in QGIS layer opacity controls the strength of the ink over other map layers.

## Bring your own North American terrain

Choose a single-band elevation GeoTIFF or a GDAL-readable elevation mosaic. The underlying band of a DEM styled as hillshade still contains heights. A saved hillshade or a shaded-relief tile service contains brightness, which cannot recover a unique terrain surface. A single-band grey image can resemble a DEM, so check the dataset description.

For a U.S. location, download a 3DEP DEM through [The National Map Downloader](https://apps.nationalmap.gov/downloader/). A cross-border starting point is the [Copernicus DEM data catalogue](https://registry.opendata.aws/copernicus-dem/). Copernicus measures the surface, including trees and buildings. Pick the dataset and resolution appropriate to your map.

Choose **Processing extent → Draw on map canvas** for a regional DEM. Allow a buffer outside the final map frame because drainage accumulation depends on surrounding terrain. The plugin retains metre-based projected coordinates, or selects a local UTM or polar projection for other inputs. Set the elevation unit conversion to 0.3048 if heights are in international feet. The default assumes metres.

Version 0.1 processes one area of up to four million analysis cells per run. The limit bounds memory during drainage and summit routing. At the 19.3 m sample resolution, a square of 2,000 cells on each side spans about 39 km. There is no automatic DEM download, continent-wide tiling or zoom-dependent rendering in this version.

## How it draws

The ridge tool builds uphill catchments, joins summits at supported high passes and tests for relief on both flanks of a spur. The valley tool fills depressions on a routing copy, follows the steepest of eight neighboring cells and continues qualifying headwaters through confluences. Both tools use the original Caliente extraction routines with a smoothed elevation surface. The 85 m cross-profile, 5 m flank relief and 90 m pruning distance were calibrated around Little Caliente. These are cartographic guides. A valley reach can mark a dry drainage.

The drawing tool spaces starts along elevation contours and follows the downhill gradient, testing for open banks, shallow toes and sharp turns. It uses the valley network and local cross-valley curvature. The exported ridge lines serve as a visual check. The engraved pen has a rounded head and a shoulder 43% of the way down. A polygon stores each finished pen stroke, so the taper survives export.

The ridge method builds on Finn Krogstad’s 1998 paper on uphill routing and saddle connections. [COFE proceedings, pp. 58–60](https://cofe.org/wp-content/uploads/2013/08/COFE_1998.pdf#page=60). The [example source note](hachure_relief/example/SOURCE.md) identifies the bundled USGS elevation grid.

## Build the installer

Run `python3 package.py` from this folder. The installer appears in `dist/`. QGIS Processing algorithm IDs are `hachurerelief:terrain_guides` and `hachurerelief:draw_hachures`.
