"""The interactive drawing window. All terrain work runs through Processing."""
from qgis.PyQt.QtCore import QSignalBlocker, Qt
from qgis.PyQt.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDoubleSpinBox, QFormLayout, QGridLayout, QGroupBox,
    QHBoxLayout, QLabel, QProgressBar, QPushButton, QScrollArea, QSizePolicy, QVBoxLayout, QWidget,
)
from qgis.core import (
    QgsApplication, QgsCoordinateTransform, QgsCsException, QgsProcessingAlgRunnerTask,
    QgsProcessingContext, QgsProcessingException, QgsProcessingFeedback, QgsProcessingUtils,
    QgsProject, QgsRasterLayer, QgsReferencedRectangle,
)
from qgis.gui import QgsCollapsibleGroupBox, QgsExtentWidget

from .algorithms import style_layer
from .download import download_grid
from .pen_sample import PenSample
from .plugin import usable


MODELS = ("USGS 3DEP · 10 m", "Copernicus GLO-30 · 30 m", "Copernicus GLO-90 · 90 m")
DRAW = "hachurerelief:draw_hachures"
DOWNLOAD = "hachurerelief:download_dem"


# Each style starts from the registered drawing algorithm's defaults. Distances
# are ground metres. GENTLE and TIP use the percentages shown in the dialog.
PEN_FIELDS = ("WIDTH", "LENGTH", "SPACING", "INTERVAL", "TIP", "GENTLE")
PEN_PRESETS = {
    "Little Caliente": {},
    "Fine engraving": dict(SHAPE=1, WIDTH=1.8, LENGTH=40, SPACING=12, INTERVAL=9, GENTLE=70),
    "Light basemap": dict(SHAPE=1, WIDTH=2.2, LENGTH=42, SPACING=34, INTERVAL=22, GENTLE=35),
    "Bold woodcut": dict(SHAPE=2, WIDTH=6.5, LENGTH=72, SPACING=21, INTERVAL=16, GENTLE=60),
    "Regional atlas": dict(WIDTH=6, LENGTH=125, SPACING=42, INTERVAL=24),
}


