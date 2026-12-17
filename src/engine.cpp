#include "discovery.h"
#include <QCryptographicHash>
#include <QDir>
#include <QJsonDocument>
#include <QSemaphore>
#include <QThreadPool>
#include <cmath>
#include <cerrno>
#include <cstdio>
#include <cstring>
#ifdef Q_OS_WIN
#include <qt_windows.h>
#include <io.h>
#else
#include <sys/file.h>
#include <unistd.h>
#endif

namespace komunejo {
class RunLock {
    QFile file;

public:
    RunLock() : file(userDir(true) + "/running.lock") {
        if (!QDir().mkpath(userDir(true)) || !file.open(QIODevice::ReadWrite))
            throw Error("Cannot open job lock: " + file.fileName());
#ifdef Q_OS_WIN
        auto handle = reinterpret_cast<HANDLE>(_get_osfhandle(file.handle()));
        if (!LockFile(handle, 0, 0, 1, 0))
#else
        if (flock(file.handle(), LOCK_EX | LOCK_NB) != 0)
#endif
            throw Error("Komunejo is already running a job. Wait or stop it before starting another.");
    }
};

static QString cachePath(const QString &out) {
    auto path = out + "/.komunejo";
    auto legacy = out + "/.wikifetch";
    if (!QFileInfo::exists(path) && QFileInfo(legacy).isDir())
        path = legacy;
    if (QFileInfo(path).isSymLink() || !QDir().mkpath(path))
        throw Error("Invalid download cache directory: " + path);
    return path;
}

static void digest(const QString &path, Network &net, QCryptographicHash &hash) {
    QFile file(path);
    if (!file.open(QIODevice::ReadOnly))
        throw Error(file.errorString());
    while (!file.atEnd()) {
        net.wait();
        hash.addData(file.read(1024 * 1024));
        if (file.error() != QFile::NoError)
            throw Error(file.errorString());
    }
}

static void transfer(Network &net, const Image &image, const QString &path) {
    QFile part(path);
    if (QFileInfo(path).isSymLink())
        throw Error("Refusing to write through a symbolic link");
    auto offset = part.size();
    if (offset > image.size)
        offset = 0;
    QCryptographicHash hash(QCryptographicHash::Sha1);
    if (offset)
        digest(path, net, hash);
    if (offset < image.size || !image.size) {
        QNetworkRequest request{QUrl(image.url)};
        request.setRawHeader("Accept-Encoding", "identity");
        if (offset)
            request.setRawHeader("Range", "bytes=" + QByteArray::number(offset) + "-");
        auto start = [&](const QNetworkReply &reply) {
            int status = reply.attribute(QNetworkRequest::HttpStatusCodeAttribute).toInt();
            if (status == 416 && offset) {
                if (!part.remove())
                    throw Error(part.errorString());
                throw Temporary("Server rejected partial download");
            }
            if (status >= 400)
                throw Error(QString("HTTP %1").arg(status));
            if (status == 200) {
                offset = 0;
                hash.reset();
            } else {
                auto range = QString("bytes %1-%2/%3").arg(offset).arg(image.size - 1).arg(image.size);
                if (status != 206 || reply.rawHeader("Content-Range") != range.toLatin1())
                    throw Error("Invalid range response");
            }
            if (QFileInfo(path).isSymLink() ||
                !part.open(QIODevice::WriteOnly | (offset ? QIODevice::Append : QIODevice::Truncate)))
                throw Error("Cannot write partial download: " + part.errorString());
        };
        net.get(request, start, [&](const QByteArray &chunk) {
            net.throttle(chunk.size());
            if (chunk.size() > image.size - offset)
                throw Error("File changed size. Run the job again.");
            if (part.write(chunk) != chunk.size())
                throw Error(part.errorString());
            offset += chunk.size();
            hash.addData(chunk);
        });
        if (!part.flush())
            throw Error(part.errorString());
#ifdef Q_OS_WIN
        if (_commit(part.handle()) != 0)
#else
        if (fsync(part.handle()) != 0)
#endif
            throw Error("Cannot sync partial download");
        part.close();
    }
    if (QFileInfo(path).size() != image.size)
        throw Temporary("Incomplete response");
    if (hash.result().toHex() != image.sha1.toLatin1()) {
        if (!part.remove())
            throw Error(part.errorString());
        throw Temporary("SHA-1 mismatch");
    }
}

static void publish(const QString &part, const QString &dest, bool overwrite) {
#ifdef Q_OS_WIN
    if (!MoveFileExW(qUtf16Printable(QDir::toNativeSeparators(part)),
                     qUtf16Printable(QDir::toNativeSeparators(dest)),
                     overwrite ? MOVEFILE_REPLACE_EXISTING : 0))
        throw Error("Cannot move verified download to " + dest);
#else
    auto from = QFile::encodeName(part), to = QFile::encodeName(dest);
    if (overwrite ? ::rename(from, to) : ::link(from, to))
        throw Error("Cannot save " + dest + ": " + QString::fromLocal8Bit(strerror(errno)));
    if (!overwrite && !QFile::remove(part))
        throw Error("Cannot remove partial download: " + part);
#endif
}

static QString download(Network &net, const Image &image, const QString &cache) {
    auto dest = net.opt.out + "/" + image.name;
    auto key =
        QCryptographicHash::hash(image.name.toUtf8(), QCryptographicHash::Sha256).toHex().left(20);
    auto part = cache + "/" + key + "-" + image.sha1 + ".part";
    QFileInfo local(dest);
    if (local.isSymLink() || QFileInfo(part).isSymLink())
        throw Error("Refusing to write through a symbolic link");
    bool verified = false;
    if (local.exists()) {
        if (local.isFile() && local.size() == image.size) {
            QCryptographicHash hash(QCryptographicHash::Sha1);
            digest(dest, net, hash);
            verified = hash.result().toHex() == image.sha1.toLatin1();
        }
        if (!verified && !net.opt.overwrite)
            throw Error("Existing file differs. Choose another folder or use --overwrite.");
    }
    if (!verified) {
        net.retry(image.name, [&] { transfer(net, image, part); });
        net.wait();
        publish(part, dest, net.opt.overwrite);
    }
    if (net.opt.metadata) {
        auto folder = cache + "/metadata";
        if (QFileInfo(folder).isSymLink())
            throw Error("Invalid metadata directory");
        atomicWrite(folder + "/" + image.name + ".json", QJsonDocument(image.json()).toJson());
    }
    return verified ? "verified" : "downloaded";
}

QJsonObject run(const QList<Source> &sources, const Options &opt, const EventHandler &callback,
                std::atomic_bool &stop, const ManagerFactory &factory) {
    opt.validate();
    if (sources.isEmpty())
        throw Error("Enter a category, page or file.");
    RunLock lock;
    QElapsedTimer timer;
    timer.start();
    QJsonObject stats{{"found", 0}, {"downloaded", 0}, {"verified", 0}, {"failed", 0}, {"size", 0}};
    std::mutex mutex;
    Network net(
        opt, stop,
        [&](const QJsonObject &data) {
            std::lock_guard guard(mutex);
            auto event = data["event"].toString();
            if (stats.contains(event))
                stats[event] = stats[event].toInt() + 1;
            if (event == "found")
                stats["size"] = stats["size"].toInteger() + data["size"].toInteger();
            callback(data);
        },
        factory);
    const auto cache = opt.dryRun ? QString() : cachePath(opt.out);
    QSemaphore capacity(opt.jobs * 3);
    QThreadPool workers;
    workers.setMaxThreadCount(opt.jobs);
    try {
        discover(net, sources, [&](const Image &image) {
            net.report("found", image.json());
            if (opt.dryRun)
                return;
            while (!capacity.tryAcquire(1, 100))
                net.wait();
            workers.start([&, image] {
                QSemaphoreReleaser release(capacity);
                try {
                    net.wait();
                    net.report("downloading", {{"name", image.name}});
                    auto result = download(net, image, cache);
                    net.report(result, {{"name", image.name}});
                } catch (const Cancelled &) {
                    return;
                } catch (const std::exception &e) {
                    net.report("failed",
                               {{"name", image.name}, {"detail", QString::fromUtf8(e.what())}});
                }
            });
        });
    } catch (const Cancelled &) {
        stop = true;
    } catch (...) {
        stop = true;
        throw;
    }
    workers.waitForDone();
    stats["bytes"] = net.transferred();
    stats["seconds"] = std::round(timer.elapsed() / 10.) / 100;
    stats["cancelled"] = stop.load();
    net.report("summary", stats);
    return stats;
}
} // namespace komunejo
