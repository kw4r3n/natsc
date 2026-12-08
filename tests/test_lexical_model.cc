#include "lexical.h"
#include <sqlite3.h>

#include <algorithm>
#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <iostream>

namespace {
void Check(bool condition, const char* message) {
  if (!condition) {
    std::cerr << message << std::endl;
    std::exit(1);
  }
}
}

int main(int argc, char** argv) {
  Check(argc == 2, "model test requires an output directory");
  std::string directory = (std::filesystem::path(argv[1]) / "model-test-XXXXXX").string();
  Check(mkdtemp(directory.data()) != nullptr, "temporary directory");
  const auto file = std::filesystem::path(directory) / "fixture.sqlite3";
  sqlite3* database = nullptr;
  Check(sqlite3_open(file.c_str(), &database) == SQLITE_OK, "create fixture");
  Check(sqlite3_exec(database,
      "CREATE TABLE metadata(key TEXT PRIMARY KEY,value TEXT NOT NULL);"
      "INSERT INTO metadata VALUES('format_version','2'),('language','en');"
      "CREATE TABLE words(word TEXT PRIMARY KEY,display TEXT NOT NULL,count INTEGER NOT NULL) WITHOUT ROWID;"
      "INSERT INTO words VALUES('café','café',3),('cafétéria','cafétéria',1),('books','books',5),('code','code',4),('strasse','Straße',3),('gross','groß',2),('zzfour','zzgood',1);"
      "CREATE TABLE ngrams(context TEXT NOT NULL,word TEXT NOT NULL,count INTEGER NOT NULL,PRIMARY KEY(context,word)) WITHOUT ROWID;"
      "CREATE INDEX ranked_context ON ngrams(context,count DESC,word);"
      "INSERT INTO ngrams VALUES('we read','books',2),('we read','code',1),('read','books',2),('we write','code',2),('die','strasse',2);",
      nullptr, nullptr, nullptr) == SQLITE_OK, "populate fixture");
  sqlite3_stmt* corrupt = nullptr;
  Check(sqlite3_prepare_v2(database, "INSERT INTO words VALUES(?,?,?)", -1, &corrupt, nullptr) == SQLITE_OK, "prepare corrupt rows");
  const std::string overlong(257, 'z');
  Check(sqlite3_bind_text(corrupt, 1, "zzone", -1, SQLITE_TRANSIENT) == SQLITE_OK &&
        sqlite3_bind_text(corrupt, 2, overlong.c_str(), static_cast<int>(overlong.size()), SQLITE_TRANSIENT) == SQLITE_OK &&
        sqlite3_bind_int(corrupt, 3, 10) == SQLITE_OK &&
        sqlite3_step(corrupt) == SQLITE_DONE, "insert >256-byte row");
  sqlite3_reset(corrupt);
  const std::string with_nul("zz\0bad", 6);
  Check(sqlite3_bind_text(corrupt, 1, "zztwo", -1, SQLITE_TRANSIENT) == SQLITE_OK &&
        sqlite3_bind_text(corrupt, 2, with_nul.data(), static_cast<int>(with_nul.size()), SQLITE_TRANSIENT) == SQLITE_OK &&
        sqlite3_bind_int(corrupt, 3, 9) == SQLITE_OK &&
        sqlite3_step(corrupt) == SQLITE_DONE, "insert embedded-NUL row");
  sqlite3_reset(corrupt);
  Check(sqlite3_bind_text(corrupt, 1, "zzthree", -1, SQLITE_TRANSIENT) == SQLITE_OK &&
        sqlite3_bind_text(corrupt, 2, "", 0, SQLITE_TRANSIENT) == SQLITE_OK &&
        sqlite3_bind_int(corrupt, 3, 8) == SQLITE_OK &&
        sqlite3_step(corrupt) == SQLITE_DONE, "insert empty row");
  sqlite3_finalize(corrupt);
  sqlite3_close(database);
  std::ofstream(std::filesystem::path(directory) / "en.aff") <<
      "SET UTF-8\nTRY abcdefghijklmnopqrstuvwxyzéőűßABCDEFGHIJKLMNOPQRSTUVWXYZ\n";
  std::ofstream(std::filesystem::path(directory) / "en.dic") <<
      "5\nbonjour\ncafé\nidő\nStraße\nHaus\n";
  Check(natsc::latin::Normalize("L’ÉCOLE") == "l'école", "Unicode normalization/apostrophe");
  Check(natsc::latin::Normalize("Straße") == "strasse", "Unicode case folding");
  Check(natsc::latin::Normalize("ÁRVÍZTŰRŐ TÜKÖRFÚRÓGÉP") == "árvíztűrő tükörfúrógép", "Hungarian double acute case folding");
  Check(natsc::latin::Normalize("tűrő") == "tűrő", "Hungarian decomposed accents");
  Check(natsc::latin::Normalize(std::string("\xff", 1)).empty(), "malformed UTF8 rejected");
  Check(natsc::latin::IsLetter(U'é') && !natsc::latin::IsLetter(U'あ'), "Latin entry scope");
  Check(natsc::latin::IsLetter(U'ß') && natsc::latin::IsLetter(U'ő') && natsc::latin::IsLetter(U'ű'), "German and Hungarian input letters");
  Check(natsc::latin::ValidSuggestion("café") && natsc::latin::ValidSuggestion("don't") &&
        natsc::latin::ValidSuggestion("L’ÉCOLE") && natsc::latin::ValidSuggestion("a-b") &&
        natsc::latin::ValidSuggestion("two words") && natsc::latin::ValidSuggestion("Straße"),
        "valid suggestions accepted");
  Check(!natsc::latin::ValidSuggestion("") && !natsc::latin::ValidSuggestion(std::string(257, 'a')) &&
        !natsc::latin::ValidSuggestion("CO₂") && !natsc::latin::ValidSuggestion("km²") &&
        !natsc::latin::ValidSuggestion("Baháʼí") && !natsc::latin::ValidSuggestion("π") &&
        !natsc::latin::ValidSuggestion("あ") && !natsc::latin::ValidSuggestion("a1") &&
        !natsc::latin::ValidSuggestion("q\u0301") && !natsc::latin::ValidSuggestion("i\u0307") &&
        !natsc::latin::ValidSuggestion(std::string("a\0b", 3)) &&
        !natsc::latin::ValidSuggestion(std::string("\xff", 1)) &&
        !natsc::latin::ValidSuggestion("bad\ntext"),
        "invalid suggestions rejected");
  Check(natsc::latin::NormalizeNfc("cafe\u0301") == "café", "NormalizeNfc composes accents");
  const auto shape = natsc::latin::InspectCase("CAFÉ");
  Check(shape && shape->starts_upper && shape->all_upper && shape->codepoints == 4, "InspectCase computes shape and codepoints");
  Check(natsc::latin::CaseMap("CAFÉ", true) == "Café" && natsc::latin::CaseMap("CAFÉ", false) == "café", "CaseMap converts case");
  {
    natsc::latin::Model model(file, "en");
    Check(model.available(), "valid model loads");
    Check(model.Complete("").empty(), "empty prefix returns no completions");
    Check(model.Complete("zz") == std::vector<std::string>{"zzgood"}, "corrupt DB rows skipped");
    Check(model.Complete("CAFÉ") == std::vector<std::string>({"café", "cafétéria"}), "Unicode prefix and frequency ranking");
    Check(model.Complete("stras") == std::vector<std::string>{"Straße"}, "German sharp s and noun display preserved");
    Check(model.Complete("groß") == std::vector<std::string>{"groß"}, "German normalized prefix preserves display");
    Check(model.Predict({"die"}, "") == std::vector<std::string>{"Straße"}, "prediction preserves noun spelling");
    Check(model.Predict({"we", "read"}, "") == std::vector<std::string>({"books", "code"}), "trigram context");
    Check(model.Predict({"we", "write"}, "") == std::vector<std::string>{"code"}, "different context changes prediction");
    Check(model.Predict({"unknown", "read"}, "bo") == std::vector<std::string>{"books"}, "bigram backoff and partial next word");
    Check(model.Predict({}, "").empty(), "no fabricated contextless prediction");
    Check(model.Predict({"we", "read"}, std::string("\xff", 1)).empty(), "malformed UTF8 prefix returns no predictions");
    Check(model.Correct("tű").empty(), "2-codepoint multi-byte input skipped by Correct");
    Check(model.Correct("tu\u030b").empty(), "decomposed 2-codepoint input skipped by Correct");
    Check(model.Correct(std::string(65, 'a')).empty(), "over-64-byte input skipped by Correct");
    Check(model.Correct("ido\u030b").empty(), "decomposed valid word recognized after NFC in Correct");
    Check(model.Correct("cafe\u0301").empty(), "decomposed café recognized after NFC in Correct");
    const auto bonjor = model.Correct("Bonjor");
    Check(std::ranges::find(bonjor, "bonjour") != bonjor.end() &&
          std::ranges::find(bonjor, "Bonjour") == bonjor.end(),
          "capitalized typo normalizes valid lowercase suggestion");
    const auto bonjor_caps = model.Correct("BONJOR");
    Check(std::ranges::find(bonjor_caps, "bonjour") != bonjor_caps.end() &&
          std::ranges::find(bonjor_caps, "BONJOUR") == bonjor_caps.end(),
          "all-caps typo normalizes valid lowercase suggestion");
    const auto strase = model.Correct("Strase");
    Check(std::ranges::find(strase, "Straße") != strase.end(),
          "intrinsically capitalized noun preserves capitalization in Correct");
    const auto hauss = model.Correct("HAUSS");
    Check(std::ranges::find(hauss, "Haus") != hauss.end() &&
          std::ranges::find(hauss, "HAUS") == hauss.end(),
          "all-caps typo of capitalized noun normalizes to titlecase");
  }
  natsc::latin::Model empty_path(std::filesystem::path{}, "en");
  Check(!empty_path.available(), "empty model path fails closed");
  natsc::latin::Model wrong_language(file, "fr");
  Check(!wrong_language.available(), "model language mismatch fails closed");
  Check(sqlite3_open_v2(file.c_str(), &database, SQLITE_OPEN_READONLY, nullptr) == SQLITE_OK, "reopen fixture for query plan");
  sqlite3_stmt* plan = nullptr;
  Check(sqlite3_prepare_v2(database,
      "EXPLAIN QUERY PLAN SELECT w.display FROM ngrams n JOIN words w ON w.word=n.word "
      "WHERE n.context=? ORDER BY n.count DESC,n.word LIMIT 5", -1, &plan, nullptr) == SQLITE_OK,
      "prepare explain query plan");
  Check(sqlite3_bind_text(plan, 1, "we read", -1, SQLITE_TRANSIENT) == SQLITE_OK, "bind query plan context");
  bool uses_ranked_context = false;
  bool uses_temp_btree = false;
  while (sqlite3_step(plan) == SQLITE_ROW) {
    const auto* detail = reinterpret_cast<const char*>(sqlite3_column_text(plan, 3));
    if (detail) {
      const std::string text(detail);
      if (text.find("ranked_context") != std::string::npos) uses_ranked_context = true;
      if (text.find("TEMP B-TREE") != std::string::npos) uses_temp_btree = true;
    }
  }
  sqlite3_finalize(plan);
  sqlite3_close(database);
  Check(uses_ranked_context && !uses_temp_btree, "empty-prefix Predict uses ranked_context without TEMP B-TREE");
  const auto iso_dir = std::filesystem::path(directory) / "iso";
  std::filesystem::create_directories(iso_dir);
  const auto iso_file = iso_dir / "es.sqlite3";
  Check(sqlite3_open(iso_file.c_str(), &database) == SQLITE_OK, "create iso fixture");
  Check(sqlite3_exec(database,
      "CREATE TABLE metadata(key TEXT PRIMARY KEY,value TEXT NOT NULL);"
      "INSERT INTO metadata VALUES('format_version','2'),('language','es');"
      "CREATE TABLE words(word TEXT PRIMARY KEY,display TEXT NOT NULL,count INTEGER NOT NULL) WITHOUT ROWID;"
      "CREATE TABLE ngrams(context TEXT NOT NULL,word TEXT NOT NULL,count INTEGER NOT NULL,PRIMARY KEY(context,word)) WITHOUT ROWID;",
      nullptr, nullptr, nullptr) == SQLITE_OK, "populate iso fixture");
  sqlite3_close(database);
  std::ofstream(iso_dir / "es.aff") << "SET ISO8859-1\nTRY abcdefghijklmnopqrstuvwxyz\n";
  std::ofstream(iso_dir / "es.dic") << "1\nhola\n";
  natsc::latin::Model non_utf8(iso_file, "es");
  Check(non_utf8.available() && non_utf8.Correct("holla").empty(), "non-UTF-8 aff rejected");
  Check(sqlite3_open(file.c_str(), &database) == SQLITE_OK, "reopen fixture");
  Check(sqlite3_exec(database, "UPDATE metadata SET value='1' WHERE key='format_version'", nullptr, nullptr, nullptr) == SQLITE_OK,
        "simulate old model format");
  sqlite3_close(database);
  natsc::latin::Model outdated(file, "en");
  Check(!outdated.available(), "old model format fails closed");
  natsc::latin::Model missing(std::filesystem::path(directory) / "missing.sqlite3", "en");
  Check(!missing.available() && !std::filesystem::exists(std::filesystem::path(directory) / "missing.sqlite3"), "read-only missing-model fallback");
  std::filesystem::remove_all(directory);
  std::cout << "model Unicode/context/frequency/readonly/fallback: OK" << std::endl;
}
