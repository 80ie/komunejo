import sys
import threading
import time
from pathlib import Path
from urllib.parse import quote

from PyQt6.QtCore import QSettings, QStandardPaths, Qt, QThread, QUrl, pyqtSignal
from PyQt6.QtGui import QDesktopServices, QIcon, QPalette
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QDoubleSpinBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QWidget,
)

from .engine import run
from .model import COMMONS, Options, contact_default, human, read_list, save_contact, source
from .panes import button, column, divider, fields, row, section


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
        self.resize(982, 604)
        layout = column(self)
        self.split = QSplitter()
        self.split.setChildrenCollapsible(False)
        self.split.setHandleWidth(2)
        layout.addWidget(self.split, 1)
        self.panel = QWidget()
        self.split.addWidget(self.panel)
        self.build_options(sources)
        self.build_files(out)
        separator = QFrame()
        separator.setFrameShape(QFrame.Shape.VLine)
        separator.setFrameShadow(QFrame.Shadow.Sunken)
        column(self.split.handle(1)).addWidget(separator)
        self.split.setSizes([320, 660])
        self.split.setStretchFactor(1, 1)
        self.build_footer(layout)
        if self.settings.contains("geometry"):
            self.restoreGeometry(self.settings.value("geometry"))
            self.split.restoreState(self.settings.value("split"))
        self.rows = {}
        self.links = {}
        self.load_options()

    def build_options(self, sources):
        left = column(self.panel)
        src = section(left, "Sources", 1)
        self.input = QPlainTextEdit()
        self.input.setToolTip("One wiki URL, page, Category: or File: title per line")
        self.input.setMinimumHeight(self.fontMetrics().height() * 3 + 12)
        self.input.setPlainText(
            "\n".join(map(url_for, sources)) or self.settings.value("sources", "")
        )
        src.addWidget(self.input, 1)
        self.domain = QLineEdit(self.settings.value("domain", COMMONS))
        self.domain.setCursorPosition(0)
        self.domain.setMinimumWidth(self.domain.fontMetrics().horizontalAdvance(COMMONS) + 12)
        self.domain.setToolTip("Default wiki for bare titles")
        src.addLayout(row(QLabel("Wiki"), self.domain, button("Import…", self.import_list)))
        self.recursive = QCheckBox("Subcategories")
        self.depth = spin(999, 1, zero="All levels")
        self.depth.setEnabled(False)
        self.recursive.toggled.connect(self.depth.setEnabled)
        src.addLayout(row(self.recursive, None, QLabel("Depth"), self.depth))

        selection = section(left, "Selection")
        opts = fields(selection)
        self.limit = spin(99999999, zero="Unlimited")
        self.ext = QLineEdit()
        self.ext.setToolTip("Comma-separated extensions, e.g. jpg,png")
        self.min_w = spin(999999, suffix=" px")
        self.min_h = spin(999999, suffix=" px")
        self.max_mb = spin(999999, suffix=" MB")
        opts.addRow("Image limit", self.limit)
        opts.addRow("Extensions", self.ext)
        opts.addRow("Min. width", self.min_w)
        opts.addRow("Min. height", self.min_h)
        opts.addRow("Max. size", self.max_mb)

        transfer = section(left, "Transfer")
        opts = fields(transfer)
        self.jobs = spin(2, 2, 1)
        self.speed = QDoubleSpinBox()
        self.speed.setDecimals(1)
        self.speed.setRange(0.1, 25)
        self.speed.setSuffix(" Mbps")
        self.speed.setValue(24)
        self.retries = spin(50, 4, zero="None")
        opts.addRow("Parallel files", self.jobs)
        opts.addRow("Speed limit", self.speed)
        opts.addRow("Retries", self.retries)
        self.metadata = QCheckBox("Save credits")
        self.metadata.setToolTip("Write credits and license data as JSON")
        self.overwrite = QCheckBox("Replace differing files")
        self.overwrite.setToolTip("Replace only after checksum verification")
        transfer.addWidget(self.metadata)
        transfer.addWidget(self.overwrite)

    def build_files(self, out):
        pane = QWidget()
        self.split.addWidget(pane)
        right = column(pane)
        files = section(right, "Files", 1, 7)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Filename", "Dimensions", "Size", "Status"])
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.setWordWrap(False)
        self.table.setToolTip("Double-click for the file page or error details")
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(max(21, self.fontMetrics().height() + 4))
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        for i, text in enumerate(["99999 × 99999", "999.9 MB", "Downloading"], 1):
            self.table.setColumnWidth(i, self.fontMetrics().horizontalAdvance(text) + 17)
        self.table.cellDoubleClicked.connect(self.inspect_row)
        files.addWidget(self.table, 1)
        self.errors = QCheckBox("Errors only")
        self.errors.toggled.connect(self.filter_rows)
        self.metrics = []
        counts = QHBoxLayout()
        counts.setSpacing(4)
        for name, value in [
            ("Images", "0"),
            ("Size", "0 B"),
            ("Verified", "0"),
            ("Received", "0 B"),
        ]:
            field = QLabel(value)
            self.metrics.append(field)
            counts.addWidget(QLabel(name + ":"))
            counts.addWidget(field)
            counts.addStretch()
        counts.addWidget(self.errors)
        files.addLayout(counts)
        destination = section(right, "Destination")
        default = (
            Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DownloadLocation))
            / "Wikimedia"
        )
        self.path = QLineEdit(str(out or self.settings.value("path", str(default))))
        self.path.setCursorPosition(0)
        self.browse_button = button("Browse…", self.browse)
        destination.addLayout(row(self.path, self.browse_button, button("Open", self.open_folder)))
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setValue(0)
        self.progress.setFixedHeight(15)
        destination.addWidget(self.progress)
        self.status = QLabel("Ready")
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        self.status.setMinimumWidth(120)
        self.status.setFixedHeight(self.fontMetrics().height() * 2 + 4)
        self.status.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        destination.addWidget(self.status)

    def build_footer(self, layout):
        layout.addWidget(divider())
        well = QFrame()
        well.setFrameStyle(QFrame.Shape.Panel | QFrame.Shadow.Sunken)
        well.setBackgroundRole(QPalette.ColorRole.Mid)
        well.setAutoFillBackground(True)
        layout.addWidget(well)
        self.identity = button("Contact…", self.edit_contact)
        self.preview = button("Preview", lambda: self.start(True))
        self.download = button("Download", lambda: self.start(False))
        self.stop = button("Stop", self.cancel)
        self.stop.setEnabled(False)
        buttons = row(self.identity, None, self.stop, self.preview, self.download)
        buttons.setSpacing(2)
        buttons.setContentsMargins(5, 4, 5, 4)
        well.setLayout(buttons)

    def busy(self, running):
        for widget in (
            self.panel,
            self.identity,
            self.path,
            self.browse_button,
            self.preview,
            self.download,
        ):
            widget.setEnabled(not running)
        self.stop.setEnabled(running)

    def load_options(self):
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
        self.settings.setValue("geometry", self.saveGeometry())
        self.settings.setValue("split", self.split.saveState())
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
            "Public profile URL or email for Wikimedia\nSaved locally and sent in request headers",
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
                self.status.setText("No sources")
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
        self.busy(True)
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
        self.status.setText("Stopping…")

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
        self.busy(False)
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
                text = "Stopped"
                for index in self.rows.values():
                    item = self.table.item(index, 3)
                    if item.text() in ("Downloading", "Queued"):
                        item.setText("Stopped")
            elif self.job.opt.dry_run:
                text = "Preview complete" if not e["failed"] else "Preview finished with errors"
            else:
                text = f"{e['downloaded']} downloaded · {e['verified']} already verified · {e['failed']} errors · {e['seconds']} s"
            if not e["found"] and not e["failed"] and not e["cancelled"]:
                text = "No matching images"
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
                values = [name, "", "", ""]
                if kind == "found":
                    self.count += 1
                    self.total += e["size"]
                    self.links[index] = e["page"]
                    values[1] = f"{e['width']} × {e['height']}"
                    values[2] = human(e["size"])
                for col, text in enumerate(values):
                    item = QTableWidgetItem(text)
                    if col == 0:
                        item.setIcon(
                            QIcon.fromTheme(
                                "image-x-generic" if kind == "found" else "dialog-warning"
                            )
                        )
                    item.setToolTip(text)
                    self.table.setItem(index, col, item)
            index = self.rows[name]
            item = self.table.item(index, 3)
            state = kind.capitalize()
            if kind == "found":
                state = "Matched" if self.job.opt.dry_run else "Queued"
            elif kind in ("downloaded", "verified"):
                item.setIcon(QIcon.fromTheme("dialog-ok-apply"))
                self.complete += 1
            elif kind == "failed":
                self.failed += 1
                item.setIcon(QIcon.fromTheme("dialog-warning"))
                item.setToolTip(name + "\n" + e["detail"])
                self.status.setText(e["detail"])
            item.setText(state)
            self.table.setRowHidden(index, self.errors.isChecked() and kind != "failed")
        self.refresh()


def create_app():
    app = QApplication([sys.argv[0]])
    app.setWindowIcon(
        QIcon.fromTheme("folder-download", QIcon(str(Path(__file__).with_name("icon.svg"))))
    )
    app.setDesktopFileName("wikifetch")
    return app


def launch(sources=(), out=None, contact=""):
    app = create_app()
    window = Window(sources, out, contact)
    window.show()
    return app.exec()
