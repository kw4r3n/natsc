#ifndef MOZC_ZENZ_SCORER_JINEN_PROMPT_H_
#define MOZC_ZENZ_SCORER_JINEN_PROMPT_H_

#include <optional>
#include <string>
#include <string_view>

namespace mozc::zenz_scorer {

// Normalizes the inference copy; application text keeps its original spelling.
[[nodiscard]] std::optional<std::string> NormalizeJinenPrompt(std::string_view prompt);

}  // namespace mozc::zenz_scorer

#endif  // MOZC_ZENZ_SCORER_JINEN_PROMPT_H_
