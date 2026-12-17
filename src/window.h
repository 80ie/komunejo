#pragma once
#include "engine.h"
#include <QElapsedTimer>
#include <QSettings>
#include <QWidget>

class QCheckBox;
class QDoubleSpinBox;
class QLabel;
class QLineEdit;
class QPlainTextEdit;
class QProgressBar;
class QPushButton;
class QSpinBox;
class QTableWidget;
class QToolButton;
class QVBoxLayout;

namespace komunejo {
class Window : public QWidget {
public:
    Window(const QList<Source> &sources = {}, const QString &out = {}, const QString &contact = {},
           ManagerFactory factory = {});
    ~Window() override;

protected:
    void closeEvent(QCloseEvent *event) override;

private:
    void buildInputs(const QList<Source> &sources, const QString &out);
    void buildOptions();
    void buildFiles(QVBoxLayout *layout);
    void buildFooter(QVBoxLayout *layout);
    void showOptions(bool expanded);
    void remember();
    void importList();
    void openFolder();
    bool editContact();
    void start(bool preview);
    void cancel();
    void busy(bool running);
    void handle(const QJsonObject &event);
    void refresh();
    void updateRow(const QJsonObject &event);

    QSettings settings{QSettings::defaultFormat(), QSettings::UserScope, "Komunejo", "Komunejo"};
    QHash<QString, QWidget *> controls;
    QString contact;
    ManagerFactory factory;
    QWidget *panel, *options;
    QPlainTextEdit *input;
    QLineEdit *path, *domain, *ext;
    QToolButton *advanced;
    QCheckBox *recursive, *metadata, *overwrite, *errors;
    QSpinBox *depth, *limit, *minWidth, *minHeight, *maxMb, *jobs, *retries;
    QDoubleSpinBox *speed;
    QLabel *activeOptions, *summary, *status;
    QProgressBar *progress;
    QTableWidget *table;
    QPushButton *preview, *download, *stopButton;
    QHash<QString, int> rows;
    QThread *job = nullptr;
    std::atomic_bool stop{false};
    bool closing = false, dryRun = false;
    QElapsedTimer timer;
    qint64 total = 0, received = 0;
    int count = 0, complete = 0, failed = 0;
};
} // namespace komunejo
