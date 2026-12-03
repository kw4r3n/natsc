#ifndef NATSC_LATIN_LEXICAL_H_
#define NATSC_LATIN_LEXICAL_H_

#include <cstddef>
#include <cstdint>
#include <filesystem>
#include <functional>
#include <memory>
#include <optional>
#include <string>
#include <vector>

struct sqlite3;
class Hunspell;

namespace natsc::latin {

struct CaseShape {
  bool starts_upper = false;
  bool all_upper = false;
  size_t codepoints = 0;
};

std::string Normalize(const std::string& text);
std::string NormalizeNfc(const std::string& text);
std::optional<CaseShape> InspectCase(const std::string& text);
std::string CaseMap(const std::string& text, bool title);
std::string NormalizeSuggestionCase(const std::string& word,
                                    const std::function<bool(const std::string&)>& known);
bool IsLetter(uint32_t codepoint);
bool ValidSuggestion(const std::string& text);

class Model final {
 public:
  Model(const std::filesystem::path& file, const std::string& language);
  ~Model();
  Model(const Model&) = delete;
  Model& operator=(const Model&) = delete;
  bool available() const { return database_ != nullptr; }
  std::vector<std::string> Complete(const std::string& prefix) const;
  std::vector<std::string> Predict(const std::vector<std::string>& context,
                                  const std::string& prefix) const;
  std::vector<std::string> Correct(const std::string& word) const;

 private:
  std::vector<std::string> Query(const char* sql,
                                const std::vector<std::string>& parameters) const;
  sqlite3* database_ = nullptr;
  std::unique_ptr<Hunspell> spelling_;
};

}  // namespace natsc::latin
#endif
