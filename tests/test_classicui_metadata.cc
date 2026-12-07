// SPDX-License-Identifier: MIT
#include <fcitx/addonmanager.h>
#include <fcitx-utils/semver.h>
#include <algorithm>
#include <cstdio>
#include <cstdlib>
#include <string>

namespace {
void Check(bool ok, const char *expr, int line) {
    if (!ok) {
        std::fprintf(stderr, "Check failed at %s:%d: %s\n", __FILE__, line, expr);
        std::abort();
    }
}
#define CHECK(expr) Check(static_cast<bool>(expr), #expr, __LINE__)
}

int main(int argc, char **argv) {
    CHECK(argc == 5);
    fcitx::AddonManager manager;
    manager.load({}, {"all"});
    const auto *info = manager.addonInfo("classicui");
    CHECK(info);
    CHECK(info->version() == fcitx::SemanticVersion::parse(argv[1]).value());
    CHECK(info->library() == argv[2]);
    CHECK(info->onDemand() == (std::string(argv[3]) == "true"));
    CHECK(std::ranges::find(info->optionalDependencies(), std::string(argv[4])) != info->optionalDependencies().end());
}
