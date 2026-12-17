#pragma once
#include "engine.h"
#include <QTextStream>

namespace komunejo {
using Launch = std::function<int(const QList<Source> &, const Options &)>;
int command(const QStringList &args, QTextStream &out, QTextStream &err, const Launch &launch = {},
            const ManagerFactory &factory = {});
} // namespace komunejo
