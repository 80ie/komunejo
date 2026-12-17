#include "network.h"
#include <QDateTime>
#include <QEventLoop>
#include <QJsonDocument>
#include <QRandomGenerator>
#include <QThread>
#include <QTimer>
#include <memory>

namespace komunejo {
double retryAfter(const QByteArray &header) {
    bool ok;
    auto seconds = header.toLongLong(&ok);
    if (ok)
        return std::max(0LL, seconds) * 1.0;
    auto text = QString::fromLatin1(header).trimmed();
    if (text.endsWith(" GMT"))
        text.replace(text.size() - 3, 3, "+0000");
    auto date = QDateTime::fromString(text, Qt::RFC2822Date);
    return date.isValid() ? std::max(0., QDateTime::currentDateTimeUtc().msecsTo(date) / 1000.) : 0;
}

Network::Network(const Options &options, std::atomic_bool &stop, EventHandler handler,
                 ManagerFactory factory)
    : opt(options), stop(stop), handler(std::move(handler)), factory(std::move(factory)) {
    timer.start();
}

void Network::report(const QString &event, QJsonObject data) const {
    data["event"] = event;
    handler(data);
}

void Network::wait(double seconds) const {
    double end = now() + seconds;
    while (!stop.load()) {
        double remaining = end - now();
        if (remaining <= 0)
            return;
        QThread::usleep(static_cast<unsigned long>(std::min(0.05, remaining) * 1000000));
    }
    throw Cancelled{};
}

void Network::throttle(qint64 count) {
    double until;
    {
        std::lock_guard guard(mutex);
        mediaNext = std::max(now(), mediaNext) + count * 8. / (opt.mbps * 1000000);
        until = mediaNext;
        bytes += count;
        if (now() - lastReport >= 0.2) {
            report("traffic", {{"bytes", bytes}});
            lastReport = now();
        }
    }
    wait(until - now());
}

void Network::get(QNetworkRequest request, const std::function<void(const QNetworkReply &)> &headers,
                  const std::function<void(const QByteArray &)> &consume) {
    while (true) {
        wait();
        std::unique_lock guard(mutex);
        auto delay = pauseUntil - now();
        if (delay <= 0)
            break;
        guard.unlock();
        wait(delay);
    }
    if (!managers.hasLocalData())
        managers.setLocalData(factory ? factory() : new QNetworkAccessManager);
    request.setRawHeader("User-Agent", "Komunejo/" KOMUNEJO_VERSION " (" + opt.contact.toUtf8() +
                                           ") Qt/" QT_VERSION_STR);
    request.setAttribute(QNetworkRequest::RedirectPolicyAttribute,
                         QNetworkRequest::ManualRedirectPolicy);
    request.setTransferTimeout(30000);
    std::unique_ptr<QNetworkReply> reply(managers.localData()->get(request));
    reply->setReadBufferSize(65536);
    QTimer connectionTimeout;
    connectionTimeout.setSingleShot(true);
    QObject::connect(&connectionTimeout, &QTimer::timeout, reply.get(), &QNetworkReply::abort);
    QObject::connect(reply.get(), &QNetworkReply::requestSent, &connectionTimeout, &QTimer::stop);
    connectionTimeout.start(8000);
    QEventLoop loop;
    QTimer poll;
    QObject::connect(&poll, &QTimer::timeout, &loop, &QEventLoop::quit);
    QObject::connect(reply.get(), &QNetworkReply::readyRead, &loop, &QEventLoop::quit);
    QObject::connect(reply.get(), &QNetworkReply::finished, &loop, &QEventLoop::quit);
    poll.start(100);
    bool started = false;
    while (true) {
        wait();
        if (!reply->bytesAvailable() && !reply->isFinished()) {
            loop.exec();
            continue;
        }
        if (!started) {
            connectionTimeout.stop();
            int status = reply->attribute(QNetworkRequest::HttpStatusCodeAttribute).toInt();
            if (!status)
                break;
            if (status == 408 || status == 425 || status == 429 || status >= 500)
                throw Temporary(QString("HTTP %1").arg(status),
                                retryAfter(reply->rawHeader("Retry-After")));
            if (status >= 300 && status < 400)
                throw Error("Unexpected redirect. Check the wiki or file URL.");
            headers(*reply);
            if (status >= 400)
                throw Error(QString("HTTP %1").arg(status));
            started = true;
        }
        auto chunk = reply->read(32768);
        if (chunk.isEmpty())
            break;
        consume(chunk);
    }
    if (reply->error() == QNetworkReply::SslHandshakeFailedError)
        throw Error(reply->errorString());
    if (!started || reply->error() != QNetworkReply::NoError)
        throw Temporary(reply->errorString());
}

void Network::retry(const QString &label, const std::function<void()> &operation) {
    for (int attempt = 0;; ++attempt) {
        wait();
        try {
            operation();
            return;
        } catch (const Temporary &e) {
            auto delay = std::max(e.delay, std::min(120., 5. * (1 << std::min(attempt, 5)))) +
                         QRandomGenerator::global()->generateDouble();
            {
                std::lock_guard guard(mutex);
                pauseUntil = std::max(pauseUntil, now() + delay);
            }
            if (attempt == opt.retries)
                throw;
            auto detail = QString("%1 · retry %2/%3 in %4s")
                              .arg(QString::fromUtf8(e.what()))
                              .arg(attempt + 1)
                              .arg(opt.retries)
                              .arg(delay, 0, 'f', 1);
            report("retry", {{"name", label}, {"detail", detail}});
            wait(delay);
        }
    }
}

QJsonObject Network::query(const QString &host, const QJsonObject &params) {
    QJsonObject data;
    QUrl url("https://" + host + "/w/api.php");
    QString query = "action=query&format=json&formatversion=2&maxlag=5&uselang=en";
    for (auto it = params.begin(); it != params.end(); ++it)
        query += "&" + QUrl::toPercentEncoding(it.key()) + "=" +
                 QUrl::toPercentEncoding(it.value().toVariant().toString());
    url.setQuery(query, QUrl::StrictMode);
    retry(host, [&] {
        wait(apiNext - now());
        auto start = now();
        QByteArray body;
        double delay = 0;
        get(
            QNetworkRequest(url),
            [&](const QNetworkReply &reply) { delay = retryAfter(reply.rawHeader("Retry-After")); },
            [&](const QByteArray &chunk) { body.append(chunk); });
        apiNext = now() + (now() - start > 1 ? 5 : 0.32);
        auto doc = QJsonDocument::fromJson(body);
        if (!doc.isObject())
            throw Temporary("Invalid JSON response from " + host);
        data = doc.object();
        if (data.contains("error")) {
            auto error = data["error"].toObject();
            auto code = error["code"].toString();
            auto info = error["info"].toString("Wikimedia API error");
            if (code == "maxlag" || code == "ratelimited" || code == "readonly" ||
                code.startsWith("internal_api_error"))
                throw Temporary(info, delay);
            throw Error(info);
        }
    });
    return data;
}
} // namespace komunejo
