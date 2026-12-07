#include "history.h"
#include <sqlite3.h>
#include <sys/stat.h>

#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <vector>

namespace {
void Check(bool condition, const char* message) {
  if (!condition) { std::cerr << message << std::endl; std::exit(1); }
}
}

int main(int argc, char** argv) {
  Check(argc == 2, "history test requires output directory");
  std::string directory = (std::filesystem::absolute(argv[1]) / "history-test-XXXXXX").string();
  Check(mkdtemp(directory.data()) != nullptr, "temporary directory");
  const auto root = std::filesystem::path(directory);
  const auto file = root / "natsc/history.sqlite3";
  {
    natsc::latin::SelectionHistory history(file);
    Check(history.available(), "private history opens");
    Check(history.Candidates("en", {}, "hel").empty(), "new history empty");
    Check(history.Learn("en", {}, "hel", "heliosphere"), "save candidate outside corpus top5");
    Check(history.Learn("en", {}, "HEL", "hello"), "save normalized input");
    Check(history.Candidates("en", {}, "hel") == std::vector<std::string>({"hello", "heliosphere"}), "recency breaks equal count tie");
    Check(history.Learn("en", {}, "hel", "heliosphere"), "repeat selection");
    Check(history.Learn("en", {}, "hel", "help"), "later lower count");
    Check(history.Candidates("en", {"another", "context"}, "hel").front() == "heliosphere", "count before recency; prefix preference independent of context");
    Check(history.Candidates("fr", {}, "hel").empty(), "language isolation");
    Check(history.Candidates("en", {}, "he").empty(), "exact normalized input isolation");
    Check(history.Learn("de", {}, "straß", "Straße"), "German form saved");
    Check(history.Candidates("de", {}, "STRASS") == std::vector<std::string>{"Straße"}, "German display spelling preserved");
    Check(history.Learn("hu", {}, "idő", "idő"), "Hungarian decomposed input");
    Check(history.Candidates("hu", {}, "idő") == std::vector<std::string>{"idő"}, "NFC input lookup");
    Check(history.Learn("en", {"we", "read"}, "", "books"), "next-word selection");
    Check(history.Candidates("en", {"we", "read"}, "") == std::vector<std::string>{"books"}, "next-word context recall");
    Check(history.Candidates("en", {"we", "write"}, "").empty(), "next-word context isolation");
    Check(history.Candidates("en", {}, "").empty(), "no contextless empty-input recall");
    Check(!history.Learn("en", {}, "hel", std::string("hello\0bad", 9)), "NUL candidate rejected");
    Check(!history.Learn("en", {}, "hel", "secret\ntext"), "control candidate rejected");
    Check(!history.Learn("en", {}, std::string("\xff", 1), "hello"), "invalid UTF8 input rejected");
    struct stat status;
    Check(stat(file.c_str(), &status) == 0 && (status.st_mode & 0777) == 0600, "private file permissions");
    Check(stat(file.parent_path().c_str(), &status) == 0 && (status.st_mode & 0777) == 0700, "private directory permissions");
  }
  {
    natsc::latin::SelectionHistory restarted(file);
    Check(restarted.available() && restarted.Candidates("en", {}, "hel").front() == "heliosphere", "history survives close/reopen");
    sqlite3* database = nullptr;
    Check(sqlite3_open(file.c_str(), &database) == SQLITE_OK, "open history for reset/lock tests");
    Check(sqlite3_exec(database, "BEGIN IMMEDIATE", nullptr, nullptr, nullptr) == SQLITE_OK, "hold competing writer");
    {
      natsc::latin::SelectionHistory reader(file);
      Check(reader.available(), "existing history opens while another writer holds a reserved lock");
      Check(reader.Candidates("en", {}, "hel").front() == "heliosphere", "existing history remains readable under a writer lock");
    }
    Check(!restarted.Learn("en", {}, "hel", "blocked"), "busy write fails without interrupting completion");
    Check(sqlite3_exec(database, "ROLLBACK; DELETE FROM selections", nullptr, nullptr, nullptr) == SQLITE_OK, "clear history");
    Check(restarted.Candidates("en", {}, "hel").empty(), "live connection observes reset");
    sqlite3_close(database);
  }
  {
    natsc::latin::SelectionHistory restarted(file);
    Check(restarted.available() && restarted.Candidates("de", {}, "straß").empty(), "reset persists after restart");
  }
  chmod(file.c_str(), 0400);
  {
    natsc::latin::SelectionHistory readonly(file);
    Check(!readonly.available() && readonly.Candidates("en", {}, "hel").empty(), "read-only history falls back");
    Check(!readonly.Learn("en", {}, "hel", "hello"), "read-only history does not learn");
  }
  chmod(file.c_str(), 0600);
  const auto empty = root / "natsc/interrupted.sqlite3";
  std::ofstream(empty).close();
  {
    natsc::latin::SelectionHistory recovered(empty);
    Check(recovered.available(), "empty file from interrupted initialization recovers");
    Check(recovered.Learn("en", {}, "hel", "hello"), "recovered history learns");
  }
  {
    natsc::latin::SelectionHistory restarted(empty);
    Check(restarted.Candidates("en", {}, "hel") == std::vector<std::string>{"hello"}, "recovered history persists");
  }
  const auto foreign = root / "natsc/foreign.sqlite3";
  sqlite3* database = nullptr;
  Check(sqlite3_open(foreign.c_str(), &database) == SQLITE_OK, "open foreign database");
  Check(sqlite3_exec(database, "CREATE TABLE keep(value TEXT); INSERT INTO keep VALUES('untouched');", nullptr, nullptr, nullptr) == SQLITE_OK, "create foreign schema without version");
  sqlite3_close(database);
  {
    natsc::latin::SelectionHistory unknown(foreign);
    Check(!unknown.available(), "nonempty version-zero database preserved");
  }
  Check(sqlite3_open(foreign.c_str(), &database) == SQLITE_OK, "reopen foreign database");
  sqlite3_stmt* kept = nullptr;
  Check(sqlite3_prepare_v2(database, "SELECT value FROM keep", -1, &kept, nullptr) == SQLITE_OK &&
        sqlite3_step(kept) == SQLITE_ROW && std::string(reinterpret_cast<const char*>(sqlite3_column_text(kept, 0))) == "untouched", "foreign data unchanged");
  sqlite3_finalize(kept);
  sqlite3_close(database);
  const auto malformed = root / "natsc/malformed.sqlite3";
  std::ofstream(malformed) << "do not overwrite this file";
  {
    natsc::latin::SelectionHistory corrupt(malformed);
    Check(!corrupt.available(), "corrupt history fails closed");
  }
  std::ifstream input(malformed);
  std::string contents((std::istreambuf_iterator<char>(input)), {});
  Check(contents == "do not overwrite this file", "corrupt file preserved");
  const auto symlink = root / "natsc/symlink.sqlite3";
  std::filesystem::create_symlink(file, symlink);
  {
    natsc::latin::SelectionHistory linked(symlink);
    Check(!linked.available(), "symlink history rejected");
  }
  std::filesystem::create_symlink(file.parent_path(), root / "linked-dir");
  {
    natsc::latin::SelectionHistory linked(root / "linked-dir/another.sqlite3");
    Check(!linked.available(), "symlink state directory rejected");
  }
  const auto hardlink = root / "natsc/hardlink.sqlite3";
  std::filesystem::create_hard_link(file, hardlink);
  {
    natsc::latin::SelectionHistory linked(hardlink);
    Check(!linked.available(), "hardlink history rejected");
  }
  std::filesystem::remove(hardlink);
  const auto evict = root / "natsc/evict.sqlite3";
  {
    natsc::latin::SelectionHistory history(evict);
    Check(history.available(), "eviction test history opens");
    Check(history.Learn("en", {}, "aaa", "first"), "insert oldest row 1");
    Check(history.Learn("en", {}, "aab", "second"), "insert oldest row 2");
  }
  Check(sqlite3_open(evict.c_str(), &database) == SQLITE_OK, "open eviction DB for bulk fill");
  Check(sqlite3_exec(database, "BEGIN", nullptr, nullptr, nullptr) == SQLITE_OK, "begin bulk fill");
  sqlite3_stmt* insert = nullptr;
  Check(sqlite3_prepare_v2(database, "INSERT INTO selections VALUES('en','',?,?,?,1,?)", -1, &insert, nullptr) == SQLITE_OK, "prepare bulk fill");
  for (int i = 0; i < 9998; ++i) {
    char suffix[5] = {
        static_cast<char>('a' + (i / (26 * 26 * 26)) % 26),
        static_cast<char>('a' + (i / (26 * 26)) % 26),
        static_cast<char>('a' + (i / 26) % 26),
        static_cast<char>('a' + i % 26),
        '\0',
    };
    const std::string key = std::string("k") + suffix;
    const std::string word = std::string("w") + suffix;
    sqlite3_reset(insert);
    Check(sqlite3_bind_text(insert, 1, key.c_str(), -1, SQLITE_TRANSIENT) == SQLITE_OK &&
          sqlite3_bind_text(insert, 2, word.c_str(), -1, SQLITE_TRANSIENT) == SQLITE_OK &&
          sqlite3_bind_text(insert, 3, word.c_str(), -1, SQLITE_TRANSIENT) == SQLITE_OK &&
          sqlite3_bind_int64(insert, 4, i + 3) == SQLITE_OK &&
          sqlite3_step(insert) == SQLITE_DONE, "bulk fill row");
  }
  sqlite3_finalize(insert);
  Check(sqlite3_exec(database, "COMMIT", nullptr, nullptr, nullptr) == SQLITE_OK, "commit bulk fill");
  sqlite3_close(database);
  {
    natsc::latin::SelectionHistory history(evict);
    Check(history.Learn("en", {}, "kaaab", "waaab"), "updating existing row at 10000 boundary does not evict");
    Check(history.Candidates("en", {}, "aaa") == std::vector<std::string>{"first"}, "oldest row kept at 10000 boundary");
    Check(history.Learn("en", {}, "aac", "newerone"), "insert row 10001 triggers eviction");
    Check(history.Learn("en", {}, "aad", "newertwo"), "insert row 10002 triggers eviction");
    Check(history.Candidates("en", {}, "aaa").empty(), "oldest row 1 evicted");
    Check(history.Candidates("en", {}, "aab").empty(), "oldest row 2 evicted");
    Check(history.Candidates("en", {}, "kaaaa") == std::vector<std::string>{"waaaa"}, "3rd oldest row kept");
    Check(history.Candidates("en", {}, "aac") == std::vector<std::string>{"newerone"}, "newest row 10001 kept");
    Check(history.Candidates("en", {}, "aad") == std::vector<std::string>{"newertwo"}, "newest row 10002 kept");
  }
  Check(sqlite3_open(evict.c_str(), &database) == SQLITE_OK, "reopen eviction DB to verify row count");
  sqlite3_stmt* mode_stmt = nullptr;
  Check(sqlite3_prepare_v2(database, "PRAGMA journal_mode", -1, &mode_stmt, nullptr) == SQLITE_OK &&
        sqlite3_step(mode_stmt) == SQLITE_ROW &&
        std::string(reinterpret_cast<const char*>(sqlite3_column_text(mode_stmt, 0))) == "wal",
        "history enables WAL journal mode");
  sqlite3_finalize(mode_stmt);
  sqlite3_stmt* count_stmt = nullptr;
  Check(sqlite3_prepare_v2(database, "SELECT COUNT(*) FROM selections", -1, &count_stmt, nullptr) == SQLITE_OK &&
        sqlite3_step(count_stmt) == SQLITE_ROW && sqlite3_column_int64(count_stmt, 0) == 10000, "eviction keeps exactly 10000 rows");
  sqlite3_finalize(count_stmt);
  sqlite3_close(database);
  const char* prev_state = std::getenv("XDG_STATE_HOME");
  const char* prev_home = std::getenv("HOME");
  const std::string saved_state = prev_state ? prev_state : "";
  const std::string saved_home = prev_home ? prev_home : "";
  setenv("HOME", "/tmp/natsc-test-home", 1);
  setenv("XDG_STATE_HOME", "/tmp/natsc-test-state", 1);
  Check(natsc::latin::SelectionHistoryPath() == "/tmp/natsc-test-state/natsc/latin-selections.sqlite3", "absolute XDG_STATE_HOME used");
  setenv("XDG_STATE_HOME", "relative/state", 1);
  Check(natsc::latin::SelectionHistoryPath() == "/tmp/natsc-test-home/.local/state/natsc/latin-selections.sqlite3", "relative XDG_STATE_HOME ignored");
  setenv("HOME", "relative/home", 1);
  Check(natsc::latin::SelectionHistoryPath().empty(), "relative HOME and XDG_STATE_HOME returns empty");
  if (prev_state) setenv("XDG_STATE_HOME", saved_state.c_str(), 1);
  else unsetenv("XDG_STATE_HOME");
  if (prev_home) setenv("HOME", saved_home.c_str(), 1);
  else unsetenv("HOME");
  std::filesystem::remove_all(root);
  std::cout << "history rank/recency/persistence/language/context/reset/privacy/fallback: OK" << std::endl;
}
