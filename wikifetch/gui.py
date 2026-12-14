import sys
import threading
import time
from pathlib import Path
from urllib.parse import quote

from PyQt6.QtCore import QSettings, QStandardPaths, Qt, QThread, QUrl, pyqtSignal
from PyQt6.QtGui import QColor, QDesktopServices, QIcon, QPalette
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QSplitter,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from .engine import run
from .model import COMMONS, Options, contact_default, human, read_list, save_contact, source

STYLE = """
QWidget { color:#193637; font-size:14px; }
QWidget#root { background:#f1f5f4; }
QFrame#panel, QTabWidget::pane { background:white; border:1px solid #d6e1df; border-radius:10px; }
QLabel#wordmark { font-size:24px; font-weight:700; }
QLabel#section { font-size:16px; font-weight:600; }
QLabel#muted { color:#52696a; font-size:13px; }
QLabel#number { font-size:21px; font-weight:600; color:#096861; }
QAbstractSpinBox { min-height:33px; }
QPushButton,QLineEdit,QPlainTextEdit { padding:7px; border-radius:6px; border:1px solid #c7d7d5; background:white; }
QPushButton { padding:8px 13px; font-weight:600; color:#12635e; }
QPushButton:hover { background:#e2f4ed; }
QPushButton:pressed { background:#cee7df; }
QPushButton#primary { color:white; background:#096861; border:1px solid #096861; }
QPushButton#primary:hover { background:#085750; }
QPushButton#stop { color:#a23a26; }
QPushButton#stop:disabled { color:#879998; }
QWidget:disabled { color:#879998; }
QPushButton#primary:disabled { background:#98b3ae; border-color:#98b3ae; }
QLineEdit:focus,QPlainTextEdit:focus { border-color:#168778; }
QTabBar::tab { padding:8px 16px; border-bottom:2px solid transparent; color:#57706e; }
QTabBar::tab:selected { border-bottom:2px solid #127c72; color:#096861; font-weight:600; }
QTableWidget { border:0; background:white; alternate-background-color:#f5f9f8; selection-background-color:#c5ebe1; selection-color:#183b39; }
QHeaderView::section { background:#eef4f2; color:#435f5d; border:0; text-align:left; padding:8px; }
QProgressBar { background:#dae6e3; border:none; border-radius:3px; max-height:6px; }
QProgressBar::chunk { background:#168778; border-radius:3px; }
QToolTip { background:white; color:#193637; border:1px solid #c7d7d5; }
"""


def label(text, style=""):
    field = QLabel(text)
    field.setTextFormat(Qt.TextFormat.PlainText)
    field.setObjectName(style)
    return field


def button(text, action, style=""):
    widget = QPushButton(text)
    widget.setObjectName(style)
    widget.clicked.connect(action)
    return widget


def row(*items):
    layout = QHBoxLayout()
    for item in items:
        if item is None:
            layout.addStretch()
        else:
            layout.addWidget(item)
    return layout


def spin(maximum, default=0, minimum=0, zero="Any", suffix=""):
    widget = QSpinBox()
    widget.setRange(minimum, maximum)
    if not minimum:
        widget.setSpecialValueText(zero)
    widget.setSuffix(suffix)
    widget.setValue(default)
    return widget


def url_for(src):
    return "https://" + src.host + "/wiki/" + quote(src.title.replace(" ", "_"), safe=":/,")


class Job(QThread):
    update = pyqtSignal(dict)

    def __init__(self, sources, opt):
        super().__init__()
        self.sources, self.opt = sources, opt
        self.stop = threading.Event()

    def run(self):
        try:
            run(self.sources, self.opt, self.update.emit, self.stop)
        except Exception as exc:
            self.update.emit({"event": "fatal", "detail": str(exc)})


