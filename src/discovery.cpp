#include "discovery.h"
#include <QJsonArray>
#include <QQueue>
#include <QRegularExpression>
#include <QSet>

namespace komunejo {
static Image parseImage(const QJsonObject &page) {
    auto info = page["imageinfo"].toArray().first().toObject();
    auto title = page["title"].toString();
    auto url = info["url"].toString();
    auto sha1 = info["sha1"].toString().toLower();
    static const QRegularExpression digest(R"(\A[0-9a-f]{40}\z)");
    QUrl media(url);
    if (!media.isValid() || media.scheme() != "https" || media.authority() != "upload.wikimedia.org" ||
        !digest.match(sha1).hasMatch())
        throw Error("Missing or invalid Wikimedia URL or SHA-1");
    auto size = info["size"].toInteger(-1);
    auto width = info["width"].toInt(-1), height = info["height"].toInt(-1);
    if (title.isEmpty() || size < 0 || width < 0 || height < 0 || !info["descriptionurl"].isString() ||
        !info["mime"].isString())
        throw Error("Missing or invalid file information");
    QJsonObject credits;
    const auto metadata = info["extmetadata"].toObject();
    for (auto it = metadata.begin(); it != metadata.end(); ++it)
        credits[it.key()] = it.value().toObject()["value"].toString();
    return {safeName(title.mid(title.indexOf(':') + 1)),
            url,
            info["descriptionurl"].toString(),
            size,
            width,
            height,
            sha1,
            info["mime"].toString(),
            credits};
}

static QJsonObject parameters(const Source &src, bool descend, bool metadata) {
    QJsonObject params{{"prop", "imageinfo"}, {"iiprop", "url|size|sha1|mime"}};
    if (metadata) {
        params["iiprop"] = "url|size|sha1|mime|extmetadata";
        params["iiextmetadatafilter"] = "Artist|Credit|Attribution|LicenseShortName|LicenseUrl|"
                                        "UsageTerms|Copyrighted|ImageDescription";
    }
    if (src.kind == Kind::Category) {
        params["generator"] = "categorymembers";
        params["gcmtitle"] = src.title;
        params["gcmlimit"] = 50;
        params["gcmtype"] = descend ? "file|subcat" : "file";
    } else {
        params["titles"] = src.title;
        params["redirects"] = 1;
        if (src.kind == Kind::Page) {
            params["generator"] = "images";
            params["gimlimit"] = 50;
        }
    }
    return params;
}

void discover(Network &net, const QList<Source> &sources,
              const std::function<void(const Image &)> &found) {
    QQueue<std::pair<Source, int>> queue;
    QSet<QString> visited, seen;
    QHash<QString, QString> names;
    auto enqueue = [&](const Source &src, int depth) {
        auto key = src.host + "|" + QString::number(int(src.kind)) + "|" + src.title;
        if (!visited.contains(key)) {
            visited.insert(key);
            queue.enqueue({src, depth});
        }
    };
    QStringList hosts;
    QHash<QString, QStringList> files;
    for (const auto &src : sources) {
        if (src.kind != Kind::File) {
            enqueue(src, 0);
            continue;
        }
        if (!files.contains(src.host))
            hosts.append(src.host);
        auto key = src.host + "|file|" + src.title;
        if (!visited.contains(key)) {
            visited.insert(key);
            files[src.host].append(src.title);
        }
    }
    for (const auto &host : std::as_const(hosts)) {
        QStringList batch;
        int length = 0;
        for (const auto &title : std::as_const(files[host])) {
            auto size = QUrl::toPercentEncoding(title).size();
            if (!batch.isEmpty() && (batch.size() == 50 || length + size > 5500)) {
                enqueue({host, Kind::File, batch.join('|')}, 0);
                batch.clear();
                length = 0;
            }
            batch.append(title);
            length += size + 3;
        }
        enqueue({host, Kind::File, batch.join('|')}, 0);
    }

    auto fail = [&](const QString &name, const QString &detail) {
        net.report("failed", {{"name", name}, {"detail", detail}});
    };
    while (!queue.isEmpty()) {
        net.wait();
        auto [src, depth] = queue.dequeue();
        bool descend = net.opt.depth < 0 || depth < net.opt.depth;
        net.report("scan", {{"name", src.title}, {"depth", depth}, {"pending", queue.size()}});
        const auto base = parameters(src, descend, net.opt.metadata);
        QJsonObject params = base;
        while (true) {
            QJsonObject result;
            try {
                result = net.query(src.host, params);
            } catch (const Error &e) {
                fail(src.title, QString::fromUtf8(e.what()));
                break;
            }
            const auto pages = result["query"].toObject()["pages"].toArray();
            for (const auto &entry : pages) {
                net.wait();
                auto page = entry.toObject();
                auto title = page["title"].toString("?");
                int ns = page["ns"].toInt();
                if (ns == 14 && descend && src.kind == Kind::Category) {
                    enqueue({src.host, Kind::Category, title}, depth + 1);
                    continue;
                }
                if (page["imageinfo"].toArray().isEmpty()) {
                    if (ns == 6 || src.kind == Kind::File)
                        fail(title, "File missing or inaccessible");
                    continue;
                }
                Image image;
                try {
                    image = parseImage(page);
                } catch (const Error &e) {
                    fail(title, "Invalid file metadata: " + QString::fromUtf8(e.what()));
                    continue;
                }
                if (seen.contains(image.url) || !image.matches(net.opt))
                    continue;
                seen.insert(image.url);
                auto key = filenameKey(image.name);
                if (names.contains(key)) {
                    if (names[key] != image.sha1)
                        fail(image.name, "Different images share this filename. Use separate folders.");
                    continue;
                }
                names.insert(key, image.sha1);
                found(image);
                if (net.opt.limit && names.size() >= net.opt.limit)
                    return;
            }
            const auto more = result["continue"].toObject();
            if (!more.contains("gcmcontinue") && !more.contains("gimcontinue"))
                break;
            params = base;
            for (auto it = more.begin(); it != more.end(); ++it)
                params.insert(it.key(), it.value());
        }
    }
}
} // namespace komunejo
