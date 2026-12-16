from PyQt6.QtCore import Qt
from PyQt6.QtGui import QIcon, QLinearGradient, QPainter
from PyQt6.QtWidgets import (
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QTableWidget,
    QToolButton,
    QVBoxLayout,
)


class FileHeader(QHeaderView):
    def paintSection(self, painter, rect, index):
        palette = self.palette()
        gradient = QLinearGradient(0, rect.top(), 0, rect.bottom())
        gradient.setColorAt(0, palette.mid().color())
        gradient.setColorAt(1, palette.midlight().color())
        painter.save()
        painter.fillRect(rect, gradient)
        painter.setPen(palette.dark().color())
        painter.drawLine(rect.bottomLeft(), rect.bottomRight())
        painter.drawLine(rect.topRight(), rect.bottomRight())
        painter.setPen(palette.windowText().color())
        text = self.model().headerData(index, self.orientation())
        area = rect.adjusted(6, 0, -3, 0)
        painter.drawText(
            area,
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            self.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, max(0, area.width())),
        )
        painter.restore()


class FileTable(QTableWidget):
    def paintEvent(self, event):
        super().paintEvent(event)
        header = self.horizontalHeader()
        with QPainter(self.viewport()) as painter:
            painter.setPen(self.palette().mid().color())
            for column in range(self.columnCount() - 1):
                x = header.sectionViewportPosition(column) + header.sectionSize(column) - 1
                painter.drawLine(x, 0, x, self.viewport().height())


class Sources(QPlainTextEdit):
    def __init__(self):
        super().__init__()
        self.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setTabChangesFocus(True)
        self.document().setDocumentMargin(2)
        self.blockCountChanged.connect(self.fit_rows)
        self.fit_rows(1)

    def fit_rows(self, count):
        self.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
            if count <= 4
            else Qt.ScrollBarPolicy.ScrollBarAsNeeded
        )
        self.setFixedHeight(max(25, self.fontMetrics().height() * min(count, 4) + 8))


def tool(name, tip, action, fallback):
    widget = QToolButton()
    widget.setIcon(QIcon.fromTheme(name, widget.style().standardIcon(fallback)))
    widget.setFixedSize(25, 25)
    widget.setToolTip(tip)
    widget.setAccessibleName(tip)
    widget.clicked.connect(action)
    return widget


def column(widget):
    layout = QVBoxLayout(widget)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(0)
    return layout


def divider():
    rule = QFrame()
    rule.setFrameShape(QFrame.Shape.HLine)
    rule.setFrameShadow(QFrame.Shadow.Sunken)
    rule.setFixedHeight(2)
    return rule


def fields(parent):
    form = QFormLayout()
    form.setContentsMargins(0, 0, 0, 0)
    form.setLabelAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
    form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
    form.setHorizontalSpacing(5)
    form.setVerticalSpacing(3)
    parent.addLayout(form, 1)
    return form


def button(title, action):
    widget = QPushButton(title)
    widget.setMinimumSize(max(60, widget.fontMetrics().horizontalAdvance(title) + 12), 25)
    widget.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
    widget.clicked.connect(action)
    return widget


def row(*items):
    layout = QHBoxLayout()
    layout.setSpacing(5)
    for item in items:
        if item is None:
            layout.addStretch()
        else:
            layout.addWidget(item)
    return layout
