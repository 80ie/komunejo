#pragma once

#include <QJsonObject>
#include <QStringList>
#include <optional>
#include <stdexcept>

namespace komunejo {
struct Error : std::runtime_error {
    explicit Error(const QString &message) : std::runtime_error(message.toStdString()) {}
};

inline const QString Commons = "commons.wikimedia.org";
enum class Kind { Page, Category, File };
struct Source {
    QString host;
    Kind kind;
    QString title;
    QString url() const;
};

Source source(QString text, QString host = Commons, std::optional<Kind> kind = {});
QList<Source> readList(const QString &path, const QString &host = Commons);
QString expandPath(QString path);
QString userDir(bool state = false);
QString defaultContact();
void saveContact(const QString &value);
void atomicWrite(const QString &path, const QByteArray &data);
QString safeName(QString name);
QString filenameKey(QString name);
QString human(double bytes);

struct Options {
    QString out, contact;
    int depth = 0, limit = 0;
    QString extensions;
    int minWidth = 0, minHeight = 0;
    double maxMb = 0;
    int jobs = 2;
    double mbps = 24;
    int retries = 4;
    bool dryRun = false, overwrite = false, metadata = false;
    void validate() const;
};

struct Image {
    QString name, url, page;
    qint64 size;
    int width, height;
    QString sha1, mime;
    QJsonObject credits;
    bool matches(const Options &opt) const;
    QJsonObject json() const;
};
} // namespace komunejo
