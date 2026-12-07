// Natsc mixed Japanese/English input: words the user fixed with F10 / F6.
// MIT licensed.
#include "natsc_mixed/learning_store.h"

#include <fcntl.h>
#include <sys/stat.h>
#include <unistd.h>

#include <cerrno>
#include <cstdio>
#include <cstdlib>
#include <fstream>
#include <sstream>
#include <system_error>
#include <utility>

namespace natsc::mixed {

LearningStore::LearningStore(std::filesystem::path file_path) : path_(std::move(file_path)) {}

std::string LearningStore::NormalizeWord(std::string_view raw) {
  size_t begin = 0;
  size_t end = raw.size();
  while (begin < end && raw[begin] == ' ') ++begin;
  while (end > begin && raw[end - 1] == ' ') --end;
  std::string word(raw.substr(begin, end - begin));
  if (word.empty() || word.size() > 64) return {};
  bool has_letter = false;
  for (char& c : word) {
    if (c >= 'A' && c <= 'Z') c = static_cast<char>(c - 'A' + 'a');
    if (c >= 'a' && c <= 'z') {
      has_letter = true;
    } else if (!((c >= '0' && c <= '9') || c == '\'' || c == '-')) {
      return {};
    }
  }
  return has_letter ? word : std::string();
}

bool LearningStore::Load() {
  std::error_code error;
  const auto status = std::filesystem::symlink_status(path_, error);
  if (error) {
    if (error == std::errc::no_such_file_or_directory) {
      words_.clear();
      return true;
    }
    return false;
  }
  if (std::filesystem::is_symlink(status)) return false;
  if (!std::filesystem::exists(status)) {
    words_.clear();
    return true;
  }
  std::ifstream input(path_);
  if (!input) return false;
  words_.clear();
  std::string line;
  while (std::getline(input, line)) {
    const size_t tab = line.find('\t');
    if (tab == std::string::npos) continue;
    const std::string word = line.substr(0, tab);
    const std::string lang = line.substr(tab + 1);
    if (word.empty() || NormalizeWord(word) != word) continue;
    if (lang == "EN") {
      words_[word] = LearnedLang::kEnglish;
    } else if (lang == "JA") {
      words_[word] = LearnedLang::kJapanese;
    }
  }
  return true;
}

std::optional<LearnedLang> LearningStore::Lookup(std::string_view raw_word) const {
  const std::string word = NormalizeWord(raw_word);
  if (word.empty()) return std::nullopt;
  const auto it = words_.find(word);
  if (it == words_.end()) return std::nullopt;
  return it->second;
}

bool LearningStore::Record(std::string_view raw_word, LearnedLang lang) {
  const std::string word = NormalizeWord(raw_word);
  if (word.empty()) return false;
  const auto previous = words_.find(word);
  const std::optional<LearnedLang> old =
      previous == words_.end() ? std::nullopt : std::optional<LearnedLang>(previous->second);
  words_[word] = lang;
  if (Save()) return true;
  if (old) {
    words_[word] = *old;
  } else {
    words_.erase(word);
  }
  return false;
}

bool LearningStore::Remove(std::string_view raw_word) {
  const std::string word = NormalizeWord(raw_word);
  const auto it = words_.find(word);
  if (it == words_.end()) return false;
  const auto old = *it;
  words_.erase(it);
  if (Save()) return true;
  words_.insert(old);
  return false;
}

bool LearningStore::Clear() {
  auto old = std::move(words_);
  words_.clear();
  if (Save()) return true;
  words_ = std::move(old);
  return false;
}

bool LearningStore::Save() const {
  std::error_code error;
  if (std::filesystem::is_symlink(std::filesystem::symlink_status(path_, error))) return false;
  const auto parent = path_.parent_path();
  if (!parent.empty()) {
    std::filesystem::create_directories(parent, error);
    if (error) return false;
  }
  std::string temporary = (parent.empty() ? std::filesystem::path(".") : parent).string() +
                          "/.mixed_learning.XXXXXX";
  const int descriptor = mkstemp(temporary.data());
  if (descriptor < 0) return false;
  bool ok = fchmod(descriptor, 0600) == 0;
  std::ostringstream content;
  for (const auto& [word, lang] : words_) {
    content << word << '\t' << (lang == LearnedLang::kEnglish ? "EN" : "JA") << '\n';
  }
  const std::string data = content.str();
  size_t written = 0;
  while (ok && written < data.size()) {
    const ssize_t count = write(descriptor, data.data() + written, data.size() - written);
    if (count < 0) {
      if (errno == EINTR) continue;
      ok = false;
    } else if (count == 0) {
      ok = false;
    } else {
      written += static_cast<size_t>(count);
    }
  }
  while (ok && fsync(descriptor) != 0) {
    if (errno == EINTR) continue;
    ok = false;
  }
  ok = (close(descriptor) == 0) && ok;
  if (ok) {
    std::filesystem::rename(temporary, path_, error);
    ok = !error;
  }
  if (!ok) std::remove(temporary.c_str());
  return ok;
}

}  // namespace natsc::mixed
