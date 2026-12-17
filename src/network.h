#pragma once
#include "engine.h"
#include <QElapsedTimer>
#include <QNetworkAccessManager>
#include <QNetworkReply>
#include <QThreadStorage>
#include <mutex>

namespace komunejo {
struct Cancelled {};
struct Temporary : Error {
    explicit Temporary(const QString &message, double delay = 0) : Error(message), delay(delay) {}
    double delay;
};

double retryAfter(const QByteArray &header);

class Network {
public:
    Network(const Options &options, std::atomic_bool &stop, EventHandler handler,
            ManagerFactory factory);
    ~Network() { managers.setLocalData(nullptr); }
    const Options &opt;
    void report(const QString &event, QJsonObject data = {}) const;
    void wait(double seconds = 0) const;
    void throttle(qint64 count);
    qint64 transferred() const { return bytes; }
    void retry(const QString &label, const std::function<void()> &operation);
    QJsonObject query(const QString &host, const QJsonObject &params);
    void get(QNetworkRequest request, const std::function<void(const QNetworkReply &)> &headers,
             const std::function<void(const QByteArray &)> &consume);

private:
    double now() const { return timer.nsecsElapsed() / 1e9; }
    std::atomic_bool &stop;
    EventHandler handler;
    ManagerFactory factory;
    QThreadStorage<QNetworkAccessManager *> managers;
    QElapsedTimer timer;
    std::mutex mutex;
    double apiNext = 0, mediaNext = 0, pauseUntil = 0, lastReport = -1;
    qint64 bytes = 0;
};
} // namespace komunejo
