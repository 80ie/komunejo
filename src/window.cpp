#include "window.h"
#include <QCheckBox>
#include <QCloseEvent>
#include <QDesktopServices>
#include <QFileDialog>
#include <QFormLayout>
#include <QHeaderView>
#include <QInputDialog>
#include <QLabel>
#include <QLineEdit>
#include <QMessageBox>
#include <QMetaProperty>
#include <QPainter>
#include <QPlainTextEdit>
#include <QProgressBar>
#include <QPushButton>
#include <QSpinBox>
#include <QStandardPaths>
#include <QTableWidget>
#include <QThread>
#include <QToolButton>

namespace komunejo {
class FileHeader : public QHeaderView {
public:
    using QHeaderView::QHeaderView;

    void paintSection(QPainter *p, const QRect &rect, int index) const override {
        QLinearGradient gradient(0, rect.top(), 0, rect.bottom());
        gradient.setColorAt(0, palette().mid().color());
        gradient.setColorAt(1, palette().midlight().color());
        p->save();
        p->fillRect(rect, gradient);
        p->setPen(palette().dark().color());
        p->drawLine(rect.bottomLeft(), rect.bottomRight());
        p->drawLine(rect.topRight(), rect.bottomRight());
        p->setPen(palette().windowText().color());
        auto area = rect.adjusted(6, 0, -3, 0);
        auto text = model()->headerData(index, orientation()).toString();
        p->drawText(area, Qt::AlignLeft | Qt::AlignVCenter,
                    fontMetrics().elidedText(text, Qt::ElideRight, area.width()));
        p->restore();
    }
};

class FileTable : public QTableWidget {
public:
    using QTableWidget::QTableWidget;