class Window(QWidget):
    def __init__(self, sources=(), out=None, contact=""):
        super().__init__()
        self.settings = QSettings("WikiFetch", "WikiFetch")
        self.contact = contact or contact_default()
        self.job = None
        self.closing = False
        self.setWindowTitle("WikiFetch")
        self.setObjectName("root")
        self.resize(1110, 760)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 14, 20, 18)
        layout.setSpacing(14)
        logo = label("")
        logo.setPixmap(QApplication.windowIcon().pixmap(38, 38))
        self.identity = button("Contact…", self.edit_contact)
        layout.addLayout(
            row(
                logo,
                label("WikiFetch", "wordmark"),
                label("  Wikimedia image downloader", "muted"),
                None,
                self.identity,
            )
        )
        split = QSplitter()
        split.setHandleWidth(14)
        layout.addWidget(split, 1)
        self.panel = QFrame()
        self.panel.setObjectName("panel")
        self.panel.setMinimumWidth(350)
        split.addWidget(self.panel)
        form = QVBoxLayout(self.panel)
        form.setContentsMargins(17, 15, 17, 17)
        form.setSpacing(10)
        form.addLayout(
            row(label("Sources", "section"), None, button("Import list…", self.import_list))
        )
        self.input = QPlainTextEdit()
        self.input.setPlaceholderText(
            "Paste wiki URLs or titles, one per line\nCategory:Birds\nFile:Example.jpg"
        )
        self.input.setMinimumHeight(85)
        self.input.setMaximumHeight(190)
        self.input.setPlainText(
            "\n".join(map(url_for, sources)) or self.settings.value("sources", "")
        )
        form.addWidget(self.input, 1)
        self.domain = QLineEdit(self.settings.value("domain", COMMONS))
        self.domain.setToolTip("Used for titles without a URL. Bare titles are treated as pages.")
        form.addLayout(row(label("Default wiki"), self.domain))
        self.recursive = QCheckBox("Subcategories")
        self.depth = spin(999, 1, zero="All levels", suffix=" deep")
        self.depth.setEnabled(False)
        self.recursive.toggled.connect(self.depth.setEnabled)
        form.addLayout(row(self.recursive, None, label("Depth"), self.depth))
        self.tabs = QTabWidget()
        form.addWidget(self.tabs)
        selection = QWidget()
        opts = QFormLayout(selection)
        opts.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        self.limit = spin(99999999, zero="Unlimited")
        self.ext = QLineEdit()
        self.ext.setPlaceholderText("All images  ·  jpg,png,…")
        self.min_w = spin(999999, suffix=" px")
        self.min_h = spin(999999, suffix=" px")
        self.max_mb = spin(999999, suffix=" MB")
        opts.addRow("Image limit", self.limit)
        opts.addRow("Extensions", self.ext)
        opts.addRow("Min. width", self.min_w)
        opts.addRow("Min. height", self.min_h)
        opts.addRow("Max. file size", self.max_mb)
        self.tabs.addTab(selection, "Selection")
        transfer = QWidget()
        opts = QFormLayout(transfer)
        opts.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        self.jobs = spin(2, 2, 1)
        self.speed = QDoubleSpinBox()
        self.speed.setDecimals(1)
        self.speed.setRange(0.1, 25)
        self.speed.setSuffix(" Mbps")
        self.speed.setValue(24)
        self.retries = spin(50, 4, zero="None")
        self.metadata = QCheckBox("Save credits and license JSON")
        self.overwrite = QCheckBox("Replace differing files after verification")
        opts.addRow("Parallel files", self.jobs)
        opts.addRow("Speed limit", self.speed)
        opts.addRow("Retries", self.retries)
        opts.addRow(self.metadata)
        opts.addRow(self.overwrite)
        self.tabs.addTab(transfer, "Transfer")
        form.addWidget(label("Save to", "section"))
        default = (
            Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DownloadLocation))
            / "Wikimedia"
        )
        self.path = QLineEdit(str(out or self.settings.value("path", str(default))))
        self.path.setCursorPosition(0)
        form.addLayout(row(self.path, button("Browse…", self.browse)))
        self.preview = button("Preview", lambda: self.start(True))
        self.download = button("Download", lambda: self.start(False), "primary")
        form.addLayout(row(self.preview, self.download))
        results = QFrame()
        results.setObjectName("panel")
        split.addWidget(results)
        split.setSizes([375, 685])
        split.setCollapsible(0, False)
        split.setCollapsible(1, False)
        split.setStretchFactor(1, 1)
        right = QVBoxLayout(results)
        right.setContentsMargins(18, 18, 18, 16)
        right.setSpacing(14)
        metrics = QHBoxLayout()
        self.metrics = []
        for title, value in [
            ("Images", "0"),
            ("Total size", "0 B"),
            ("Verified", "0"),
            ("Received", "0 B"),
        ]:
            block = QVBoxLayout()
            metric = label(value, "number")
            block.addWidget(metric)
            block.addWidget(label(title, "muted"))
            self.metrics.append(metric)
            metrics.addLayout(block)
        right.addLayout(metrics)
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setValue(0)
        right.addWidget(self.progress)
        self.errors = QCheckBox("Errors only")
        self.errors.toggled.connect(self.filter_rows)
        right.addLayout(
            row(
                label("Files", "section"),
                None,
                self.errors,
                button("Open folder", self.open_folder),
            )
        )
        self.stack = QStackedWidget()
        empty = QWidget()
        center = QVBoxLayout(empty)
        center.addStretch()
        for text, style in [
            ("No files yet", "section"),
            ("Preview a source to check image sizes before downloading.", "muted"),
        ]:
            msg = label(text, style)
            msg.setWordWrap(True)
            msg.setAlignment(Qt.AlignmentFlag.AlignCenter)
            center.addWidget(msg)
        center.addStretch()
        self.stack.addWidget(empty)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Filename", "Dimensions", "Size", "Status"])
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setAlternatingRowColors(True)
        self.table.setWordWrap(False)
        self.table.setShowGrid(False)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(34)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        for i, width in enumerate([116, 88, 125], 1):
            self.table.setColumnWidth(i, width)
        self.table.cellDoubleClicked.connect(self.inspect_row)
        self.stack.addWidget(self.table)
        right.addWidget(self.stack, 1)
        self.status = label("Ready  ·  Double-click a result for details.", "muted")
        self.status.setWordWrap(True)
        self.status.setMinimumWidth(180)
        self.status.setMaximumHeight(68)
        self.stop = button("Stop", self.cancel, "stop")
        self.stop.setMaximumWidth(100)
        self.stop.setEnabled(False)
        right.addLayout(row(self.status, self.stop))
        self.rows = {}
        self.links = {}
        self.controls = [
            "recursive",
            "depth",
            "limit",
            "ext",
            "min_w",
            "min_h",
            "max_mb",
            "jobs",
            "speed",
            "retries",
            "metadata",
        ]
        for name in self.controls:
            field = getattr(self, name)
            if not self.settings.contains(name):
                continue
            if isinstance(field, QCheckBox):
                field.setChecked(self.settings.value(name, type=bool))
            elif isinstance(field, QLineEdit):
                field.setText(self.settings.value(name))
            else:
                field.setValue(self.settings.value(name, type=type(field.value())))

    def remember(self):
        self.settings.setValue("path", self.path.text())
        self.settings.setValue("domain", self.domain.text())
        self.settings.setValue("sources", self.input.toPlainText())
        for name in self.controls:
            field = getattr(self, name)
            if isinstance(field, QCheckBox):
                value = field.isChecked()
            elif isinstance(field, QLineEdit):
                value = field.text()
            else:
                value = field.value()
            self.settings.setValue(name, value)

    def browse(self):
        folder = QFileDialog.getExistingDirectory(self, "Save images to", self.path.text())
        if folder:
            self.path.setText(folder)

    def open_folder(self):
        path = Path(self.path.text()).expanduser().resolve()
        if not path.is_dir():
            QMessageBox.information(
                self, "Save folder", "This folder will be created when you download."
            )
        else:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    def import_list(self):
        path, _ = QFileDialog.getOpenFileName(self, "Import filenames or URLs")
        if path:
            try:
                self.input.appendPlainText(
                    "\n".join(map(url_for, read_list(path, self.domain.text().strip())))
                )
            except (ValueError, OSError) as exc:
                QMessageBox.warning(self, "Cannot import", str(exc))

    def edit_contact(self):
        value, ok = QInputDialog.getText(
            self,
            "Wikimedia contact",
            "Public profile URL or email address\n\nWikiFetch includes this in requests to Wikimedia and saves\nit locally for the app and CLI. A public wiki user page works.",
            text=self.contact,
        )
        if ok:
            try:
                save_contact(value.strip())
                self.contact = value.strip()
                return True
            except (ValueError, OSError) as exc:
                QMessageBox.warning(self, "Cannot save contact", str(exc))
        return False

    def start(self, preview):
        try:
            sources = [
                source(s, self.domain.text().strip())
                for s in self.input.toPlainText().splitlines()
                if s.strip()
            ]
            if not sources:
                self.input.setFocus()
                self.status.setText("Enter at least one source first.")
                return
            if not self.path.text().strip():
                raise ValueError("Choose a destination folder.")
            if not self.contact and not self.edit_contact():
                return
            opt = Options(
                out=Path(self.path.text().strip()).expanduser(),
                contact=self.contact,
                depth=(self.depth.value() or -1) if self.recursive.isChecked() else 0,
                limit=self.limit.value(),
                extensions=self.ext.text().strip(),
                min_width=self.min_w.value(),
                min_height=self.min_h.value(),
                max_mb=self.max_mb.value(),
                jobs=self.jobs.value(),
                mbps=self.speed.value(),
                retries=self.retries.value(),
                dry_run=preview,
                overwrite=self.overwrite.isChecked(),
                metadata=self.metadata.isChecked(),
            )
            opt.validate()
        except ValueError as exc:
            QMessageBox.warning(self, "Check job settings", str(exc))
            return
        self.remember()
        self.panel.setEnabled(False)
        self.identity.setEnabled(False)
        self.stop.setEnabled(True)
        self.stack.setCurrentIndex(1)
        self.table.setRowCount(0)
        self.errors.setChecked(False)
        self.rows.clear()
        self.links.clear()
        self.total = self.count = self.complete = self.failed = self.received = 0
        self.started = time.monotonic()
        self.progress.setRange(0, 0)
        self.job = Job(sources, opt)
        self.job.update.connect(self.handle)
        self.job.finished.connect(self.finished)
        self.job.start()
        self.refresh()

    def cancel(self):
        self.job.stop.set()
        self.stop.setEnabled(False)
        self.status.setText("Stopping after current network reads…")

    def closeEvent(self, event):
        if self.job and self.job.isRunning():
            self.closing = True
            self.cancel()
            event.ignore()
        else:
            self.remember()
            event.accept()

    def finished(self):
        self.progress.setRange(0, 100)
        self.stop.setEnabled(False)
        self.panel.setEnabled(True)
        self.identity.setEnabled(True)
        if self.closing:
            self.close()

    def refresh(self):
        for field, text in zip(
            self.metrics,
            (str(self.count), human(self.total), str(self.complete), human(self.received)),
        ):
            field.setText(text)
        self.errors.setText(f"Errors only ({self.failed})")

    def filter_rows(self):
        for index in range(self.table.rowCount()):
            self.table.setRowHidden(
                index, self.errors.isChecked() and self.table.item(index, 3).text() != "Failed"
            )

    def inspect_row(self, index, column):
        info = self.table.item(index, 3)
        if info.text() == "Failed":
            QMessageBox.warning(self, "Download error", info.toolTip())
        elif index in self.links:
            url = QUrl(self.links[index])
            if url.scheme() == "https":
                QDesktopServices.openUrl(url)

    def handle(self, e):
        kind = e["event"]
        name = e.get("name", "")
        if kind == "fatal":
            self.status.setText(e["detail"])
            return
        if kind == "summary":
            self.received = e["bytes"]
            self.refresh()
            self.progress.setRange(0, 100)
            self.progress.setValue(0 if e["cancelled"] else 100)
            if e["cancelled"]:
                text = "Stopped. Run again to resume partial downloads."
                for index in self.rows.values():
                    item = self.table.item(index, 3)
                    if item.text() in ("Downloading", "Queued"):
                        item.setText("Stopped")
            elif self.job.opt.dry_run:
                text = f"Preview complete · {e['found']} matching images · {e['failed']} errors"
            else:
                text = f"{e['downloaded']} downloaded · {e['verified']} already verified · {e['failed']} errors · {e['seconds']} s"
            if not e["found"] and not e["failed"] and not e["cancelled"]:
                text = "No matching images. Check the title, filters or subcategory depth."
            self.status.setText(text)
            return
        if kind == "traffic":
            self.received = e["bytes"]
            if not self.job.stop.is_set():
                self.status.setText(
                    f"Downloading  ·  {human(self.received / max(0.1, time.monotonic() - self.started))}/s average"
                )
        elif kind in ("scan", "retry"):
            if not self.job.stop.is_set():
                self.status.setText(
                    "Scanning " + name[:90] if kind == "scan" else e["detail"][:120]
                )
        else:
            if name not in self.rows:
                index = self.table.rowCount()
                self.table.insertRow(index)
                self.rows[name] = index
                self.stack.setCurrentIndex(1)
                values = [name, "", "", ""]
                if kind == "found":
                    self.count += 1
                    self.total += e["size"]
                    self.links[index] = e["page"]
                    values[1] = f"{e['width']} × {e['height']}"
                    values[2] = human(e["size"])
                for col, text in enumerate(values):
                    item = QTableWidgetItem(text)
                    item.setToolTip(text)
                    self.table.setItem(index, col, item)
            index = self.rows[name]
            item = self.table.item(index, 3)
            state = kind.capitalize()
            if kind == "found":
                state = "Matched" if self.job.opt.dry_run else "Queued"
            elif kind in ("downloaded", "verified"):
                item.setForeground(QColor("#087360"))
                self.complete += 1
            elif kind == "failed":
                self.failed += 1
                item.setForeground(QColor("#ad3524"))
                item.setToolTip(name + "\n" + e["detail"])
                self.status.setText(e["detail"])
            item.setText(state)
            self.table.setRowHidden(index, self.errors.isChecked() and kind != "failed")
        self.refresh()


def create_app():
    app = QApplication([sys.argv[0]])
    app.setStyle("Fusion")
    palette = app.style().standardPalette()
    palette.setColor(QPalette.ColorRole.PlaceholderText, QColor("#65817e"))
    app.setPalette(palette)
    app.setStyleSheet(STYLE)
    app.setWindowIcon(QIcon(str(Path(__file__).with_name("icon.svg"))))
    app.setDesktopFileName("wikifetch")
    return app


def launch(sources=(), out=None, contact=""):
    app = create_app()
    window = Window(sources, out, contact)
    window.show()
    return app.exec()
