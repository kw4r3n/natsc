// Natsc mixed Japanese/English input: decides where English starts and ends
// inside romaji typing. MIT licensed.
#ifndef NATSC_MIXED_DETECTOR_H_
#define NATSC_MIXED_DETECTOR_H_

#include <cstddef>
#include <string_view>

#include "natsc_mixed/learning_store.h"
#include "natsc_mixed/lexicon.h"
#include "natsc_mixed/romaji.h"

namespace natsc::mixed {

// True when the text ends with spaces that follow an ASCII word character.
bool IsEnglishContext(std::string_view preceding_text);

enum class JapaneseAction { kStayJapanese, kFlipAllToEnglish, kSplitJpEn, kSplitJpEnJp };

struct JapaneseDecision {
  JapaneseAction action = JapaneseAction::kStayJapanese;
  size_t en_start = 0;
  size_t en_end = 0;
};

// `raw` is the letters typed in the current Japanese segment.
JapaneseDecision AnalyzeJapaneseTail(std::string_view raw, const EnglishLexicon& lexicon,
                                     const LearningStore& learning);

enum class EnglishAction { kStayEnglish, kFlipAllToJapanese, kSplitEnJp };

struct EnglishDecision {
  EnglishAction action = EnglishAction::kStayEnglish;
  size_t jp_start = 0;
};

// `raw` is the characters typed in the current English segment.
EnglishDecision AnalyzeEnglishTail(std::string_view raw, bool in_english_context,
                                   const EnglishLexicon& lexicon,
                                   const LearningStore& learning);

// Space / Enter pressed while composing Japanese: should the segment become
// English instead of being converted?
bool ShouldFlipJapaneseToEnglishOnBoundary(std::string_view raw, bool in_english_context,
                                           const EnglishLexicon& lexicon,
                                           const LearningStore& learning);

}  // namespace natsc::mixed

#endif  // NATSC_MIXED_DETECTOR_H_
