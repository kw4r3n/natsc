#ifndef NATSC_PROFILE_PROFILE_H_
#define NATSC_PROFILE_PROFILE_H_

#include <fcntl.h>
#include <sys/stat.h>
#include <unistd.h>

#include <cerrno>
#include <cstdlib>
#include <cstring>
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
  std::error_code ec;
  fs::create_directories(root, ec);
  if (ec) return fail(ec.message());
  const auto profile = root / "natsc";
  if (::mkdir(profile.c_str(), 0700) != 0 && errno != EEXIST) {
    return fail(std::strerror(errno));
  }
  const int fd =
      ::open(profile.c_str(), O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
  if (fd < 0) {
    if (errno == ELOOP) return fail("Refusing a symlink profile directory.");
    return fail(std::strerror(errno));
  }
  struct FdCloser {
    int fd;
    ~FdCloser() { ::close(fd); }
  } closer{fd};
  struct stat st;
  if (::fstat(fd, &st) != 0) return fail(std::strerror(errno));
  if (!S_ISDIR(st.st_mode)) return fail("Profile path is not a directory.");
  if (::fchmod(fd, 0700) != 0) return fail(std::strerror(errno));
  mozc::SystemUtil::SetUserProfileDirectory(profile.string());
  return profile;
}

}  // namespace natsc

#endif  // NATSC_PROFILE_PROFILE_H_
