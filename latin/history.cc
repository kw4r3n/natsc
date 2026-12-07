#include "history.h"
#include "lexical.h"

#include <sqlite3.h>
#include <fcntl.h>
#include <sys/stat.h>
#include <unistd.h>

#include <algorithm>
#include <cerrno>
#include <cstdlib>
#include <memory>

namespace natsc::latin {
namespace {

using Statement = std::unique_ptr<sqlite3_stmt, decltype(&sqlite3_finalize)>;

Statement Prepare(sqlite3* database, const char* sql, const std::vector<std::string>& values) {
  sqlite3_stmt* raw = nullptr;
  if (sqlite3_prepare_v2(database, sql, -1, &raw, nullptr) != SQLITE_OK) return {nullptr, sqlite3_finalize};
  Statement statement(raw, sqlite3_finalize);
  for (size_t index = 0; index < values.size(); ++index) {
    if (sqlite3_bind_text(raw, static_cast<int>(index + 1), values[index].data(),
                          static_cast<int>(values[index].size()), SQLITE_TRANSIENT) != SQLITE_OK) return {nullptr, sqlite3_finalize};
  }
  return statement;
}

int FormatVersion(sqlite3* database) {
  auto query = Prepare(database, "PRAGMA user_version", {});
  return query && sqlite3_step(query.get()) == SQLITE_ROW ? sqlite3_column_int(query.get(), 0) : -1;
}

std::vector<std::string> Key(const std::string& language, const std::vector<std::string>& context,
                             const std::string& input) {
  if (language.empty() || language.size() > 16 || input.size() > 256 || input.find('\0') != std::string::npos) return {};
  const auto prefix = Normalize(input);
  if (!input.empty() && prefix.empty()) return {};
  std::string preceding;
  if (prefix.empty()) {
    if (context.empty()) return {};
    for (size_t index = context.size() > 2 ? context.size() - 2 : 0; index < context.size(); ++index) {
      if (!ValidSuggestion(context[index])) return {};
      if (!preceding.empty()) preceding += '\x1f';
      preceding += Normalize(context[index]);
    }
  }
  return {language, preceding, prefix};
}

}  // namespace

std::filesystem::path SelectionHistoryPath() {
  const char* state = std::getenv("XDG_STATE_HOME");
  const char* home = std::getenv("HOME");
  if (state && std::filesystem::path(state).is_absolute()) return std::filesystem::path(state) / "natsc/latin-selections.sqlite3";
  if (home && std::filesystem::path(home).is_absolute()) return std::filesystem::path(home) / ".local/state/natsc/latin-selections.sqlite3";
  return {};
}

SelectionHistory::SelectionHistory(const std::filesystem::path& file) {
  if (!file.is_absolute() || !file.has_filename()) return;
  const auto parent = file.parent_path();
  const auto name = file.filename();
  std::error_code error;
  std::filesystem::create_directories(parent, error);
  if (error) return;
  const int dir_fd = open(parent.c_str(), O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
  if (dir_fd < 0) return;
  struct stat status;
  const bool dir_safe = fstat(dir_fd, &status) == 0 && S_ISDIR(status.st_mode) &&
                        status.st_uid == geteuid() && (status.st_mode & S_IWUSR) &&
                        fchmod(dir_fd, 0700) == 0;
  if (!dir_safe) {
    close(dir_fd);
    return;
  }
  int descriptor = openat(dir_fd, name.c_str(), O_RDWR | O_CREAT | O_EXCL | O_CLOEXEC | O_NOFOLLOW, 0600);
  const bool created = descriptor >= 0;
  if (!created && errno == EEXIST) descriptor = openat(dir_fd, name.c_str(), O_RDWR | O_CLOEXEC | O_NOFOLLOW);
  close(dir_fd);
  if (descriptor < 0) return;
  const bool safe = fstat(descriptor, &status) == 0 && S_ISREG(status.st_mode) && status.st_uid == geteuid() &&
                    status.st_nlink == 1 && (status.st_mode & S_IWUSR) && fchmod(descriptor, 0600) == 0;
  close(descriptor);
  if (!safe) return;
  sqlite3* database = nullptr;
  if (sqlite3_open_v2(file.c_str(), &database, SQLITE_OPEN_READWRITE | SQLITE_OPEN_NOMUTEX | SQLITE_OPEN_NOFOLLOW, nullptr) != SQLITE_OK) {
    sqlite3_close(database);
    return;
  }
  sqlite3_busy_timeout(database, 5);
  sqlite3_db_config(database, SQLITE_DBCONFIG_DEFENSIVE, 1, nullptr);
  int format = FormatVersion(database);
  const bool initialize = format == 0;
  bool valid = format >= 0;
  if (initialize) {
    valid = sqlite3_exec(database, "BEGIN IMMEDIATE", nullptr, nullptr, nullptr) == SQLITE_OK;
    // Another process may have initialized the file before we acquired the lock.
    format = valid ? FormatVersion(database) : -1;
  }
  if (valid && format == 0) {
    auto schema = Prepare(database, "SELECT 1 FROM sqlite_schema LIMIT 1", {});
    valid = schema && sqlite3_step(schema.get()) == SQLITE_DONE;
    schema.reset();
    if (valid) {
      valid = sqlite3_exec(database,
          "CREATE TABLE selections(language TEXT NOT NULL, context TEXT NOT NULL, input TEXT NOT NULL, "
          "word TEXT NOT NULL, display TEXT NOT NULL, count INTEGER NOT NULL, last_selected INTEGER NOT NULL, "
          "PRIMARY KEY(language,context,input,word)) WITHOUT ROWID;"
          "CREATE INDEX selection_rank ON selections(language,context,input,count DESC,last_selected DESC,word);"
          "CREATE INDEX selection_recency ON selections(last_selected); PRAGMA user_version=1;",
          nullptr, nullptr, nullptr) == SQLITE_OK;
    }
  } else {
    auto schema = Prepare(database, "SELECT display,count,last_selected FROM selections WHERE language=? AND context=? AND input=? ORDER BY count DESC,last_selected DESC,word LIMIT 5", {"", "", ""});
    valid = valid && format == 1 && schema && sqlite3_step(schema.get()) == SQLITE_DONE;
  }
  if (initialize) {
    valid = valid && sqlite3_exec(database, "COMMIT", nullptr, nullptr, nullptr) == SQLITE_OK;
    if (!valid) sqlite3_exec(database, "ROLLBACK", nullptr, nullptr, nullptr);
  }
  if (valid) {
    sqlite3_exec(database, "PRAGMA journal_mode=WAL", nullptr, nullptr, nullptr);
    sqlite3_exec(database, "PRAGMA synchronous=NORMAL", nullptr, nullptr, nullptr);
    database_ = database;
  } else {
    sqlite3_close(database);
  }
}

SelectionHistory::~SelectionHistory() { sqlite3_close(database_); }

std::vector<std::string> SelectionHistory::Candidates(const std::string& language,
                                                     const std::vector<std::string>& context,
                                                     const std::string& input) const {
  auto values = Key(language, context, input);
  if (!database_ || values.empty()) return {};
  auto query = Prepare(database_, "SELECT display FROM selections WHERE language=? AND context=? AND input=? "
                                  "ORDER BY count DESC,last_selected DESC,word LIMIT 5", values);
  if (!query) return {};
  std::vector<std::string> result;
  int step;
  while ((step = sqlite3_step(query.get())) == SQLITE_ROW) {
    const auto* text = reinterpret_cast<const char*>(sqlite3_column_text(query.get(), 0));
    const int size = sqlite3_column_bytes(query.get(), 0);
    if (text && size > 0 && size <= 256) {
      std::string word(text, static_cast<size_t>(size));
      if (ValidSuggestion(word)) result.push_back(std::move(word));
    }
  }
  return step == SQLITE_DONE ? result : std::vector<std::string>{};
}

bool SelectionHistory::Learn(const std::string& language, const std::vector<std::string>& context,
                             const std::string& input, const std::string& word) {
  auto values = Key(language, context, input);
  if (!database_ || !ValidSuggestion(word) || values.empty()) return false;
  values.push_back(Normalize(word));
  values.push_back(word);
  if (sqlite3_exec(database_, "BEGIN IMMEDIATE", nullptr, nullptr, nullptr) != SQLITE_OK) return false;
  auto update = Prepare(database_,
      "INSERT INTO selections VALUES(?,?,?,?,?,1,(SELECT COALESCE(MAX(last_selected),0)+1 FROM selections)) "
      "ON CONFLICT(language,context,input,word) DO UPDATE SET display=excluded.display,"
      "count=MIN(selections.count+1,1000000),last_selected=excluded.last_selected", values);
  bool saved = update && sqlite3_step(update.get()) == SQLITE_DONE;
  update.reset();
  saved = saved &&
      sqlite3_exec(database_,
          "DELETE FROM selections WHERE last_selected <= "
          "(SELECT last_selected FROM selections ORDER BY last_selected DESC LIMIT 1 OFFSET 10000)",
          nullptr, nullptr, nullptr) == SQLITE_OK &&
      sqlite3_exec(database_, "COMMIT", nullptr, nullptr, nullptr) == SQLITE_OK;
  if (!saved) sqlite3_exec(database_, "ROLLBACK", nullptr, nullptr, nullptr);
  return saved;
}

}  // namespace natsc::latin