    void paintEvent(QPaintEvent *event) override {
        QTableWidget::paintEvent(event);
        QPainter p(viewport());
        p.setPen(palette().mid().color());
        for (int i = 0; i < columnCount() - 1; ++i) {
            int x = columnViewportPosition(i) + columnWidth(i) - 1;
            p.drawLine(x, 0, x, viewport()->height());
        }
    }
};

static QVBoxLayout *column(QWidget *parent) {
    auto layout = new QVBoxLayout(parent);
    layout->setContentsMargins(0, 0, 0, 0);
    layout->setSpacing(0);
    return layout;
}

static QHBoxLayout *row(std::initializer_list<QWidget *> items) {
    auto layout = new QHBoxLayout;
    layout->setSpacing(5);
    for (auto widget : items) {
        if (widget)
            layout->addWidget(widget);
        else
            layout->addStretch();
    }
    return layout;
}

static QFrame *divider() {
    auto rule = new QFrame;
    rule->setFrameShape(QFrame::HLine);
    rule->setFrameShadow(QFrame::Sunken);
    rule->setFixedHeight(2);
    return rule;
}

static QSpinBox *spin(int max, int value = 0, int min = 0, const QString &zero = "Any",
                      const QString &suffix = {}) {
    auto widget = new QSpinBox;
    widget->setRange(min, max);
    if (!min)
        widget->setSpecialValueText(zero);
    widget->setSuffix(suffix);
    widget->setValue(value);
    return widget;
}

static QPushButton *button(const QString &title) {
    auto widget = new QPushButton(title);
    widget->setMinimumSize(std::max(60, widget->fontMetrics().horizontalAdvance(title) + 12), 25);
    widget->setSizePolicy(QSizePolicy::Fixed, QSizePolicy::Fixed);
    return widget;
}

static QString sourceText(const QList<Source> &sources) {
    QStringList urls;
    for (const auto &src : sources)
        urls.append(src.url());
    return urls.join('\n');
}

Window::Window(const QList<Source> &sources, const QString &out, const QString &contact,
               ManagerFactory factory)
    : contact(contact.isEmpty() ? defaultContact() : contact), factory(std::move(factory)) {
    if (settings.allKeys().isEmpty()) {
        QSettings previous(QSettings::defaultFormat(), QSettings::UserScope, "WikiFetch", "WikiFetch");
        for (const auto &key : previous.allKeys())
            settings.setValue(key, previous.value(key));
    }
    setWindowTitle("Komunejo");
    setWindowIcon(QIcon::fromTheme("folder-download", QIcon(":/komunejo.svg")));
    resize(714, 482);
    auto layout = column(this);
    panel = new QWidget;
    layout->addWidget(panel);
    buildInputs(sources, out);
    buildFiles(layout);
    buildFooter(layout);
    if (settings.contains("geometry"))
        restoreGeometry(settings.value("geometry").toByteArray());
    for (auto it = controls.begin(); it != controls.end(); ++it) {
        auto widget = it.value();
        widget->setObjectName(it.key());
        if (settings.contains(it.key()))
            widget->metaObject()->userProperty().write(widget, settings.value(it.key()));
    }
    showOptions(false);
    input->setFocus();
}

Window::~Window() {
    if (job) {
        stop = true;
        job->wait();
    }
}

void Window::buildInputs(const QList<Source> &sources, const QString &out) {
    auto top = column(panel);
    auto grid = new QGridLayout;
    grid->setContentsMargins(12, 9, 9, 6);
    grid->setSpacing(5);
    grid->setColumnStretch(1, 1);
    input = new QPlainTextEdit;
    input->setLineWrapMode(QPlainTextEdit::NoWrap);
    input->setHorizontalScrollBarPolicy(Qt::ScrollBarAlwaysOff);
    input->setTabChangesFocus(true);
    input->document()->setDocumentMargin(2);
    auto fit = [this](int n) {
        input->setVerticalScrollBarPolicy(n <= 4 ? Qt::ScrollBarAlwaysOff : Qt::ScrollBarAsNeeded);
        input->setFixedHeight(std::max(25, input->fontMetrics().height() * std::min(n, 4) + 8));
    };
    connect(input, &QPlainTextEdit::blockCountChanged, this, fit);
    fit(1);
    input->setToolTip("One wiki URL, page, Category: or File: title per line");
    input->setPlainText(sources.isEmpty() ? settings.value("sources").toString() : sourceText(sources));
    auto folder = QStandardPaths::writableLocation(QStandardPaths::DownloadLocation) + "/Wikimedia";
    path = new QLineEdit(out.isEmpty() ? settings.value("path", folder).toString() : out);
    path->setObjectName("path");
    path->setCursorPosition(0);
    path->setMinimumHeight(25);
    auto add = [&](int index, const QString &caption, QWidget *field, const QString &icon,
                   const QString &tip, QStyle::StandardPixmap fallback) {
        auto label = new QLabel(caption);
        label->setBuddy(field);
        auto tool = new QToolButton;
        tool->setIcon(QIcon::fromTheme(icon, style()->standardIcon(fallback)));
        tool->setFixedSize(25, 25);
        tool->setToolTip(tip);
        tool->setAccessibleName(tip);
        grid->addWidget(label, index, 0, Qt::AlignRight | Qt::AlignVCenter);
        grid->addWidget(field, index, 1);
        grid->addWidget(tool, index, 2, Qt::AlignTop);
        return tool;
    };
    auto import = add(0, "&Source:", input, "document-import", "Import list…", QStyle::SP_FileIcon);
    auto browse = add(1, "&Path:", path, "folder", "Browse…", QStyle::SP_DirIcon);
    connect(import, &QToolButton::clicked, this, &Window::importList);
    connect(browse, &QToolButton::clicked, this, [this] {
        auto folder = QFileDialog::getExistingDirectory(this, "Save images to", path->text());
        if (!folder.isEmpty())
            path->setText(folder);
    });
    top->addLayout(grid);
    top->addWidget(divider());
    advanced = new QToolButton;
    advanced->setObjectName("advanced");
    advanced->setText("&Advanced");
    advanced->setToolButtonStyle(Qt::ToolButtonTextBesideIcon);
    advanced->setIconSize({11, 11});
    advanced->setAutoRaise(true);
    connect(advanced, &QToolButton::clicked, this, [this] { showOptions(options->isHidden()); });
    activeOptions = new QLabel;
    activeOptions->setObjectName("activeOptions");
    auto disclosure = row({advanced, nullptr, activeOptions});
    disclosure->setContentsMargins(5, 0, 10, 0);
    top->addLayout(disclosure);
    options = new QWidget;
    top->addWidget(options);
    buildOptions();
}

void Window::buildOptions() {
    auto body = new QHBoxLayout(options);
    body->setContentsMargins(12, 4, 12, 9);
    body->setSpacing(18);
    auto fields = [&] {
        auto form = new QFormLayout;
        form->setContentsMargins(0, 0, 0, 0);
        form->setLabelAlignment(Qt::AlignRight | Qt::AlignVCenter);
        form->setFieldGrowthPolicy(QFormLayout::AllNonFixedFieldsGrow);
        form->setHorizontalSpacing(5);
        form->setVerticalSpacing(3);
        body->addLayout(form, 1);
        return form;
    };
    auto left = fields();
    domain = new QLineEdit(Commons);
    domain->setToolTip("Default wiki for bare titles");
    recursive = new QCheckBox("Subcategories");
    depth = spin(999, 1, 0, "All levels");
    depth->setEnabled(false);
    connect(recursive, &QCheckBox::toggled, depth, &QSpinBox::setEnabled);
    depth->setToolTip("Subcategory depth");
    limit = spin(99999999, 0, 0, "Unlimited");
    ext = new QLineEdit;
    ext->setToolTip("Comma-separated extensions, e.g. jpg,png");
    minWidth = spin(999999, 0, 0, "Any", " px");
    minHeight = spin(999999, 0, 0, "Any", " px");
    maxMb = spin(999999, 0, 0, "Any", " MB");
    minWidth->setAccessibleName("Minimum width");
    minHeight->setAccessibleName("Minimum height");
    left->addRow("Wiki", domain);
    left->addRow(recursive, depth);
    left->addRow("Image limit", limit);
    left->addRow("Extensions", ext);
    left->addRow("Min. size", row({minWidth, new QLabel("×"), minHeight}));
    left->addRow("Max. file size", maxMb);
    auto right = fields();
    jobs = spin(2, 2, 1);
    speed = new QDoubleSpinBox;
    speed->setDecimals(1);
    speed->setRange(0.1, 25);
    speed->setSuffix(" Mbps");
    speed->setValue(24);
    retries = spin(50, 4, 0, "None");
    metadata = new QCheckBox("Save credits");
    metadata->setToolTip("Write credits and license data as JSON");
    overwrite = new QCheckBox("Replace differing files");
    overwrite->setToolTip("Replace only after checksum verification");
    auto identity = button("Contact…");
    connect(identity, &QPushButton::clicked, this, &Window::editContact);
    right->addRow("Parallel files", jobs);
    right->addRow("Speed limit", speed);
    right->addRow("Retries", retries);
    right->addRow(metadata);
    right->addRow(overwrite);
    right->addRow(identity);
    controls = {
        {"domain", domain}, {"recursive", recursive}, {"depth", depth},     {"limit", limit},
        {"ext", ext},       {"min_w", minWidth},      {"min_h", minHeight}, {"max_mb", maxMb},
        {"jobs", jobs},     {"speed", speed},         {"retries", retries}, {"metadata", metadata}};
}

void Window::showOptions(bool expanded) {
    options->setVisible(expanded);
    advanced->setArrowType(expanded ? Qt::DownArrow : Qt::RightArrow);
    QStringList flags;
    if (recursive->isChecked())
        flags << (depth->value() ? QString("Depth %1").arg(depth->value()) : "All levels");
    if (limit->value())
        flags << QString("Limit %1").arg(limit->value());
    if (!ext->text().isEmpty() || minWidth->value() || minHeight->value() || maxMb->value())
        flags << "Filtered";
    if (overwrite->isChecked())
        flags << "Replace differing files";
    activeOptions->setText(expanded ? QString() : flags.join(" · "));
}

void Window::remember() {
    settings.setValue("geometry", saveGeometry());
    settings.setValue("path", path->text());
    settings.setValue("sources", input->toPlainText());
    for (auto it = controls.begin(); it != controls.end(); ++it)
        settings.setValue(it.key(), it.value()->metaObject()->userProperty().read(it.value()));
}

void Window::buildFiles(QVBoxLayout *layout) {
    layout->addWidget(divider());
    summary = new QLabel("0 images");
    status = new QLabel;
    status->setTextFormat(Qt::PlainText);
    status->setSizePolicy(QSizePolicy::Ignored, QSizePolicy::Preferred);
    status->setAlignment(Qt::AlignRight | Qt::AlignVCenter);
    errors = new QCheckBox("Errors only");
    errors->hide();
    connect(errors, &QCheckBox::toggled, this, [this](bool checked) {
        for (int i = 0; i < table->rowCount(); ++i)
            table->setRowHidden(i, checked && table->item(i, 3)->text() != "Failed");
    });
    auto strip = row({summary, status, errors});
    strip->setStretch(1, 1);
    strip->setContentsMargins(12, 6, 10, 6);
    layout->addLayout(strip);
    progress = new QProgressBar;
    progress->setTextVisible(false);
    progress->setFixedHeight(9);
    progress->hide();
    layout->addWidget(progress);
    layout->addWidget(divider());
    auto files = new QVBoxLayout;
    files->setContentsMargins(6, 6, 6, 6);
    layout->addLayout(files, 1);
    table = new FileTable(0, 4);
    auto header = new FileHeader(Qt::Horizontal, table);
    table->setHorizontalHeader(header);
    table->setHorizontalHeaderLabels({"Filename", "Dimensions", "Size", "Status"});
    table->setEditTriggers(QAbstractItemView::NoEditTriggers);
    table->setSelectionBehavior(QAbstractItemView::SelectRows);
    table->setSelectionMode(QAbstractItemView::SingleSelection);
    table->setShowGrid(false);
    table->setWordWrap(false);
    table->setToolTip("Double-click for the file page or error details");
    table->verticalHeader()->hide();
    table->verticalHeader()->setMinimumSectionSize(18);
    table->verticalHeader()->setDefaultSectionSize(std::max(20, fontMetrics().height() + 2));
    header->setSectionResizeMode(0, QHeaderView::Stretch);
    header->setFixedHeight(std::max(22, fontMetrics().height() + 4));
    int col = 1;
    for (auto text : {"99999 × 99999", "999.9 MB", "Downloading"})
        table->setColumnWidth(col++, fontMetrics().horizontalAdvance(text) + 18);
    connect(table, &QTableWidget::cellDoubleClicked, this, [this](int i, int) {
        auto item = table->item(i, 3);
        QUrl url(table->item(i, 0)->data(Qt::UserRole).toString());
        if (item->text() == "Failed")
            QMessageBox::warning(this, "Download error", item->toolTip());
        else if (url.scheme() == "https")
            QDesktopServices::openUrl(url);
    });
    files->addWidget(table);
}

void Window::buildFooter(QVBoxLayout *layout) {
    layout->addWidget(divider());
    auto well = new QFrame;
    well->setBackgroundRole(QPalette::Mid);
    well->setAutoFillBackground(true);
    layout->addWidget(well);
    auto open = button("&Open folder");
    preview = button("Pre&view");
    preview->setObjectName("preview");
    download = button("&Download");
    download->setObjectName("download");
    download->setIcon(QIcon::fromTheme("download"));
    stopButton = button("S&top");
    stopButton->setObjectName("stop");
    stopButton->setEnabled(false);
    connect(open, &QPushButton::clicked, this, &Window::openFolder);
    connect(preview, &QPushButton::clicked, this, [this] { start(true); });
    connect(download, &QPushButton::clicked, this, [this] { start(false); });
    connect(stopButton, &QPushButton::clicked, this, &Window::cancel);
    auto buttons = row({open, nullptr, stopButton, preview, download});
    buttons->setSpacing(7);
    buttons->setContentsMargins(8, 6, 8, 6);
    well->setLayout(buttons);
}

void Window::importList() {
    auto file = QFileDialog::getOpenFileName(this, "Import filenames or URLs");
    if (file.isEmpty())
        return;
    try {
        input->appendPlainText(sourceText(readList(file, domain->text().trimmed())));
    } catch (const Error &e) {
        QMessageBox::warning(this, "Cannot import", QString::fromUtf8(e.what()));
    }
}

void Window::openFolder() {
    QFileInfo folder(expandPath(path->text().trimmed()));
    if (folder.isDir())
        QDesktopServices::openUrl(QUrl::fromLocalFile(folder.absoluteFilePath()));
    else
        QMessageBox::information(this, "Save folder", "This folder will be created when you download.");
}

bool Window::editContact() {
    bool ok;
    auto value =
        QInputDialog::getText(
            this, "Wikimedia contact",
            "Public profile URL or email for Wikimedia\nSaved locally and sent in request headers",
            QLineEdit::Normal, contact, &ok)
            .trimmed();
    if (!ok)
        return false;
    try {
        saveContact(value);
        contact = value;
        return true;
    } catch (const Error &e) {
        QMessageBox::warning(this, "Cannot save contact", QString::fromUtf8(e.what()));
        return false;
    }
}

void Window::start(bool isPreview) {
    QList<Source> sources;
    Options opt;
    try {
        for (const auto &line : input->toPlainText().split('\n'))
            if (!line.trimmed().isEmpty())
                sources.append(source(line, domain->text().trimmed()));
        if (sources.isEmpty()) {
            input->setFocus();
            status->setText("No sources");
            return;
        }
        if (contact.isEmpty() && !editContact())
            return;
        opt.out = expandPath(path->text().trimmed());
        opt.contact = contact;
        opt.depth = recursive->isChecked() ? (depth->value() ? depth->value() : -1) : 0;
        opt.limit = limit->value();
        opt.extensions = ext->text().trimmed();
        opt.minWidth = minWidth->value();
        opt.minHeight = minHeight->value();
        opt.maxMb = maxMb->value();
        opt.jobs = jobs->value();
        opt.mbps = speed->value();
        opt.retries = retries->value();
        opt.dryRun = isPreview;
        opt.overwrite = overwrite->isChecked();
        opt.metadata = metadata->isChecked();
        opt.validate();
    } catch (const Error &e) {
        QMessageBox::warning(this, "Check job settings", QString::fromUtf8(e.what()));
        return;
    }
    remember();
    status->clear();
    status->setToolTip({});
    busy(true);
    table->setRowCount(0);
    errors->setChecked(false);
    rows.clear();
    total = received = count = complete = failed = 0;
    timer.start();
    stop = false;
    dryRun = isPreview;
    job = QThread::create([this, sources, opt] {
        auto send = [this](const QJsonObject &event) {
            QMetaObject::invokeMethod(this, [this, event] { handle(event); }, Qt::QueuedConnection);
        };
        try {
            run(sources, opt, send, stop, factory);
        } catch (const std::exception &e) {
            send({{"event", "fatal"}, {"detail", QString::fromUtf8(e.what())}});
        }
    });
    job->setParent(this);
    connect(job, &QThread::finished, this, [this] {
        job->deleteLater();
        job = nullptr;
        busy(false);
        if (closing)
            close();
    });
    job->start();
    refresh();
}

void Window::busy(bool running) {
    panel->setEnabled(!running);
    preview->setEnabled(!running);
    download->setEnabled(!running);
    progress->setRange(0, running ? 0 : 100);
    progress->setVisible(running);
    stopButton->setEnabled(running);
}

void Window::cancel() {
    stop = true;
    stopButton->setEnabled(false);
    status->setText("Stopping…");
}

void Window::closeEvent(QCloseEvent *event) {
    if (job) {
        closing = true;
        cancel();
        event->ignore();
    } else {
        remember();
        event->accept();
    }
}

void Window::refresh() {
    auto text = QString::number(count) + (count == 1 ? " image" : " images");
    if (count)
        text += " · " + human(total);
    if (complete)
        text += QString(" · %1 verified").arg(complete);
    summary->setText(text);
    summary->setToolTip(human(received) + " received");
    errors->setVisible(failed > 0);
    errors->setText(QString("Errors only (%1)").arg(failed));
}

void Window::updateRow(const QJsonObject &event) {
    auto name = event["name"].toString();
    auto kind = event["event"].toString();
    if (!rows.contains(name)) {
        int i = table->rowCount();
        rows.insert(name, i);
        table->insertRow(i);
        QStringList values{name, "", "", ""};
        if (kind == "found") {
            count++;
            total += event["size"].toInteger();
            values[1] = QString("%1 × %2").arg(event["width"].toInt()).arg(event["height"].toInt());
            values[2] = human(event["size"].toDouble());
        }
        for (int col = 0; col < 4; ++col) {
            auto item = new QTableWidgetItem(values[col]);
            item->setToolTip(values[col]);
            table->setItem(i, col, item);
        }
        table->item(i, 0)->setData(Qt::UserRole, event["page"].toString());
    }
    auto i = rows.value(name);
    auto item = table->item(i, 3);
    QString state = kind.left(1).toUpper() + kind.mid(1);
    if (kind == "found")
        state = dryRun ? "Matched" : "Queued";
    else if (kind == "downloaded" || kind == "verified")
        complete++;
    else if (kind == "failed") {
        failed++;
        item->setIcon(QIcon::fromTheme("dialog-warning"));
        item->setToolTip(name + "\n" + event["detail"].toString());
        status->setText(event["detail"].toString());
    }
    item->setText(state);
    table->setRowHidden(i, errors->isChecked() && kind != "failed");
}

void Window::handle(const QJsonObject &event) {
    auto kind = event["event"].toString();
    if (kind == "fatal") {
        status->setText(event["detail"].toString());
        status->setToolTip(status->text());
    } else if (kind == "summary") {
        received = event["bytes"].toInteger();
        bool cancelled = event["cancelled"].toBool();
        progress->setRange(0, 100);
        progress->setValue(cancelled ? 0 : 100);
        if (cancelled) {
            status->setText("Stopped");
            for (int i : std::as_const(rows)) {
                auto item = table->item(i, 3);
                if (item->text() == "Downloading" || item->text() == "Queued")
                    item->setText("Stopped");
            }
        } else if (!count && !failed)
            status->setText("No matching images");
        else if (dryRun)
            status->setText(failed ? "Preview finished with errors" : "");
        else
            status->setText(QString("%1 downloaded · %2 s")
                                .arg(event["downloaded"].toInt())
                                .arg(event["seconds"].toDouble()));
    } else if (kind == "traffic") {
        received = event["bytes"].toInteger();
        if (!stop)
            status->setText("Downloading  ·  " +
                            human(received / std::max(0.1, timer.elapsed() / 1000.)) + "/s average");
    } else if (kind == "scan" || kind == "retry") {
        if (!stop)
            status->setText(kind == "scan" ? "Scanning " + event["name"].toString().left(90)
                                           : event["detail"].toString().left(120));
    } else
        updateRow(event);
    refresh();
}
} // namespace komunejo
