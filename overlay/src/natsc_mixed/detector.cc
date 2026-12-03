// Natsc mixed Japanese/English input: decides where English starts and ends
// inside romaji typing. MIT licensed.
#include "natsc_mixed/detector.h"

#include <string>

namespace natsc::mixed {
namespace {

bool IsWordChar(char c) {
  return IsAsciiLetter(c) || (c >= '0' && c <= '9');
}

bool LearnedEnglish(const LearningStore& learning, std::string_view word) {
  const auto learned = learning.Lookup(word);
  return learned && *learned == LearnedLang::kEnglish;
}

bool KnownEnglish(const EnglishLexicon& lexicon, const LearningStore& learning,
                  std::string_view word) {
  return lexicon.IsExactWord(word) || LearnedEnglish(learning, word);
}

}  // namespace

bool IsEnglishContext(std::string_view text) {
  size_t end = text.size();
  size_t spaces = 0;
  while (end > 0 && text[end - 1] == ' ') {
    --end;
    ++spaces;
  }
  return spaces > 0 && end > 0 && IsWordChar(text[end - 1]);
}

JapaneseDecision AnalyzeJapaneseTail(std::string_view raw, const EnglishLexicon& lexicon,
                                     const LearningStore& learning) {
  JapaneseDecision stay;
  if (raw.empty()) return stay;
  if (const auto learned = learning.Lookup(raw)) {
    if (*learned == LearnedLang::kJapanese) return stay;
    return {JapaneseAction::kFlipAllToEnglish, 0, 0};
  }
  if (IsAsciiUpper(raw[0])) return {JapaneseAction::kFlipAllToEnglish, 0, 0};
  for (size_t i = 1; i < raw.size(); ++i) {
    if (IsAsciiUpper(raw[i])) return {JapaneseAction::kSplitJpEn, i, 0};
  }
  const std::string lower = ToLowerAscii(raw);
  const RomajiParse parse = ParseStandardRomaji(lower);
  if (parse.valid_prefix) {
    for (size_t boundary : parse.mora_boundaries) {
      if (boundary > 0 && boundary < lower.size() &&
          LearnedEnglish(learning, std::string_view(lower).substr(boundary))) {
        return {JapaneseAction::kSplitJpEn, boundary, 0};
      }
    }
    return stay;
  }
  // The text can no longer be romaji. Work out where the English part starts.
  const std::vector<size_t>& boundaries = parse.mora_boundaries;
  // Pass A: an English word (or the start of one) runs to the end.
  for (size_t boundary : boundaries) {
    const std::string_view suffix = std::string_view(lower).substr(boundary);
    const size_t minimum = boundary == 0 ? 2 : 3;
    if (suffix.size() >= minimum &&
        (lexicon.HasPrefix(suffix) || lexicon.IsExactWord(suffix) ||
         LearnedEnglish(learning, suffix))) {
      if (boundary == 0) return {JapaneseAction::kFlipAllToEnglish, 0, 0};
      return {JapaneseAction::kSplitJpEn, boundary, 0};
    }
  }
  // Pass B: a complete English word followed by the start of Japanese.
  for (size_t boundary : boundaries) {
    for (size_t end = lower.size() - 1; end >= boundary + 2; --end) {
      const std::string_view word = std::string_view(lower).substr(boundary, end - boundary);
      const std::string_view tail = std::string_view(lower).substr(end);
      if (KnownEnglish(lexicon, learning, word) && ParseStandardRomaji(tail).valid_prefix) {
        return {JapaneseAction::kSplitJpEnJp, boundary, end};
      }
    }
  }
  // Pass C: unknown word. Keep the Japanese that was valid so far.
  size_t last = 0;
  for (size_t boundary : boundaries) {
    if (boundary < lower.size()) last = boundary;
  }
  if (last > 0 && lower.size() - last >= 2) return {JapaneseAction::kSplitJpEn, last, 0};
  return {JapaneseAction::kFlipAllToEnglish, 0, 0};
}

EnglishDecision AnalyzeEnglishTail(std::string_view raw, bool /*in_english_context*/,
                                   const EnglishLexicon& lexicon,
                                   const LearningStore& learning) {
  EnglishDecision stay;
  if (raw.empty()) return stay;
  if (const auto learned = learning.Lookup(raw)) {
    if (*learned == LearnedLang::kEnglish) return stay;
    return {EnglishAction::kFlipAllToJapanese, 0};
  }
  for (size_t i = 0; i < raw.size(); ++i) {
    if (!IsAsciiLetter(raw[i])) return stay;
    if (i > 0 && IsAsciiUpper(raw[i])) return stay;
  }
  const std::string lower = ToLowerAscii(raw);
  if (lexicon.HasPrefix(lower) || lexicon.IsExactWord(lower)) return stay;
  for (size_t split = raw.size() >= 3 ? raw.size() - 2 : 0; split >= 2; --split) {
    const std::string_view word = std::string_view(lower).substr(0, split);
    const std::string_view rest = std::string_view(lower).substr(split);
    if (KnownEnglish(lexicon, learning, word) && ParseStandardRomaji(rest).complete) {
      return {EnglishAction::kSplitEnJp, split};
    }
  }
  if (!HasUpperAscii(raw) && raw.size() >= 3 && ParseStandardRomaji(lower).complete) {
    return {EnglishAction::kFlipAllToJapanese, 0};
  }
  return stay;
}

bool ShouldFlipJapaneseToEnglishOnBoundary(std::string_view raw, bool in_english_context,
                                           const EnglishLexicon& lexicon,
                                           const LearningStore& learning) {
  if (raw.empty()) return false;
  if (const auto learned = learning.Lookup(raw)) return *learned == LearnedLang::kEnglish;
  if (HasUpperAscii(raw)) return true;
  const std::string lower = ToLowerAscii(raw);
  const RomajiParse parse = ParseStandardRomaji(lower);
  if (!parse.complete) {
    if (lexicon.IsExactWord(lower)) return true;
    if (lower.size() >= 2 && !parse.valid_prefix) return true;
  }
  return in_english_context && lexicon.IsExactWord(lower);
}

}  // namespace natsc::mixed
