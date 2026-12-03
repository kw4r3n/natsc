// Natsc mixed Japanese/English input: romaji validity checks. MIT licensed.
#ifndef NATSC_MIXED_ROMAJI_H_
#define NATSC_MIXED_ROMAJI_H_

#include <cstddef>
#include <string>
#include <string_view>
#include <vector>

namespace natsc::mixed {

struct RomajiParse {
  // The whole string is a sequence of complete moras.
  bool complete = false;
  // The whole string could still become valid romaji by typing more letters.
  bool valid_prefix = false;
  // Byte offsets where a complete mora ends (starts with 0). When parsing
  // stops at an impossible letter, this holds the longest valid part.
  std::vector<size_t> mora_boundaries;
};

std::string ToLowerAscii(std::string_view text);
bool HasUpperAscii(std::string_view text);
bool IsAsciiLetter(char c);
bool IsAsciiUpper(char c);
// Non-letters that Mozc turns into Japanese text while composing hiragana.
bool IsJapanesePassthroughChar(char c);

// `text` must be lower-case ASCII.
RomajiParse ParseStandardRomaji(std::string_view text);

}  // namespace natsc::mixed

#endif  // NATSC_MIXED_ROMAJI_H_
