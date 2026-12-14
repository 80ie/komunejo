from PyQt6.QtCore import Qt
from PyQt6.QtGui import QLinearGradient, QPainter
from PyQt6.QtWidgets import (
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
)


class Strip(QLabel):
    def __init__(self, title):
        super().__init__(title)
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setContentsMargins(3, 0, 3, 2)
        self.setMinimumHeight(19)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def paintEvent(self, event):
        palette = self.palette()
        gradient = QLinearGradient(0, 0, 0, self.height() - 2)
        gradient.setColorAt(0, palette.mid().color())
        gradient.setColorAt(1, palette.midlight().color())
        with QPainter(self) as painter:
            painter.fillRect(self.rect(), gradient)
            painter.fillRect(0, self.height() - 2, self.width(), 1, palette.dark())
            painter.fillRect(0, self.height() - 1, self.width(), 1, palette.light())
        super().paintEvent(event)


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


def section(layout, title, stretch=0, inset=10):
    if layout.count():
        layout.addWidget(divider())
    layout.addWidget(Strip(title))
    body = QVBoxLayout()
    body.setContentsMargins(inset, 8, inset, 8)
    body.setSpacing(3)
    layout.addLayout(body, stretch)
    return body


def fields(parent):
    form = QFormLayout()
    form.setContentsMargins(0, 0, 0, 0)
    form.setLabelAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
    form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
    form.setHorizontalSpacing(5)
    form.setVerticalSpacing(3)
    parent.addLayout(form)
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
