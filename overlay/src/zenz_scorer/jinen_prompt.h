#ifndef MOZC_ZENZ_SCORER_JINEN_PROMPT_H_
#define MOZC_ZENZ_SCORER_JINEN_PROMPT_H_

#include <cstddef>
#include <optional>
#include <string>
#include <string_view>

namespace mozc::zenz_scorer {

inline constexpr size_t kMaxJinenPromptBytes = 8192;

// Normalizes the inference copy; application text keeps its original spelling.
[[nodiscard]] std::optional<std::string> NormalizeJinenPrompt(
    std::string_view prompt, size_t max_bytes = kMaxJinenPromptBytes);

}  // namespace mozc::zenz_scorer

#endif  // MOZC_ZENZ_SCORER_JINEN_PROMPT_H_
