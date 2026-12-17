#pragma once
#include "network.h"

namespace komunejo {
void discover(Network &net, const QList<Source> &sources,
              const std::function<void(const Image &)> &found);
} // namespace komunejo
