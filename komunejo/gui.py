import sys
import threading
import time
from pathlib import Path
from urllib.parse import quote

from PyQt6.QtCore import QSettings, QSize, QStandardPaths, Qt, QThread, QUrl, pyqtSignal
from PyQt6.QtGui import QDesktopServices, QIcon, QPalette
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QDoubleSpinBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QSizePolicy,
    QSpinBox,
    QStyle,
    QTableWidgetItem,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from .engine import run
from .model import COMMONS, Options, contact_default, human, read_list, save_contact, source
from .panes import FileHeader, FileTable, Sources, button, column, divider, fields, row, tool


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
        self.settings = QSettings("Komunejo", "Komunejo")
        if not self.settings.allKeys():
            previous = QSettings("WikiFetch", "WikiFetch")
            for key in previous.allKeys():
                self.settings.setValue(key, previous.value(key))
        self.contact = contact or contact_default()
        self.job = None
        self.closing = False
        self.setWindowTitle("Komunejo")
        self.resize(714, 482)
        layout = column(self)
        self.panel = QWidget()
        layout.addWidget(self.panel)
        self.build_inputs(sources, out)
        self.build_files(layout)
        self.build_footer(layout)
        if self.settings.contains("geometry"):
            self.restoreGeometry(self.settings.value("geometry"))
        self.rows = {}
        self.links = {}
        self.load_options()
        self.show_options(False)
        self.input.setFocus()

    def build_inputs(self, sources, out):
        top = column(self.panel)
        grid = QGridLayout()
        grid.setContentsMargins(12, 9, 9, 6)
        grid.setHorizontalSpacing(5)
        grid.setVerticalSpacing(5)
        grid.setColumnStretch(1, 1)
        self.input = Sources()
        self.input.setToolTip("One wiki URL, page, Category: or File: title per line")
        self.input.setPlainText(
            "\n".join(map(url_for, sources)) or self.settings.value("sources", "")
        )
        default = (
            Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DownloadLocation))
            / "Wikimedia"
        )
        self.path = QLineEdit(str(out or self.settings.value("path", str(default))))
        self.path.setCursorPosition(0)
        self.path.setMinimumHeight(25)
        for i, (caption, field, action) in enumerate(
            [
                (
                    "&Source:",
                    self.input,
                    tool(
                        "document-import",
                        "Import list…",
                        self.import_list,
                        QStyle.StandardPixmap.SP_FileIcon,
                    ),
                ),
                (
                    "&Path:",
                    self.path,
                    tool("folder", "Browse…", self.browse, QStyle.StandardPixmap.SP_DirIcon),
                ),
            ]
        ):
            label = QLabel(caption)
            label.setBuddy(field)
            grid.addWidget(label, i, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            grid.addWidget(field, i, 1)
            grid.addWidget(action, i, 2, Qt.AlignmentFlag.AlignTop)
        top.addLayout(grid)
        top.addWidget(divider())
        self.advanced = QToolButton()
        self.advanced.setText("&Advanced")
        self.advanced.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.advanced.setIconSize(QSize(11, 11))
        self.advanced.setAutoRaise(True)
        self.advanced.clicked.connect(lambda: self.show_options(self.options.isHidden()))
        self.active_options = QLabel()
        disclosure = row(self.advanced, None, self.active_options)
        disclosure.setContentsMargins(5, 0, 10, 0)
        top.addLayout(disclosure)
        self.options = QWidget()
        top.addWidget(self.options)
        self.build_options()

    def show_options(self, expanded):
        self.options.setVisible(expanded)
        self.advanced.setArrowType(Qt.ArrowType.DownArrow if expanded else Qt.ArrowType.RightArrow)
        flags = []
        if self.recursive.isChecked():
            flags.append(f"Depth {self.depth.value()}" if self.depth.value() else "All levels")
        if self.limit.value():
            flags.append(f"Limit {self.limit.value()}")
        if self.ext.text() or self.min_w.value() or self.min_h.value() or self.max_mb.value():
            flags.append("Filtered")
        if self.overwrite.isChecked():
            flags.append("Replace differing files")
        self.active_options.setText("" if expanded else " · ".join(flags))

    def build_options(self):
        body = QHBoxLayout(self.options)
        body.setContentsMargins(12, 4, 12, 9)
        body.setSpacing(18)
        left = fields(body)
        self.domain = QLineEdit(self.settings.value("domain", COMMONS))
        self.domain.setToolTip("Default wiki for bare titles")
        self.recursive = QCheckBox("Subcategories")
        self.depth = spin(999, 1, zero="All levels")
        self.depth.setEnabled(False)
        self.recursive.toggled.connect(self.depth.setEnabled)
        self.depth.setToolTip("Subcategory depth")
        left.addRow("Wiki", self.domain)
        left.addRow(self.recursive, self.depth)
        self.limit = spin(99999999, zero="Unlimited")
        self.ext = QLineEdit()
        self.ext.setToolTip("Comma-separated extensions, e.g. jpg,png")
        self.min_w = spin(999999, suffix=" px")
        self.min_h = spin(999999, suffix=" px")
        self.max_mb = spin(999999, suffix=" MB")
        left.addRow("Image limit", self.limit)
        left.addRow("Extensions", self.ext)
        left.addRow("Min. size", row(self.min_w, QLabel("×"), self.min_h))
        self.min_w.setAccessibleName("Minimum width")
        self.min_h.setAccessibleName("Minimum height")
        left.addRow("Max. file size", self.max_mb)
        right = fields(body)
        self.jobs = spin(2, 2, 1)
        self.speed = QDoubleSpinBox()
        self.speed.setDecimals(1)
        self.speed.setRange(0.1, 25)
        self.speed.setSuffix(" Mbps")
        self.speed.setValue(24)
        self.retries = spin(50, 4, zero="None")
        right.addRow("Parallel files", self.jobs)
        right.addRow("Speed limit", self.speed)
        right.addRow("Retries", self.retries)
        self.metadata = QCheckBox("Save credits")
        self.metadata.setToolTip("Write credits and license data as JSON")
        self.overwrite = QCheckBox("Replace differing files")
        self.overwrite.setToolTip("Replace only after checksum verification")
        right.addRow(self.metadata)
        right.addRow(self.overwrite)
        self.identity = button("Contact…", self.edit_contact)
        right.addRow(self.identity)

    def build_files(self, layout):
        layout.addWidget(divider())
        self.summary = QLabel("0 images")
        self.status = QLabel()
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.status.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.errors = QCheckBox("Errors only")
        self.errors.hide()
        self.errors.toggled.connect(self.filter_rows)
        summary = row(self.summary, self.status, self.errors)
        summary.setStretch(1, 1)
        summary.setContentsMargins(12, 6, 10, 6)
        layout.addLayout(summary)
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(9)
        self.progress.hide()
        layout.addWidget(self.progress)
        layout.addWidget(divider())
        files = QVBoxLayout()
        files.setContentsMargins(6, 6, 6, 6)
        layout.addLayout(files, 1)
        self.table = FileTable(0, 4)
        self.table.setHorizontalHeader(FileHeader(Qt.Orientation.Horizontal, self.table))
        self.table.setHorizontalHeaderLabels(["Filename", "Dimensions", "Size", "Status"])
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setShowGrid(False)
        self.table.setWordWrap(False)
        self.table.setToolTip("Double-click for the file page or error details")
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setMinimumSectionSize(18)
        self.table.verticalHeader().setDefaultSectionSize(max(20, self.fontMetrics().height() + 2))
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setFixedHeight(max(22, self.fontMetrics().height() + 4))
        for i, text in enumerate(["99999 × 99999", "999.9 MB", "Downloading"], 1):
            self.table.setColumnWidth(i, self.fontMetrics().horizontalAdvance(text) + 18)
        self.table.cellDoubleClicked.connect(self.inspect_row)
        files.addWidget(self.table)

    def build_footer(self, layout):
        layout.addWidget(divider())
        well = QFrame()
        well.setBackgroundRole(QPalette.ColorRole.Mid)
        well.setAutoFillBackground(True)
        layout.addWidget(well)
        self.preview = button("Pre&view", lambda: self.start(True))
        self.download = button("&Download", lambda: self.start(False))
        self.download.setIcon(QIcon.fromTheme("download"))
        self.stop = button("S&top", self.cancel)
        self.stop.setEnabled(False)
        controls = row(
            button("&Open folder", self.open_folder), None, self.stop, self.preview, self.download
        )
        controls.setSpacing(7)
        controls.setContentsMargins(8, 6, 8, 6)
        well.setLayout(controls)

    def busy(self, running):
        for widget in (self.panel, self.preview, self.download):
            widget.setEnabled(not running)
        self.progress.setVisible(running)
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
        self.status.clear()
        self.status.setToolTip("")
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
        text = f"{self.count} image" + ("" if self.count == 1 else "s")
        if self.count:
            text += f" · {human(self.total)}"
        if self.complete:
            text += f" · {self.complete} verified"
        self.summary.setText(text)
        self.summary.setToolTip(f"{human(self.received)} received")
        self.errors.setVisible(bool(self.failed))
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
            self.status.setToolTip(e["detail"])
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
                text = "" if not e["failed"] else "Preview finished with errors"
            else:
                text = f"{e['downloaded']} downloaded · {e['seconds']} s"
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
                    item.setToolTip(text)
                    self.table.setItem(index, col, item)
            index = self.rows[name]
            item = self.table.item(index, 3)
            state = kind.capitalize()
            if kind == "found":
                state = "Matched" if self.job.opt.dry_run else "Queued"
            elif kind in ("downloaded", "verified"):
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
    app.setDesktopFileName("komunejo")
    return app


def launch(sources=(), out=None, contact=""):
    app = create_app()
    window = Window(sources, out, contact)
    window.show()
    return app.exec()
