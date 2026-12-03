#include "zenz_scorer/jinen_prompt.h"

#include <utf8proc.h>

#include <cstdlib>
#include <limits>
#include <memory>

namespace mozc::zenz_scorer {

std::optional<std::string> NormalizeJinenPrompt(std::string_view prompt) {
  if (prompt.empty()) {
    return std::string{};
  }
  if (prompt.size() > static_cast<size_t>(std::numeric_limits<utf8proc_ssize_t>::max())) {
    return std::nullopt;
  }
  utf8proc_uint8_t* normalized = nullptr;
  const auto size = utf8proc_map(
      reinterpret_cast<const utf8proc_uint8_t*>(prompt.data()),
      static_cast<utf8proc_ssize_t>(prompt.size()), &normalized,
      static_cast<utf8proc_option_t>(UTF8PROC_STABLE | UTF8PROC_COMPAT | UTF8PROC_COMPOSE));
  // utf8proc's C buffer is owned here and freed before returning a C++ string.
  const std::unique_ptr<utf8proc_uint8_t, decltype(&std::free)> buffer(normalized, &std::free);
  if (size < 0 || !buffer) {
    return std::nullopt;
  }
  return std::string(reinterpret_cast<const char*>(buffer.get()), static_cast<size_t>(size));
}

}  // namespace mozc::zenz_scorer
