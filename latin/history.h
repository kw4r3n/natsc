#ifndef NATSC_LATIN_HISTORY_H_
#define NATSC_LATIN_HISTORY_H_

#include <filesystem>
#include <string>
#include <vector>

struct sqlite3;

namespace natsc::latin {

std::filesystem::path SelectionHistoryPath();

class SelectionHistory final {
 public:
  explicit SelectionHistory(const std::filesystem::path& file);
  ~SelectionHistory();
  SelectionHistory(const SelectionHistory&) = delete;
  SelectionHistory& operator=(const SelectionHistory&) = delete;
  bool available() const { return database_ != nullptr; }
  std::vector<std::string> Candidates(const std::string& language,
                                      const std::vector<std::string>& context,
                                      const std::string& input) const;
  bool Learn(const std::string& language, const std::vector<std::string>& context,
             const std::string& input, const std::string& word);

 private:
  sqlite3* database_ = nullptr;
};

}  // namespace natsc::latin
#endif
