// Natsc mixed Japanese/English input: romaji validity checks. MIT licensed.
#include "natsc_mixed/romaji.h"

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
                          "cyu", "cyo", "ltu", "ltsu", "lya", "lyu", "lyo",
                          "lwa", "xtu", "xtsu", "xya", "xyu", "xyo", "xwa"}) {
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

enum class Kind { kInvalid, kPrefix, kFull };
struct Match {
  Kind kind = Kind::kInvalid;
  size_t length = 0;
};

Match MatchMora(std::string_view rest) {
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
    const Match inner = MatchMora(rest.substr(1));
    if (inner.kind == Kind::kFull) return {Kind::kFull, inner.length + 1};
    return inner.kind == Kind::kPrefix ? Match{Kind::kPrefix, 0} : Match{};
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
  while (position < text.size()) {
    const Match match = MatchMora(text.substr(position));
    if (match.kind == Kind::kFull) {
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
