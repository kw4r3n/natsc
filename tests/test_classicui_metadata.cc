// SPDX-License-Identifier: MIT
#include <fcitx/addonmanager.h>
#include <fcitx-utils/semver.h>
#include <algorithm>
#include <cassert>
#include <string>

int main(int argc, char **argv) {
    assert(argc == 5);
    fcitx::AddonManager manager;
    manager.load({}, {"all"});
    const auto *info = manager.addonInfo("classicui");
    assert(info);
    assert(info->version() == fcitx::SemanticVersion::parse(argv[1]).value());
    assert(info->library() == argv[2]);
    assert(info->onDemand() == (std::string(argv[3]) == "true"));
    assert(std::ranges::find(info->optionalDependencies(), std::string(argv[4])) != info->optionalDependencies().end());
}
