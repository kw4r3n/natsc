#include "zenz_scorer/jinen_prompt.h"

#include <utf8proc.h>

#include <cstdlib>
#include <limits>
#include <memory>

namespace mozc::zenz_scorer {
namespace {

constexpr std::string_view kLeftContextTag = "\uee02";
constexpr std::string_view kInputTag = "\uee00";

std::optional<std::string> TrimNormalizedPrompt(std::string normalized, size_t max_bytes) {
  if (normalized.size() <= max_bytes) {
    return normalized;
  }
  if (!std::string_view(normalized).starts_with(kLeftContextTag)) {
    return std::nullopt;
  }
  const size_t input_pos = normalized.find(kInputTag, kLeftContextTag.size());
  if (input_pos == std::string::npos) {
    return std::nullopt;
  }
  const size_t tail_len = normalized.size() - input_pos;
  if (tail_len > max_bytes) {
    return std::nullopt;
  }
  if (kLeftContextTag.size() + tail_len >= max_bytes) {
    return normalized.substr(input_pos);
  }
  const size_t max_context_bytes = max_bytes - kLeftContextTag.size() - tail_len;
  const size_t context_len = input_pos - kLeftContextTag.size();
  size_t start = kLeftContextTag.size() + (context_len - max_context_bytes);
  while (start < input_pos && (static_cast<unsigned char>(normalized[start]) & 0xC0) == 0x80) {
    ++start;
  }
  if (start >= input_pos) {
    return normalized.substr(input_pos);
  }
  std::string trimmed;
  trimmed.reserve(kLeftContextTag.size() + (normalized.size() - start));
  trimmed.append(kLeftContextTag);
  trimmed.append(normalized.data() + start, normalized.size() - start);
  return trimmed;
}

}  // namespace

std::optional<std::string> NormalizeJinenPrompt(std::string_view prompt, size_t max_bytes) {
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
  return TrimNormalizedPrompt(
      std::string(reinterpret_cast<const char*>(buffer.get()), static_cast<size_t>(size)),
      max_bytes);
}

}  // namespace mozc::zenz_scorer
