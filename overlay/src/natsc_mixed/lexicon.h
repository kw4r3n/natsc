// Natsc mixed Japanese/English input: English word list. MIT licensed.
#ifndef NATSC_MIXED_LEXICON_H_
#define NATSC_MIXED_LEXICON_H_

#include <filesystem>
#include <string>
#include <string_view>

struct sqlite3;
struct sqlite3_stmt;

namespace natsc::mixed {

// Read-only view of Natsc Latin's English word list plus a small built-in list
// of everyday developer words. Without the database only the built-in list
// is used. All arguments must be lower-case ASCII.
class EnglishLexicon {
 public:
  // Looks for en.sqlite3 in the usual Natsc Latin install locations.
  EnglishLexicon();
  // An empty path uses only the built-in list.
  explicit EnglishLexicon(const std::filesystem::path& sqlite_path);
  ~EnglishLexicon();
  EnglishLexicon(const EnglishLexicon&) = delete;
  EnglishLexicon& operator=(const EnglishLexicon&) = delete;

  int WordFrequency(std::string_view lower_word) const;
  bool IsExactWord(std::string_view lower_word) const;
  bool HasPrefix(std::string_view lower_prefix) const;

 private:
  void Open(const std::filesystem::path& path);
  sqlite3* database_ = nullptr;
  sqlite3_stmt* word_stmt_ = nullptr;
  sqlite3_stmt* prefix_stmt_ = nullptr;
};

}  // namespace natsc::mixed

#endif  // NATSC_MIXED_LEXICON_H_
