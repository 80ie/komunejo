#pragma once
#include "model.h"
#include <atomic>
#include <functional>

class QNetworkAccessManager;

namespace komunejo {
using EventHandler = std::function<void(const QJsonObject &)>;
using ManagerFactory = std::function<QNetworkAccessManager *()>;

QJsonObject run(const QList<Source> &sources, const Options &options, const EventHandler &callback,
                std::atomic_bool &stop, const ManagerFactory &factory = {});
} // namespace komunejo
