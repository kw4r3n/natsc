// Natsc mixed Japanese/English input: words the user fixed with F10 / F6.
// MIT licensed.
#ifndef NATSC_MIXED_LEARNING_STORE_H_
#define NATSC_MIXED_LEARNING_STORE_H_

#include <cstddef>
#include <filesystem>
#include <map>
#include <optional>
#include <string>
#include <string_view>

namespace natsc::mixed {

enum class LearnedLang { kEnglish, kJapanese };

class LearningStore {
 public:
  explicit LearningStore(std::filesystem::path file_path);

  // Lower-cases, trims and validates a word. Empty when it cannot be stored.
  static std::string NormalizeWord(std::string_view raw);

  // Reads the file, skipping bad lines. A missing file is fine; a symlink is
  // refused.
  bool Load();
  std::optional<LearnedLang> Lookup(std::string_view raw_word) const;
  bool Record(std::string_view raw_word, LearnedLang lang);
  bool Remove(std::string_view raw_word);
  bool Clear();
  size_t Size() const { return words_.size(); }

 private:
  bool Save() const;

  std::filesystem::path path_;
  std::map<std::string, LearnedLang, std::less<>> words_;
};

}  // namespace natsc::mixed

#endif  // NATSC_MIXED_LEARNING_STORE_H_
