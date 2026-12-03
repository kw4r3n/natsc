#ifndef NATSC_PROFILE_PROFILE_H_
#define NATSC_PROFILE_PROFILE_H_

#include <cstdlib>
#include <filesystem>
#include <optional>
#include <string>
#include <system_error>

#include "base/system_util.h"

namespace natsc {

inline std::optional<std::filesystem::path> EnsureUserProfileDirectory(
    std::string* error = nullptr) {
  namespace fs = std::filesystem;
  const auto fail = [&](const std::string& message) -> std::optional<fs::path> {
    if (error) *error = message;
    return std::nullopt;
  };
  const char* xdg = std::getenv("XDG_CONFIG_HOME");
  const char* home = std::getenv("HOME");
  fs::path root;
  if (xdg && fs::path(xdg).is_absolute()) {
    root = xdg;
  } else if (home && fs::path(home).is_absolute()) {
    root = fs::path(home) / ".config";
  } else {
    return fail("An absolute XDG_CONFIG_HOME or HOME is required.");
  }
  const auto profile = root / "natsc";
  std::error_code ec;
  if (fs::is_symlink(fs::symlink_status(profile, ec))) {
    return fail("Refusing a symlink profile directory.");
  }
  ec.clear();
  fs::create_directories(profile, ec);
  if (ec) return fail(ec.message());
  fs::permissions(profile, fs::perms::owner_all, fs::perm_options::replace, ec);
  if (ec) return fail(ec.message());
  mozc::SystemUtil::SetUserProfileDirectory(profile.string());
  return profile;
}

}  // namespace natsc

#endif  // NATSC_PROFILE_PROFILE_H_
