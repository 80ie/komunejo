#include "model.h"
#include <QCryptographicHash>
#include <QDir>
#include <QRegularExpression>
#include <QSaveFile>
#include <QTextStream>
#include <QUrl>
#include <QUrlQuery>
#include <cmath>

namespace komunejo {
QString expandPath(QString path) {
    path = QDir::fromNativeSeparators(path);
    if (path == "~" || path.startsWith("~/"))
        path.replace(0, 1, QDir::homePath());
    return path;
}

QString userDir(bool state) {
    auto root = qEnvironmentVariable(state ? "XDG_STATE_HOME" : "XDG_CONFIG_HOME");
    if (!root.isEmpty())
        return root + "/komunejo";
#ifdef Q_OS_WIN
    root = qEnvironmentVariable(state ? "LOCALAPPDATA" : "APPDATA");
    if (root.isEmpty())
        root = QDir::homePath() + (state ? "/AppData/Local" : "/AppData/Roaming");
    return root + "/Komunejo";
#elif defined(Q_OS_MACOS)
    return QDir::homePath() + "/Library/Application Support/Komunejo";
#else
    return QDir::homePath() + (state ? "/.local/state/komunejo" : "/.config/komunejo");
#endif
}

QString defaultContact() {
    for (auto key : {"KOMUNEJO_CONTACT", "WIKIFETCH_CONTACT"}) {
        auto value = qEnvironmentVariable(key);
        if (!value.isEmpty())
            return value;
    }
    for (auto folder : {userDir(), QFileInfo(userDir()).path() + "/wikifetch"}) {
        QFile file(folder + "/contact");
        if (file.open(QIODevice::ReadOnly))
            return QString::fromUtf8(file.readAll()).trimmed();
    }
    return {};
}

static void checkContact(const QString &contact) {
    static const QRegularExpression pattern(
        R"(\A(?=[!-~]+\z)(?:https?://[^/()]+(?:/[^()]*)?|[^@()]+@[^@()]+\.[^@()]+)\z)");
    if (!pattern.match(contact).hasMatch())
        throw Error(
            "Set a contact email or full public profile URL with --contact or the GUI Contact button.");
}

void atomicWrite(const QString &path, const QByteArray &data) {
    if (QFileInfo(path).isSymLink())
        throw Error("Refusing to write through a symbolic link");
    if (!QDir().mkpath(QFileInfo(path).path()))
        throw Error("Cannot create directory for " + path);
    QSaveFile file(path);
    if (!file.open(QIODevice::WriteOnly) || !file.setPermissions(QFile::ReadOwner | QFile::WriteOwner) ||
        file.write(data) != data.size() || !file.commit())
        throw Error(path + ": " + file.errorString());
}

void saveContact(const QString &value) {
    checkContact(value);
    atomicWrite(userDir() + "/contact", value.toUtf8() + '\n');
}

QString safeName(QString name) {
    static const QRegularExpression unsafe(R"([\x00-\x1f/\\\x7f])");
    name = name.replace(unsafe, "_").trimmed();
#ifdef Q_OS_WIN
    static const QRegularExpression devices(
        R"(^(CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|(?:COM|LPT)[1-9¹²³])$)");
    static const QRegularExpression trailing("[. ]+$");
    name.replace(QRegularExpression(R"([<>:"|?*])"), "_").remove(trailing);
    if (devices.match(name.section('.', 0, 0).trimmed().toUpper()).hasMatch())
        name.prepend('_');
#endif
    if (name.isEmpty() || name.startsWith('.'))
        name.prepend('_');
    auto bytes = name.toUtf8();
    if (bytes.size() > 230) {
        auto hash = QCryptographicHash::hash(bytes, QCryptographicHash::Sha256).toHex().left(16);
        int end = 185;
        while ((bytes[end] & 0xc0) == 0x80)
            --end;
        auto dot = name.lastIndexOf('.');
        auto suffix = dot < 0 || dot == name.size() - 1 ? QString() : name.mid(dot, 7);
        if (!suffix.isEmpty() && suffix.back().isHighSurrogate())
            suffix.chop(1);
        name = QString::fromUtf8(bytes.left(end)) + "-" + hash + suffix;
#ifdef Q_OS_WIN
        name.remove(trailing);
#endif
    }
    return name;
}

QString filenameKey(QString name) {
#ifdef Q_OS_MACOS
    return name.toCaseFolded().normalized(QString::NormalizationForm_C);
#elif defined(Q_OS_WIN)
    return name.toCaseFolded();
#else
    return name;
#endif
}

static bool isUrl(const QString &text) {
    return text.startsWith("https://") || text.startsWith("http://");
}

Source source(QString text, QString host, std::optional<Kind> kind) {
    text = text.trimmed();
    if (isUrl(text)) {
        QUrl url(text);
        host = url.host();
        if (url.path().startsWith("/wiki/"))
            text = url.path().mid(6);
        else if (url.path() == "/w/index.php") {
            auto query = url.query(QUrl::FullyEncoded).replace('+', ' ');
            text = QUrlQuery(query).queryItemValue("title", QUrl::FullyDecoded);
        } else
            throw Error("Use the wiki page URL, e.g. https://commons.wikimedia.org/wiki/Category:Birds");
    }
    host = host.toLower().replace(".m.", ".");
    static const QRegularExpression projects(
        R"(\A(?:[a-z0-9-]+\.)*(?:wikimedia|wikipedia|wiktionary|wikibooks|wikinews|wikiquote|wikisource|wikiversity|wikivoyage|wikidata|mediawiki|wikifunctions)\.org\z)");
    if (!projects.match(host).hasMatch() || host == "upload.wikimedia.org")
        throw Error("Unsupported Wikimedia project: " + host);
    text = text.replace('_', ' ').simplified().remove(QRegularExpression("^:+"));
    auto colon = text.indexOf(':');
    if (colon >= 0) {
        auto prefix = text.left(colon).toLower();
        if (prefix == "category" && (!kind || kind == Kind::Category)) {
            kind = Kind::Category;
            text = text.mid(colon + 1).trimmed();
        } else if ((prefix == "file" || prefix == "image") && (!kind || kind == Kind::File)) {
            kind = Kind::File;
            text = text.mid(colon + 1).trimmed();
        }
    }
    static const QRegularExpression invalid(R"([|#\[\]{}<>\x00])");
    if (text.isEmpty() || text.contains(invalid))
        throw Error("Invalid wiki title: '" + text + "'");
    if (kind == Kind::Category || kind == Kind::File) {
        text = text.left(1).toUpper() + text.mid(1);
        text.prepend(kind == Kind::File ? "File:" : "Category:");
    }
    return {host, kind.value_or(Kind::Page), text};
}

QString Source::url() const {
    return "https://" + host + "/wiki/" +
           QUrl::toPercentEncoding(QString(title).replace(' ', '_'), ":/,");
}

QList<Source> readList(const QString &path, const QString &host) {
    QFile file(expandPath(path));
    if (!(path == "-" ? file.open(stdin, QIODevice::ReadOnly) : file.open(QIODevice::ReadOnly)))
        throw Error(path + ": " + file.errorString());
    QTextStream input(&file);
    input.setEncoding(QStringConverter::Utf8);
    QList<Source> result;
    while (!input.atEnd()) {
        auto line = input.readLine().trimmed();
        if (line.isEmpty() || line.startsWith('#'))
            continue;
        if (isUrl(line) || line.startsWith("Category:", Qt::CaseInsensitive))
            result.append(source(line, host));
        else
            result.append(source(line, host, Kind::File));
    }
    if (file.error() != QFile::NoError)
        throw Error(path + ": " + file.errorString());
    return result;
}

void Options::validate() const {
    checkContact(contact);
    if (depth < -1 || std::min({limit, minWidth, minHeight, retries}) < 0 || maxMb < 0 ||
        !std::isfinite(maxMb))
        throw Error("Limits and retries must be non-negative.");
    if (jobs < 1 || jobs > 2 || !(mbps >= 0.1 && mbps <= 25))
        throw Error("Use 1 or 2 workers and 0.1 to 25 Mbps.");
    static const QRegularExpression pattern(R"(\A[\w., *]*\z)",
                                            QRegularExpression::UseUnicodePropertiesOption);
    if (!pattern.match(extensions).hasMatch())
        throw Error("Use comma-separated file extensions, e.g. jpg,png,webp.");
    if (out.isEmpty())
        throw Error("Choose a destination folder.");
}

bool Image::matches(const Options &opt) const {
    if (!mime.startsWith("image/") || width < opt.minWidth || height < opt.minHeight ||
        (opt.maxMb && size > opt.maxMb * 1000000))
        return false;
    static const QRegularExpression separator("[, ]+"), prefix("^[*.]+");
    auto exts = opt.extensions.split(separator, Qt::SkipEmptyParts);
    for (auto ext : exts)
        if (!ext.remove(prefix).compare(name.section('.', -1), Qt::CaseInsensitive))
            return true;
    return exts.isEmpty();
}

QJsonObject Image::json() const {
    return {{"name", name},
            {"url", url},
            {"page", page},
            {"size", size},
            {"width", width},
            {"height", height},
            {"sha1", sha1},
            {"mime", mime},
            {"credits", credits.isEmpty() ? QJsonValue::Null : QJsonValue(credits)}};
}

QString human(double bytes) {
    for (auto unit : {"B", "KB", "MB", "GB", "TB"}) {
        if (bytes < 1000 || unit == QStringLiteral("TB"))
            return QString::number(bytes, 'f', unit[0] == 'B' ? 0 : 1) + " " + unit;
        bytes /= 1000;
    }
    return {};
}
} // namespace komunejo