class DrawingWindow(QDialog):
    def __init__(self, plugin):
        super().__init__(plugin.iface.mainWindow())
        self.plugin = plugin
        self.iface = plugin.iface
        self.canvas = self.iface.mapCanvas()
        self.project = QgsProject.instance()
        self.registry = QgsApplication.processingRegistry()
        self.task = None
        self.retired = False
        self.discard = False
        self.numbers = {}
        self.setWindowTitle("Hachure Relief")
        self.resize(520, max(452, 27 * self.fontMetrics().height()) + 136 + 4*self.fontMetrics().height())

        outer = QVBoxLayout(self)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        outer.addWidget(scroll, 1)
        self.form = QWidget()
        scroll.setWidget(self.form)
        body = QVBoxLayout(self.form)
        body.setContentsMargins(4, 4, 4, 4)
        body.setSpacing(10)

        terrain = QGroupBox("Elevation")
        terrain_form = QFormLayout(terrain)
        self.source = QComboBox()
        self.source.setMinimumContentsLength(16)
        self.source.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        browse = QPushButton("Open file…")
        browse.setAutoDefault(False)
        browse.clicked.connect(self.browse)
        source_row = QHBoxLayout()
        source_row.addWidget(self.source, 1)
        source_row.addWidget(browse)
        source_label = QLabel("&Source")
        source_label.setBuddy(self.source)
        terrain_form.addRow(source_label, source_row)
        self.area = QComboBox()
        self.area.addItem("Current map view", "view")
        self.area.addItem("Choose an area…", "custom")
        self.area_label = QLabel()
        self.area_label.setBuddy(self.area)
        terrain_form.addRow(self.area_label, self.area)
        self.custom = QgsExtentWidget(self, QgsExtentWidget.WidgetStyle.CondensedStyle)
        self.custom.setMapCanvas(self.canvas, True)
        self.custom.setOutputCrs(self.canvas.mapSettings().destinationCrs())
        self.custom.toggleDialogVisibility.connect(self.setVisible)
        terrain_form.addRow(self.custom)
        body.addWidget(terrain)

        pen = QGroupBox("Pen")
        pen_layout = QVBoxLayout(pen)
        preset_row = QFormLayout()
        self.preset = QComboBox()
        self.preset.addItems(list(PEN_PRESETS))
        self.preset.addItem("Custom")
        self.preset.model().item(self.preset.count()-1).setEnabled(False)
        self.preset.setToolTip("Choose a pen style, then fine-tune its settings below.")
        preset_row.addRow("&Preset", self.preset)
        pen_layout.addLayout(preset_row)
        self.sample = PenSample(pen)
        pen_layout.addWidget(self.sample)
        self.hillshade = QCheckBox("Show hillshade in preview")
        self.hillshade.setChecked(self.sample.show_hillshade)
        self.hillshade.toggled.connect(self.sample.set_hillshade)
        self.shuffle = QPushButton("Another location")
        self.shuffle.setAutoDefault(False)
        self.shuffle.setToolTip("Preview these pen settings on a different landscape.")
        self.shuffle.clicked.connect(self.sample.next_location)
        preview_row = QHBoxLayout()
        preview_row.addWidget(self.hillshade)
        preview_row.addStretch()
        preview_row.addWidget(self.shuffle)
        pen_layout.addLayout(preview_row)
        shape_row = QFormLayout()
        self.shape = QComboBox()
        self.shape.addItems(self.registry.algorithmById(DRAW).parameterDefinition("SHAPE").options())
        shape_row.addRow("S&hape", self.shape)
        pen_layout.addLayout(shape_row)
        dimensions = QGridLayout()
        for col, (key, name) in enumerate((("WIDTH","Thickness"),("LENGTH","Length"),("SPACING","Spacing"))):
            control = self.number(key, " m")
            label = QLabel(name)
            label.setBuddy(control)
            dimensions.setColumnStretch(col, 1)
            dimensions.addWidget(label, 0, col)
            dimensions.addWidget(control, 1, col)
        self.numbers["WIDTH"].setToolTip("Head width in ground metres. Slope and light affect the final width.")
        self.numbers["LENGTH"].setToolTip("Base length in ground metres. A bank, flat or bend can shorten a stroke.")
        self.numbers["SPACING"].setToolTip("Distance between strokes on shaded slopes. Use a smaller value for denser ink.")
        pen_layout.addLayout(dimensions)
        body.addWidget(pen)

        self.more = QgsCollapsibleGroupBox("More settings")
        self.more.setSaveCollapsedState(False)
        advanced = QFormLayout(self.more)
        for key, label, suffix in (
            ("TIP","Tip width (% of head)","%"), ("GENTLE","Extra length on gentle slopes","%"),
            ("INTERVAL","Vertical interval between rows"," m"), ("BANK","Valley clearance"," m"),
            ("LIGHT","Light direction","°"), ("SLOPE","Minimum slope","°"),
            ("AREA","Minimum contributing area"," ha"), ("Z_FACTOR","Elevation units to metres",""),
        ):
            advanced.addRow(label, self.number(key, suffix))
        self.numbers["Z_FACTOR"].setToolTip("Use 1 for metres or 0.3048 for international feet.")
        defaults = self.pen_values()
        self.presets = {name: dict(defaults, **changes) for name, changes in PEN_PRESETS.items()}
        self.preset.currentTextChanged.connect(self.apply_preset)
        for key in self.sample.controls:
            self.numbers[key].valueChanged.connect(self.update_sample)
        body.addWidget(self.more)
        self.more.setCollapsed(True)
        body.addStretch()

        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        outer.addWidget(self.status)
        self.progress = QProgressBar()
        self.progress.hide()
        outer.addWidget(self.progress)
        footer = QHBoxLayout()
        self.stop = QPushButton("Cancel run")
        self.stop.clicked.connect(self.cancel)
        self.stop.hide()
        footer.addWidget(self.stop)
        footer.addStretch()
        self.draw = QPushButton("Draw hachures")
        self.draw.setDefault(True)
        self.draw.clicked.connect(self.start)
        footer.addWidget(self.draw)
        outer.addLayout(footer)

        self.source.currentIndexChanged.connect(self.refresh)
        self.area.currentIndexChanged.connect(self.refresh)
        self.custom.extentChanged.connect(self.refresh)
        self.canvas.extentsChanged.connect(self.refresh)
        self.shape.currentIndexChanged.connect(self.update_sample)
        self.project.layersAdded.connect(self.refresh_sources)
        self.project.layersRemoved.connect(self.refresh_sources)
        self.project.cleared.connect(self.project_cleared)
        self.refresh_sources()
        self.update_sample()

    def number(self, key, suffix):
        param = self.registry.algorithmById(DRAW).parameterDefinition(key)
        factor = 100 if suffix == "%" else 1
        field = QDoubleSpinBox()
        field.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        field.setMinimumWidth(76)
        decimals = {"Z_FACTOR": 6, "AREA": 3}.get(key, 2)
        field.setDecimals(0 if suffix == "%" else decimals)
        maximum = min(param.maximum(), 1e12)
        field.setRange(param.minimum()*factor, maximum*factor)
        field.setSingleStep(.1 if key in ("WIDTH","AREA","Z_FACTOR") else 1)
        field.setValue(float(param.defaultValue())*factor)
        field.setSuffix(suffix)
        self.numbers[key] = field
        return field

    def pen_values(self):
        return dict(SHAPE=self.shape.currentIndex(), **{key: self.numbers[key].value() for key in PEN_FIELDS})

    def apply_preset(self, name):
        values = self.presets.get(name)
        if values is None:
            return
        with QSignalBlocker(self.shape):
            self.shape.setCurrentIndex(values["SHAPE"])
        for key in PEN_FIELDS:
            field = self.numbers[key]
            with QSignalBlocker(field):
                field.setValue(values[key])
        self.update_sample()

    def update_sample(self, *_):
        pen = self.pen_values()
        name = next((name for name, values in self.presets.items() if pen == values), "Custom")
        with QSignalBlocker(self.preset):
            self.preset.setCurrentText(name)
        self.numbers["TIP"].setEnabled(self.shape.currentIndex() != 2)
        settings = {key: self.numbers[key].value() for key in self.sample.controls}
        settings["TIP"] /= 100
        settings["GENTLE"] /= 100
        settings["SHAPE"] = self.shape.currentIndex()
        self.sample.set_settings(settings)

    def refresh_sources(self, *_):
        if self.retired:
            return
        selected = self.source.currentData()
        layers = [layer for layer in self.project.mapLayers().values() if usable(layer)]
        self.source.blockSignals(True)
        self.source.clear()
        for layer in sorted(layers, key=lambda item: item.name().casefold()):
            self.source.addItem(layer.name(), layer.id())
        if layers:
            self.source.insertSeparator(self.source.count())
        for model, name in enumerate(MODELS):
            self.source.addItem("Download " + name, model)
        active = self.iface.activeLayer()
        if selected is None and usable(active):
            selected = active.id()
        index = self.source.findData(selected) if selected is not None else -1
        self.source.setCurrentIndex(max(index, 0))
        self.source.blockSignals(False)
        self.refresh()

    def browse(self):
        had_map_view = bool(self.canvas.layers()) and not self.canvas.extent().isEmpty()
        opened = self.plugin.open_local(zoom=False)
        if not opened:
            return
        layer = opened[-1]
        self.source.setCurrentIndex(self.source.findData(layer.id()))
        if self.area.currentData() == "custom":
            return
        if had_map_view:
            try:
                if self.layer_view_intersects(layer):
                    self.area.setCurrentIndex(0)
                    return
            except QgsCsException:
                pass
        self.iface.zoomToActiveLayer()
        self.area.setCurrentIndex(self.area.findData("layer"))

    def layer_view_intersects(self, layer, extent=None):
        if extent is None:
            extent = QgsReferencedRectangle(self.canvas.extent(), self.canvas.mapSettings().destinationCrs())
        transform = QgsCoordinateTransform(extent.crs(), layer.crs(), self.project.transformContext())
        return transform.transformBoundingBox(extent).intersects(layer.extent())

    def extent(self):
        mode = self.area.currentData()
        if mode == "layer":
            return None
        if mode == "custom":
            if not self.custom.isValid():
                raise ValueError("Choose an area using the extent picker.")
            return QgsReferencedRectangle(self.custom.outputExtent(), self.custom.outputCrs())
        if self.canvas.extent().isEmpty() or not self.canvas.layers():
            raise ValueError("Open an elevation file or select “Choose an area…” to set the map bounds.")
        return QgsReferencedRectangle(self.canvas.extent(), self.canvas.mapSettings().destinationCrs())

    def refresh(self, *_):
        if self.task is not None or self.retired:
            return
        source = self.source.currentData()
        online = isinstance(source, int)
        self.area_label.setText("&Download area" if online else "&Draw area")
        entire = self.area.findData("layer")
        with QSignalBlocker(self.area):
            if online and entire >= 0:
                if self.area.currentData() == "layer":
                    self.area.setCurrentIndex(self.area.findData("view"))
                self.area.removeItem(entire)
            elif not online and entire < 0:
                self.area.insertItem(1, "Entire loaded DEM", "layer")
        self.custom.setVisible(self.area.currentData() == "custom")
        self.draw.setText("Download and draw" if online else "Draw hachures")
        try:
            extent = self.extent()
            if online:
                ctx = QgsProcessingContext()
                ctx.setProject(self.project)
                _, _, _, cols, rows = download_grid(source, extent, extent.crs(), ctx)
                hint = "Download a {:,} × {:,} cell DEM and draw this area.".format(cols, rows)
            else:
                layer = self.project.mapLayer(source)
                if not usable(layer):
                    raise ValueError("Choose an elevation layer or an online model.")
                if extent is not None and not self.layer_view_intersects(layer, extent):
                    raise ValueError("This area misses the DEM. Zoom to the layer or choose Entire loaded DEM.")
                hint = ""
                if extent is None:
                    hint = "Use the full extent of {} ({:,} × {:,} source cells).".format(
                        layer.name(), layer.width(), layer.height())
            self.draw.setEnabled(True)
            self.status.setText(hint)
        except (ValueError, QgsCsException, QgsProcessingException, ImportError) as exc:
            self.draw.setEnabled(False)
            self.status.setText(str(exc))

    def start(self):
        if self.task is not None or not self.draw.isEnabled():
            return
        self.refresh()
        if not self.draw.isEnabled():
            return
        self.params = {key:field.value() for key, field in self.numbers.items()}
        for key in ("TIP","GENTLE"):
            self.params[key] /= 100
        self.params.update(SHAPE=self.shape.currentIndex(), HACHURES="memory:")
        region = self.extent()
        if region is not None:
            self.params["EXTENT"] = region
        source = self.source.currentData()
        self.discard = False
        self.form.setEnabled(False)
        self.draw.setEnabled(False)
        self.stop.setEnabled(True)
        self.stop.show()
        self.progress.show()
        if isinstance(source, int):
            self.dem_name = MODELS[source]
            path = QgsProcessingUtils.generateTempFilename("elevation.tif")
            self.launch(DOWNLOAD, {"SOURCE":source, "EXTENT":region, "OUTPUT":path})
        else:
            layer = self.project.mapLayer(source)
            self.dem_name = layer.name()
            self.params["DEM"] = source
            self.launch(DRAW, self.params, layer)

    def launch(self, algorithm, params, dependency=None):
        self.draw.setEnabled(False)
        self.stage = algorithm
        self.context = QgsProcessingContext()
        self.context.setProject(self.project)
        self.feedback = QgsProcessingFeedback()
        self.progress.setValue(0)
        self.status.setText("Downloading elevation…" if algorithm == DOWNLOAD else "Drawing hachures…")
        task = QgsProcessingAlgRunnerTask(self.registry.algorithmById(algorithm), params, self.context, self.feedback)
        if dependency is not None:
            task.setDependentLayers([dependency])
        self.task = task
        task.progressChanged.connect(self.show_progress)
        task.executed.connect(self.completed)
        QgsApplication.taskManager().addTask(task)

    def show_progress(self, pct):
        self.progress.setValue(round(pct))

    def completed(self, success, results):
        # Keep the context and feedback alive through task completion, including
        # hidden windows and canceled jobs. Only the UI thread edits the project.
        task, context, feedback = self.task, self.context, self.feedback
        self.task = None
        if self.retired:
            self.deleteLater()
            return
        if self.discard or feedback.isCanceled():
            message = "Run canceled."
        elif not success:
            lines = feedback.textLog().strip().splitlines()
            message = lines[-1] if lines else "Processing failed. See the QGIS Processing log."
        elif self.stage == DOWNLOAD:
            dem = QgsRasterLayer(results["OUTPUT"], self.dem_name, "gdal")
            if usable(dem):
                self.project.addMapLayer(dem)
                self.source.setCurrentIndex(self.source.findData(dem.id()))
                self.params["DEM"] = dem.id()
                self.params.pop("EXTENT", None)
                self.launch(DRAW, self.params, dem)
                return
            message = "QGIS could not open the downloaded elevation file."
        else:
            layer = context.takeResultLayer(results["HACHURES"])
            if layer is None:
                message = "QGIS could not load the drawing."
            else:
                count = layer.featureCount()
                if count:
                    layer.setName("Hachures · " + self.dem_name)
                    style_layer("HACHURES", layer)
                    self.project.addMapLayer(layer)
                    message = "Added {:,} hachures as a temporary map layer.".format(count)
                else:
                    message = "No hachures in this area. Try a lower minimum slope or a smaller row interval."
        self.form.setEnabled(True)
        self.stop.hide()
        self.progress.hide()
        self.context = self.feedback = None
        self.refresh()
        self.status.setText(message)

    def cancel(self):
        if self.task is not None:
            self.discard = True
            self.stop.setEnabled(False)
            self.task.cancel()
            self.status.setText("Canceling…")

    def project_cleared(self):
        self.cancel()
        self.custom.clear()
        self.refresh_sources()

    def retire(self):
        self.sample.stop()
        self.retired = True
        self.hide()
        if self.task is None:
            self.deleteLater()
        else:
            self.cancel()
