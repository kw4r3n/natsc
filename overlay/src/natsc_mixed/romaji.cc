// Natsc mixed Japanese/English input: romaji validity checks. MIT licensed.
#include "natsc_mixed/romaji.h"

#include <initializer_list>
#include <set>
#include <string>

namespace natsc::mixed {
namespace {

bool IsVowel(char c) {
  return c == 'a' || c == 'i' || c == 'u' || c == 'e' || c == 'o';
}

struct Tables {
  std::set<std::string> full;
  std::set<std::string> prefixes;  // proper prefixes of full entries
  Tables() {
    const std::string vowels = "aiueo";
    for (char v : vowels) full.insert(std::string(1, v));
    for (char c : std::string("kstnhmrgzdbpfj")) {
      for (char v : vowels) {
        full.insert(std::string{c, v});
        full.insert(std::string{c, 'y', v});
      }
    }
    for (const char* m : {"ya", "yu", "yo", "wa", "wi", "we", "wo", "vu", "cya",
                          "cyu", "cyo", "cyi", "cye", "twu", "dwu", "xn",
                          "ltu", "ltsu", "lya", "lyu", "lyo", "lwa",
                          "xtu", "xtsu", "xya", "xyu", "xyo", "xwa", "xyi", "xye",
                          "xka", "xke"}) {
      full.insert(m);
    }
    for (const char* digraph : {"sh", "ch", "ts", "dh"}) {
      for (char v : vowels) full.insert(std::string(digraph) + v);
    }
    for (char v : vowels) full.insert(std::string{'x', v});
    for (const std::string& mora : full) {
      for (size_t length = 1; length < mora.size(); ++length) {
        prefixes.insert(mora.substr(0, length));
      }
    }
    // "n" and the apostrophe form are handled in MatchMora.
    prefixes.insert("ny");
  }
};

const Tables& GetTables() {
  static const Tables tables;
  return tables;
}

bool CanDouble(char c) {
  for (char candidate : std::string("kstphgzdbfjmrwc")) {
    if (candidate == c) return true;
  }
  return false;
}

bool InList(std::string_view value, std::initializer_list<const char*> candidates) {
  for (const char* candidate : candidates) {
    if (value == candidate) return true;
  }
  return false;
}

// Allow l-prefixed small vowels (la/li/lu/le/lo) only after Japanese moras
// that precede them in katakana loanwords, keeping English l-vowel words intact.
bool IsSmallLVowelAfter(std::string_view mora, std::string_view prev_mora) {
  if (mora.size() != 2 || mora[0] != 'l' || prev_mora.empty()) return false;
  if (prev_mora.size() >= 3 && prev_mora[0] == prev_mora[1]) {
    prev_mora.remove_prefix(1);
  }
  switch (mora[1]) {
    case 'a':
      return InList(prev_mora, {"u", "fu", "hu", "tu", "tsu", "ku", "vu"});
    case 'i':
      return InList(prev_mora,
                    {"te", "de", "u", "fu", "hu", "su", "zu", "tu", "tsu", "ku", "gu", "vu"});
    case 'u':
      return InList(prev_mora, {"to", "do"});
    case 'e':
      return InList(prev_mora, {"u", "fu", "hu", "si", "shi", "zi", "ji", "ti", "chi", "tu",
                                "tsu", "i", "ku", "gu", "vu"});
    case 'o':
      return InList(prev_mora, {"u", "fu", "hu", "tu", "tsu", "ku", "gu", "vu"});
    default:
      return false;
  }
}

enum class Kind { kInvalid, kPrefix, kFull };
struct Match {
  Kind kind = Kind::kInvalid;
  size_t length = 0;
};

Match MatchMora(std::string_view rest, std::string_view prev_mora) {
  const Tables& tables = GetTables();
  if (IsJapanesePassthroughChar(rest[0])) return {Kind::kFull, 1};
  if (rest[0] == 'n') {
    if (rest.size() == 1) return {Kind::kFull, 1};
    const char next = rest[1];
    if (next == 'n' || next == '\'' || IsVowel(next)) return {Kind::kFull, 2};
    if (next == 'y') {
      if (rest.size() == 2) return {Kind::kPrefix, 0};
      return IsVowel(rest[2]) ? Match{Kind::kFull, 3} : Match{};
    }
    return {Kind::kFull, 1};
  }
  if (rest.size() >= 2 && rest[0] == rest[1] && CanDouble(rest[0])) {
    if (rest.size() >= 3 && rest[2] == rest[0]) return {};
    const Match inner = MatchMora(rest.substr(1), "");
    if (inner.kind == Kind::kFull) return {Kind::kFull, inner.length + 1};
    return inner.kind == Kind::kPrefix ? Match{Kind::kPrefix, 0} : Match{};
  }
  if (rest.size() >= 2 && IsSmallLVowelAfter(rest.substr(0, 2), prev_mora)) {
    return {Kind::kFull, 2};
  }
  for (size_t length = 4; length >= 1; --length) {
    if (length <= rest.size() &&
        tables.full.count(std::string(rest.substr(0, length))) > 0) {
      return {Kind::kFull, length};
    }
  }
  if (tables.prefixes.count(std::string(rest)) > 0) return {Kind::kPrefix, 0};
  return {};
}

}  // namespace

std::string ToLowerAscii(std::string_view text) {
  std::string result(text);
  for (char& c : result) {
    if (c >= 'A' && c <= 'Z') c = static_cast<char>(c - 'A' + 'a');
  }
  return result;
}

bool IsAsciiUpper(char c) { return c >= 'A' && c <= 'Z'; }

bool IsAsciiLetter(char c) {
  return IsAsciiUpper(c) || (c >= 'a' && c <= 'z');
}

bool HasUpperAscii(std::string_view text) {
  for (char c : text) {
    if (IsAsciiUpper(c)) return true;
  }
  return false;
}

bool IsJapanesePassthroughChar(char c) {
  if (c >= '0' && c <= '9') return true;
  for (char candidate : std::string(",.-!?[]()")) {
    if (candidate == c) return true;
  }
  return false;
}

RomajiParse ParseStandardRomaji(std::string_view text) {
  RomajiParse result;
  result.mora_boundaries.push_back(0);
  size_t position = 0;
  std::string_view prev_mora;
  while (position < text.size()) {
    const Match match = MatchMora(text.substr(position), prev_mora);
    if (match.kind == Kind::kFull) {
      prev_mora = text.substr(position, match.length);
      position += match.length;
      result.mora_boundaries.push_back(position);
    } else if (match.kind == Kind::kPrefix) {
      result.valid_prefix = true;
      return result;
    } else {
      return result;
    }
  }
  result.complete = true;
  result.valid_prefix = true;
  return result;
}

}  // namespace natsc::mixed
