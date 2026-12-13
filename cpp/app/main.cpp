// One executable per engine version; CE_VERSION_TAG selects which (see CMakeLists.txt).
#include "core/uci/engine.hpp"
#include "core/version.hpp"

#ifndef CE_VERSION_TAG
#error "CE_VERSION_TAG must name an engine version, e.g. \"v8.1\""
#endif

static_assert(ce::is_known_version(CE_VERSION_TAG), "unknown CE_VERSION_TAG");

int main(int argc, char** argv) {
    return ce::run_main(*ce::find_version(CE_VERSION_TAG), argc, argv);
}
