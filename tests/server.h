#pragma once
#include "engine.h"
#include <QNetworkAccessManager>
#include <QNetworkProxy>
#include <QEventLoop>
#include <QSemaphore>
#include <QTcpServer>
#include <QTcpSocket>
#include <QThread>
#include <QTimer>
#include <QUrlQuery>
#include <mutex>
#include <memory>

struct Request {
    QUrl url;
    QByteArray headers{};
    bool api() const { return url.path() == "/w/api.php"; }
    QString param(const QString &name) const {
        return QUrlQuery(url).queryItemValue(name, QUrl::FullyDecoded);
    }
};

struct Response {
    QByteArray data;
    int status = 200;
    QByteArray headers{};
    int delay = 0;
};

class LocalManager : public QNetworkAccessManager {
    quint16 port;

public:
    explicit LocalManager(quint16 port) : port(port) { setProxy(QNetworkProxy::NoProxy); }

    QNetworkReply *createRequest(Operation op, const QNetworkRequest &request,
                                 QIODevice *data) override {
        auto local = request;
        auto url = local.url();
        local.setRawHeader("X-Test-Host", url.host().toLatin1());
        url.setScheme("http");
        url.setHost("127.0.0.1");
        url.setPort(port);
        local.setUrl(url);
        return QNetworkAccessManager::createRequest(op, local, data);
    }
};

class Server {
    QSemaphore ready;
    quint16 port = 0;
    std::mutex mutex;
    QList<Request> log;
    std::unique_ptr<QThread> thread;

public:
    explicit Server(std::function<Response(const Request &)> respond) {
        thread.reset(QThread::create([this, respond] {
            QTcpServer server;
            if (!server.listen(QHostAddress::LocalHost))
                qFatal("Cannot start test server");
            port = server.serverPort();
            QObject::connect(&server, &QTcpServer::newConnection, &server, [&] {
                auto socket = server.nextPendingConnection();
                if (!socket)
                    return;
                QObject::connect(socket, &QTcpSocket::disconnected, socket, &QObject::deleteLater);
                QObject::connect(socket, &QTcpSocket::readyRead, socket, [this, socket, respond] {
                    if (!socket->peek(65536).contains("\r\n\r\n"))
                        return;
                    auto raw = socket->readAll();
                    Request req{QUrl::fromEncoded(raw.split(' ').at(1)), raw};
                    {
                        std::lock_guard guard(mutex);
                        log.append(req);
                    }
                    auto res = respond(req);
                    QTimer::singleShot(res.delay, socket, [socket, res] {
                        socket->write("HTTP/1.1 " + QByteArray::number(res.status) +
                                      " Test\r\nConnection: close\r\n" + res.headers + "\r\n" +
                                      res.data);
                        socket->disconnectFromHost();
                    });
                });
            });
            QEventLoop loop;
            QTimer::singleShot(0, &loop, [this] { ready.release(); });
            loop.exec();
        }));
        thread->start();
        ready.acquire();
    }

    ~Server() {
        thread->quit();
        thread->wait();
    }

    QList<Request> requests() {
        std::lock_guard guard(mutex);
        return log;
    }

    komunejo::ManagerFactory factory() const {
        return [port = port] { return new LocalManager(port); };
    }
};
