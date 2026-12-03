// Natsc mixed Japanese/English input: English word list. MIT licensed.
#include "natsc_mixed/lexicon.h"

#include <sqlite3.h>

#include <algorithm>
#include <cstdlib>
#include <memory>
#include <string>
#include <vector>

namespace natsc::mixed {
namespace {

// Very short database entries are mostly noise ("ct", "st", "pm").
constexpr int kMinShortWordCount = 300;
constexpr int kBuiltinFrequency = 100;

const std::vector<std::string>& Builtin() {
  static const std::vector<std::string> words = [] {
    std::vector<std::string> list = {
        "git", "npm", "pnpm", "yarn", "google", "github", "gitlab", "meeting",
        "install", "search", "history", "react", "tokyo", "sushi", "ramen",
        "linux", "wayland", "fcitx", "mozc", "natsc", "docker", "cmake",
        "bazel", "ninja", "python", "rust", "code", "file", "line", "want",
        "park", "love", "to", "go", "the", "is", "are", "have", "with", "from",
        "this", "that", "for", "and", "not", "but", "you", "i", "in", "on", "of",
        "at", "by", "as", "it", "we", "he", "she", "they", "my", "your", "our",
        "ssh", "vim", "nvim", "curl", "grep", "awk", "sed", "gcc", "clang",
        "json", "yaml", "toml", "html", "css", "sql", "api", "cli", "gui",
        "cpu", "gpu", "http", "https", "url", "vscode", "claude", "gemini",
        "codex", "copilot", "cachyos", "arch", "ubuntu", "fedora", "kde", "qt",
        "qml", "app", "web", "bug", "fix", "log", "doc", "dev", "env", "src",
        "lib", "bin", "opt", "tmp", "usr", "etc", "diff", "repo", "commit",
        "branch", "merge", "build", "test", "update", "delete", "select",
        "insert", "return", "import", "export", "class", "struct", "const",
        "async", "await", "true", "false", "null", "hello", "world", "make",
        "kubectl", "android", "windows", "macos", "chrome", "firefox",
        "slack", "discord", "zoom", "email", "server", "client", "debug"};
    std::sort(list.begin(), list.end());
    list.erase(std::unique(list.begin(), list.end()), list.end());
    return list;
  }();
  return words;
}

bool BuiltinHas(std::string_view word) {
  const auto& words = Builtin();
  return std::binary_search(words.begin(), words.end(), word,
                            [](std::string_view a, std::string_view b) { return a < b; });
}

bool BuiltinHasPrefix(std::string_view prefix) {
  const auto& words = Builtin();
  const auto it = std::lower_bound(words.begin(), words.end(), prefix,
                                   [](std::string_view a, std::string_view b) { return a < b; });
  return it != words.end() && std::string_view(*it).substr(0, prefix.size()) == prefix;
}

bool Absolute(const char* value) {
  return value != nullptr && value[0] == '/';
}

}  // namespace

EnglishLexicon::EnglishLexicon() {
  std::vector<std::filesystem::path> candidates;
  const char* data_home = std::getenv("XDG_DATA_HOME");
  const char* home = std::getenv("HOME");
  if (Absolute(data_home)) {
    candidates.push_back(std::filesystem::path(data_home) / "fcitx5/natsc-latin/en.sqlite3");
  }
  if (Absolute(home)) {
    candidates.push_back(std::filesystem::path(home) / ".local/share/fcitx5/natsc-latin/en.sqlite3");
  }
  candidates.push_back("/usr/share/fcitx5/natsc-latin/en.sqlite3");
  for (const auto& candidate : candidates) {
    std::error_code error;
    if (std::filesystem::is_regular_file(candidate, error)) {
      Open(candidate);
      if (database_ != nullptr) return;
    }
  }
}

EnglishLexicon::EnglishLexicon(const std::filesystem::path& sqlite_path) {
  if (!sqlite_path.empty()) Open(sqlite_path);
}

EnglishLexicon::~EnglishLexicon() { sqlite3_close(database_); }

void EnglishLexicon::Open(const std::filesystem::path& path) {
  sqlite3* opened = nullptr;
  if (sqlite3_open_v2(path.c_str(), &opened, SQLITE_OPEN_READONLY | SQLITE_OPEN_NOMUTEX,
                      nullptr) != SQLITE_OK) {
    sqlite3_close(opened);
    return;
  }
  sqlite3_busy_timeout(opened, 5);
  sqlite3_stmt* raw = nullptr;
  const bool ok =
      sqlite3_prepare_v2(opened, "SELECT count FROM words LIMIT 1", -1, &raw, nullptr) == SQLITE_OK;
  sqlite3_finalize(raw);
  if (!ok) {
    sqlite3_close(opened);
    return;
  }
  database_ = opened;
}

int EnglishLexicon::WordFrequency(std::string_view word) const {
  if (word.empty() || word.size() > 64) return 0;
  int best = BuiltinHas(word) ? kBuiltinFrequency : 0;
  if (database_ == nullptr) return best;
  sqlite3_stmt* raw = nullptr;
  if (sqlite3_prepare_v2(database_, "SELECT count FROM words WHERE word=?", -1, &raw, nullptr) !=
      SQLITE_OK) {
    return best;
  }
  std::unique_ptr<sqlite3_stmt, decltype(&sqlite3_finalize)> statement(raw, sqlite3_finalize);
  sqlite3_bind_text(raw, 1, word.data(), static_cast<int>(word.size()), SQLITE_TRANSIENT);
  if (sqlite3_step(raw) == SQLITE_ROW) {
    const int count = sqlite3_column_int(raw, 0);
    if (word.size() > 2 || count >= kMinShortWordCount) best = std::max(best, count);
  }
  return best;
}

bool EnglishLexicon::IsExactWord(std::string_view word) const {
  return WordFrequency(word) > 0;
}

bool EnglishLexicon::HasPrefix(std::string_view prefix) const {
  if (prefix.empty() || prefix.size() > 64) return false;
  if (BuiltinHasPrefix(prefix)) return true;
  if (database_ == nullptr) return false;
  sqlite3_stmt* raw = nullptr;
  if (sqlite3_prepare_v2(database_,
                         "SELECT 1 FROM words WHERE word>=? AND word<? LIMIT 1", -1, &raw,
                         nullptr) != SQLITE_OK) {
    return false;
  }
  std::unique_ptr<sqlite3_stmt, decltype(&sqlite3_finalize)> statement(raw, sqlite3_finalize);
  const std::string upper = std::string(prefix) + "\xF4\x8F\xBF\xBF";
  sqlite3_bind_text(raw, 1, prefix.data(), static_cast<int>(prefix.size()), SQLITE_TRANSIENT);
  sqlite3_bind_text(raw, 2, upper.data(), static_cast<int>(upper.size()), SQLITE_TRANSIENT);
  return sqlite3_step(raw) == SQLITE_ROW;
}

}  // namespace natsc::mixed
