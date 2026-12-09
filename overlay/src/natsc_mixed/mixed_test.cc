// Natsc mixed Japanese/English input tests. MIT licensed.
#include <sqlite3.h>
#include <sys/stat.h>
#include <unistd.h>

#include <filesystem>
#include <fstream>
#include <memory>
#include <string>

#include "natsc_mixed/detector.h"
#include "natsc_mixed/learning_store.h"
#include "natsc_mixed/lexicon.h"
#include "natsc_mixed/romaji.h"
#include "natsc_mixed/session.h"
#include "testing/gunit.h"

namespace natsc::mixed {
namespace {

namespace fs = std::filesystem;

class TempDirectory {
 public:
  TempDirectory() {
    std::string pattern = (fs::temp_directory_path() / "natsc-mixed-XXXXXX").string();
    path_ = mkdtemp(pattern.data());
  }
  ~TempDirectory() {
    std::error_code error;
    fs::remove_all(path_, error);
  }
  const fs::path& path() const { return path_; }

 private:
  fs::path path_;
};

TEST(RomajiTest, AcceptsJapanese) {
  for (const char* word : {"kyouha", "kamiwokiru", "haisha", "kitte", "shinbun", "xtu", "ltsu",
                           "node", "same", "take", "make", "demo", "site", "more", "sushi",
                           "kyouhan", "konnichiha", "gakkou", "n", "",
                           "edelita", "delisupurei", "pa-teli-", "sekuriteli", "fuliruta",
                           "ulindou", "ulebu", "silea", "chilekku", "fulonto", "tolu-", "dolu",
                           "hatteli", "cye", "twu", "dwu", "xn"}) {
    EXPECT_TRUE(ParseStandardRomaji(word).complete) << word;
  }
}

TEST(RomajiTest, RejectsEnglish) {
  for (const char* word : {"google", "code", "file", "line", "linux", "npm", "install", "park",
                           "python", "rust", "love", "save", "query", "hello", "delete",
                           "deliver", "delivery", "select", "release", "regulate", "regulation",
                           "like", "life", "local", "login"}) {
    const RomajiParse parse = ParseStandardRomaji(word);
    EXPECT_FALSE(parse.complete) << word;
    EXPECT_FALSE(parse.valid_prefix) << word;
  }
}

TEST(RomajiTest, IncompleteEndingIsAPrefix) {
  for (const char* word : {"git", "meeting", "want", "next", "k", "ky", "sh", "kk", "cch"}) {
    const RomajiParse parse = ParseStandardRomaji(word);
    EXPECT_FALSE(parse.complete) << word;
    EXPECT_TRUE(parse.valid_prefix) << word;
  }
}

TEST(RomajiTest, ReportsMoraBoundaries) {
  const RomajiParse parse = ParseStandardRomaji("kyouha");
  EXPECT_EQ(parse.mora_boundaries, (std::vector<size_t>{0, 3, 4, 6}));
  const RomajiParse broken = ParseStandardRomaji("kyouhagl");
  EXPECT_FALSE(broken.valid_prefix);
  EXPECT_EQ(broken.mora_boundaries, (std::vector<size_t>{0, 3, 4, 6}));
}

TEST(DetectorTest, EnglishContext) {
  EXPECT_TRUE(IsEnglishContext("I "));
  EXPECT_TRUE(IsEnglishContext("I want  "));
  EXPECT_FALSE(IsEnglishContext("I"));
  EXPECT_FALSE(IsEnglishContext("今日は "));
  EXPECT_FALSE(IsEnglishContext(""));
}

// Drives a MixedSession the way the Fcitx code does. Japanese text is shown
// as {raw} because the fake Mozc has no dictionary.
class Typist {
 public:
  explicit Typist(const fs::path& learning_file = fs::path())
      : lexicon_(fs::path()),
        store_(learning_file.empty() ? fs::path("/nonexistent/natsc-mixed.tsv") : learning_file),
        session_(lexicon_, store_, [](const std::string& raw) { return "{" + raw + "}"; }) {
    store_.Load();
  }

  void Type(const std::string& text) {
    for (char c : text) {
      const bool context = IsEnglishContext(session_.ContextText() + EnglishTail());
      if (c == ' ') {
        session_.OnSpace(context, false, false);
      } else {
        session_.OnChar(c, context);
      }
    }
  }

  std::string Enter() {
    const bool context = IsEnglishContext(session_.ContextText());
    const auto commit = session_.OnEnter(context, false);
    if (commit.handled) return commit.text;
    // Mozc commits the Japanese segment.
    std::string text = session_.PrefixDisplay();
    if (session_.mode() == MixedSession::Mode::kJapanese) text += "{" + session_.active_raw() + "}";
    session_.Committed();
    return text;
  }

  MixedSession& session() { return session_; }

 private:
  std::string EnglishTail() const {
    return session_.mode() == MixedSession::Mode::kEnglish ? session_.active_raw() : "";
  }

  EnglishLexicon lexicon_;
  LearningStore store_;
  MixedSession session_;
};

std::string TypeAndEnter(const std::string& keys) {
  Typist typist;
  typist.Type(keys);
  return typist.Enter();
}

TEST(DetectorTest, MixesEnglishIntoJapanese) {
  EXPECT_EQ(TypeAndEnter("kyouhagoogledekensaku"), "{kyouha}google{dekensaku}");
  EXPECT_EQ(TypeAndEnter("ashitanomeetingwotsuika"), "{ashitano}meeting{wotsuika}");
  EXPECT_EQ(TypeAndEnter("gitnohistorywomiru"), "git{no}history{womiru}");
  EXPECT_EQ(TypeAndEnter("npmdeinstallsuru"), "npm{de}install{suru}");
  EXPECT_EQ(TypeAndEnter("korehaReactdesu"), "{koreha}React{desu}");
  EXPECT_EQ(TypeAndEnter("Tokyoheiku"), "Tokyo{heiku}");
}

TEST(DetectorTest, KeepsEnglishSentences) {
  EXPECT_EQ(TypeAndEnter("I want to go to the park"), "I want to go to the park");
  EXPECT_EQ(TypeAndEnter("I love sushi"), "I love sushi");
}

TEST(DetectorTest, JapaneseStaysJapanese) {
  EXPECT_EQ(TypeAndEnter("kyouhasushi"), "{kyouhasushi}");
  for (const char* word : {"node", "same", "take", "make", "demo", "site", "more", "kamiwokiru",
                           "haisha"}) {
    EXPECT_EQ(TypeAndEnter(word), std::string("{") + word + "}") << word;
  }
}

TEST(DetectorTest, EnglishWordAloneBecomesEnglishOnEnter) {
  EXPECT_EQ(TypeAndEnter("git"), "git");
  EXPECT_EQ(TypeAndEnter("meeting"), "meeting");
  EXPECT_EQ(TypeAndEnter("vim"), "vim");
  EXPECT_EQ(TypeAndEnter("hello"), "hello");
}

TEST(DetectorTest, JapaneseAfterEnglishSentence) {
  EXPECT_EQ(TypeAndEnter("I love kyouha"), "I love {kyouha}");
}

TEST(DetectorTest, SpaceFlipsEnglishWordInJapanese) {
  Typist typist;
  typist.Type("git ");
  EXPECT_EQ(typist.session().PrefixDisplay(), "git ");
  EXPECT_EQ(typist.session().mode(), MixedSession::Mode::kIdle);
}

TEST(DetectorTest, BackspaceInEnglish) {
  Typist typist;
  typist.Type("Tokyo ");
  EXPECT_EQ(typist.session().OnBackspace(), MixedSession::Action::kRedrawEnglish);
  EXPECT_EQ(typist.session().EnglishPreedit(), "Tokyo");
  typist.session().OnBackspace();
  EXPECT_EQ(typist.session().EnglishPreedit(), "Toky");
}

TEST(DetectorTest, BackspaceInJapaneseDropsAMora) {
  Typist typist;
  typist.Type("kyou");
  typist.session().OnBackspace();
  EXPECT_EQ(typist.session().active_raw(), "kyo");
  typist.session().OnBackspace();
  EXPECT_EQ(typist.session().active_raw(), "");
  EXPECT_EQ(typist.session().mode(), MixedSession::Mode::kIdle);
}

TEST(SessionTest, F10MakesEnglishAndF6MakesJapanese) {
  Typist typist;
  typist.Type("sushi");
  EXPECT_EQ(*typist.session().OnF10(false), MixedSession::Action::kRevertAndRedraw);
  EXPECT_EQ(typist.session().mode(), MixedSession::Mode::kEnglish);
  EXPECT_EQ(*typist.session().OnF6(), MixedSession::Action::kReplayJapaneseF6);
  EXPECT_EQ(typist.session().mode(), MixedSession::Mode::kJapanese);
}

TEST(SessionTest, EscapeLearnsNothing) {
  TempDirectory directory;
  const fs::path file = directory.path() / "learn.tsv";
  {
    Typist typist(file);
    typist.Type("sushi");
    typist.session().OnF10(false);
    typist.session().Reset();
  }
  LearningStore store(file);
  EXPECT_TRUE(store.Load());
  EXPECT_EQ(store.Size(), 0u);
}

TEST(LearningTest, F10TeachesEnglish) {
  TempDirectory directory;
  const fs::path file = directory.path() / "learn.tsv";
  {
    Typist typist(file);
    typist.Type("sushi");
    typist.session().OnF10(false);
    EXPECT_EQ(typist.Enter(), "sushi");
  }
  {
    Typist typist(file);
    typist.Type("kyouhasushi");
    EXPECT_EQ(typist.Enter(), "{kyouha}sushi");
  }
  {
    Typist typist(file);
    typist.Type("sushiwo");
    EXPECT_EQ(typist.Enter(), "sushi{wo}");
  }
}

TEST(LearningTest, F6TeachesJapaneseAgain) {
  TempDirectory directory;
  const fs::path file = directory.path() / "learn.tsv";
  {
    Typist typist(file);
    typist.Type("sushi");
    typist.session().OnF10(false);
    typist.Enter();
  }
  {
    Typist typist(file);
    typist.Type("sushi");
    EXPECT_EQ(typist.session().mode(), MixedSession::Mode::kEnglish);
    ASSERT_TRUE(typist.session().OnF6().has_value());
    EXPECT_EQ(typist.Enter(), "{sushi}");
  }
  {
    Typist typist(file);
    typist.Type("kyouhasushi");
    EXPECT_EQ(typist.Enter(), "{kyouhasushi}");
  }
}

TEST(LearningStoreTest, NormalizesAndRejects) {
  EXPECT_EQ(LearningStore::NormalizeWord("  Sushi "), "sushi");
  EXPECT_EQ(LearningStore::NormalizeWord("it's"), "it's");
  EXPECT_EQ(LearningStore::NormalizeWord(""), "");
  EXPECT_EQ(LearningStore::NormalizeWord("123"), "");
  EXPECT_EQ(LearningStore::NormalizeWord("a b"), "");
  EXPECT_EQ(LearningStore::NormalizeWord(std::string(65, 'a')), "");
}

TEST(LearningStoreTest, ReloadsAndOverrides) {
  TempDirectory directory;
  const fs::path file = directory.path() / "learn.tsv";
  {
    LearningStore store(file);
    EXPECT_TRUE(store.Record("Sushi", LearnedLang::kEnglish));
    EXPECT_TRUE(store.Record("note", LearnedLang::kJapanese));
  }
  LearningStore store(file);
  EXPECT_TRUE(store.Load());
  EXPECT_EQ(store.Lookup("SUSHI"), LearnedLang::kEnglish);
  EXPECT_EQ(store.Lookup("note"), LearnedLang::kJapanese);
  EXPECT_TRUE(store.Record("sushi", LearnedLang::kJapanese));
  LearningStore reread(file);
  reread.Load();
  EXPECT_EQ(reread.Lookup("sushi"), LearnedLang::kJapanese);
  EXPECT_TRUE(reread.Remove("sushi"));
  EXPECT_FALSE(reread.Lookup("sushi").has_value());
  EXPECT_TRUE(reread.Clear());
  EXPECT_EQ(reread.Size(), 0u);
}

TEST(LearningStoreTest, SkipsCorruptLinesAndKeepsValidOnes) {
  TempDirectory directory;
  const fs::path file = directory.path() / "learn.tsv";
  {
    std::ofstream out(file);
    out << "sushi\tEN\ngarbage line\n\tEN\nBAD\tEN\nnote\tXX\nramen\tJA\n";
  }
  LearningStore store(file);
  EXPECT_TRUE(store.Load());
  EXPECT_EQ(store.Size(), 2u);
  EXPECT_EQ(store.Lookup("sushi"), LearnedLang::kEnglish);
  EXPECT_EQ(store.Lookup("ramen"), LearnedLang::kJapanese);
}

TEST(LearningStoreTest, FilePermissionsArePrivate) {
  TempDirectory directory;
  const fs::path file = directory.path() / "learn.tsv";
  LearningStore store(file);
  ASSERT_TRUE(store.Record("sushi", LearnedLang::kEnglish));
  struct stat info;
  ASSERT_EQ(stat(file.c_str(), &info), 0);
  EXPECT_EQ(info.st_mode & 0777, 0600u);
}

TEST(LearningStoreTest, RefusesSymlinks) {
  TempDirectory directory;
  const fs::path target = directory.path() / "target.tsv";
  {
    std::ofstream out(target);
    out << "sushi\tEN\n";
  }
  const fs::path link = directory.path() / "link.tsv";
  fs::create_symlink(target, link);
  LearningStore store(link);
  EXPECT_FALSE(store.Load());
  EXPECT_FALSE(store.Record("ramen", LearnedLang::kEnglish));
  std::ifstream in(target);
  std::string content((std::istreambuf_iterator<char>(in)), std::istreambuf_iterator<char>());
  EXPECT_EQ(content, "sushi\tEN\n");
}

TEST(LearningStoreTest, FailedSaveKeepsOldFileAndMemory) {
  TempDirectory directory;
  const fs::path file = directory.path() / "learn.tsv";
  LearningStore store(file);
  ASSERT_TRUE(store.Record("sushi", LearnedLang::kEnglish));
  fs::permissions(directory.path(), fs::perms::owner_read | fs::perms::owner_exec);
  const bool recorded = store.Record("ramen", LearnedLang::kEnglish);
  fs::permissions(directory.path(), fs::perms::owner_all);
  if (geteuid() != 0) {
    EXPECT_FALSE(recorded);
    EXPECT_FALSE(store.Lookup("ramen").has_value());
  }
  LearningStore reread(file);
  reread.Load();
  EXPECT_EQ(reread.Lookup("sushi"), LearnedLang::kEnglish);
}

TEST(RomajiTest, RejectsTripleIdenticalConsonants) {
  for (const std::string& word :
       {std::string("kkk"), std::string("kkkkka"), std::string(1000, 'k') + "a"}) {
    const RomajiParse parse = ParseStandardRomaji(word);
    EXPECT_FALSE(parse.complete) << word.size();
    EXPECT_FALSE(parse.valid_prefix) << word.size();
  }
}

TEST(SessionTest, OnF10IgnoresSpaceOnlyChunkInIdle) {
  Typist typist;
  typist.Type("git  ");
  ASSERT_EQ(typist.session().mode(), MixedSession::Mode::kIdle);
  ASSERT_EQ(typist.session().chunks().size(), 2u);
  const auto action = typist.session().OnF10(false);
  ASSERT_TRUE(action.has_value());
  EXPECT_EQ(*action, MixedSession::Action::kRedrawEnglish);
  EXPECT_EQ(typist.session().mode(), MixedSession::Mode::kIdle);
  EXPECT_FALSE(typist.session().active_forced());
  EXPECT_EQ(typist.session().EnglishPreedit(), "git ");
}

TEST(SessionTest, OnCharAfterJapaneseChunkStaysJapanese) {
  Typist typist;
  typist.Type("kyouhagoogle");
  ASSERT_EQ(typist.session().mode(), MixedSession::Mode::kEnglish);
  for (int i = 0; i < 6; ++i) {
    typist.session().OnBackspace();
  }
  ASSERT_EQ(typist.session().mode(), MixedSession::Mode::kIdle);
  ASSERT_EQ(typist.session().chunks().size(), 1u);
  ASSERT_EQ(typist.session().chunks().back().kind, Chunk::Kind::kJapanese);
  EXPECT_EQ(typist.session().OnChar('d', false), MixedSession::Action::kForwardToMozc);
  EXPECT_EQ(typist.session().mode(), MixedSession::Mode::kJapanese);
  EXPECT_EQ(typist.session().active_raw(), "d");
}

TEST(SessionTest, BackspaceInJapaneseDropsSinglePendingConsonant) {
  Typist typist;
  typist.Type("ky");
  ASSERT_EQ(typist.session().mode(), MixedSession::Mode::kJapanese);
  typist.session().OnBackspace();
  EXPECT_EQ(typist.session().mode(), MixedSession::Mode::kJapanese);
  EXPECT_EQ(typist.session().active_raw(), "k");
  typist.session().OnBackspace();
  EXPECT_EQ(typist.session().mode(), MixedSession::Mode::kIdle);
  EXPECT_EQ(typist.session().active_raw(), "");

  typist.Type("kyosh");
  typist.session().OnBackspace();
  EXPECT_EQ(typist.session().mode(), MixedSession::Mode::kJapanese);
  EXPECT_EQ(typist.session().active_raw(), "kyos");
}

TEST(LearningStoreTest, LoadPreservesMemoryOnStatError) {
  TempDirectory directory;
  const fs::path blocker = directory.path() / "not-a-dir";
  {
    std::ofstream out(blocker);
    out << "x";
  }
  // A regular file as a parent component triggers ENOTDIR on symlink_status.
  const fs::path invalid_child = blocker / "learn.tsv";
  LearningStore store(invalid_child);
  EXPECT_FALSE(store.Load());

  const fs::path subdir = directory.path() / "restricted";
  fs::create_directory(subdir);
  const fs::path file = subdir / "learn.tsv";
  LearningStore existing(file);
  ASSERT_TRUE(existing.Record("sushi", LearnedLang::kEnglish));
  fs::permissions(subdir, fs::perms::none);
  const bool loaded = existing.Load();
  fs::permissions(subdir, fs::perms::owner_all);
  if (geteuid() != 0) {
    EXPECT_FALSE(loaded);
    EXPECT_EQ(existing.Lookup("sushi"), LearnedLang::kEnglish);
  }
}

TEST(LexiconTest, HasPrefixFiltersShortLowCountRows) {
  TempDirectory directory;
  const fs::path db_path = directory.path() / "en.sqlite3";
  sqlite3* db = nullptr;
  ASSERT_EQ(sqlite3_open(db_path.c_str(), &db), SQLITE_OK);
  ASSERT_EQ(sqlite3_exec(
                db,
                "CREATE TABLE words (word TEXT PRIMARY KEY, count INTEGER);"
                "INSERT INTO words VALUES ('zx', 10), ('qx', 300), ('qzy', 5);",
                nullptr, nullptr, nullptr),
            SQLITE_OK);
  sqlite3_close(db);

  EnglishLexicon lexicon(db_path);
  EXPECT_EQ(lexicon.WordFrequency("zx"), 0);
  EXPECT_FALSE(lexicon.HasPrefix("zx"));
  EXPECT_EQ(lexicon.WordFrequency("qx"), 300);
  EXPECT_TRUE(lexicon.HasPrefix("qx"));
  EXPECT_EQ(lexicon.WordFrequency("qzy"), 5);
  EXPECT_TRUE(lexicon.HasPrefix("qz"));
  EXPECT_TRUE(lexicon.HasPrefix("qzy"));
}

TEST(DetectorTest, KeepsSmallLVowelJapaneseWithoutSplittingEnglishSubstrings) {
  TempDirectory directory;
  const fs::path db_path = directory.path() / "en.sqlite3";
  sqlite3* db = nullptr;
  ASSERT_EQ(sqlite3_open(db_path.c_str(), &db), SQLITE_OK);
  ASSERT_EQ(sqlite3_exec(
                db,
                "CREATE TABLE words (word TEXT PRIMARY KEY, count INTEGER);"
                "INSERT INTO words VALUES ('deli', 2), ('delete', 5), ('deliver', 10),"
                " ('file', 15), ('line', 74);",
                nullptr, nullptr, nullptr),
            SQLITE_OK);
  sqlite3_close(db);

  EnglishLexicon lexicon(db_path);
  LearningStore store(directory.path() / "learn.tsv");
  store.Load();

  auto run = [&](const std::string& keys) {
    MixedSession session(lexicon, store, [](const std::string& raw) { return "{" + raw + "}"; });
    for (char c : keys) {
      const std::string tail =
          session.mode() == MixedSession::Mode::kEnglish ? session.active_raw() : "";
      session.OnChar(c, IsEnglishContext(session.ContextText() + tail));
    }
    const auto commit = session.OnEnter(IsEnglishContext(session.ContextText()), false);
    if (commit.handled) return commit.text;
    std::string text = session.PrefixDisplay();
    if (session.mode() == MixedSession::Mode::kJapanese) text += "{" + session.active_raw() + "}";
    return text;
  };

  EXPECT_EQ(run("edelita"), "{edelita}");
  EXPECT_EQ(run("kyouhaedelitawo"), "{kyouhaedelitawo}");
  EXPECT_EQ(run("pa-teli-"), "{pa-teli-}");
  EXPECT_EQ(run("fulonto"), "{fulonto}");
  EXPECT_EQ(run("delete"), "delete");
  EXPECT_EQ(run("deliver"), "deliver");
  EXPECT_EQ(run("file"), "file");
  EXPECT_EQ(run("line"), "line");

  MixedSession bs_session(lexicon, store, [](const std::string& raw) { return "{" + raw + "}"; });
  for (char c : std::string("edelita")) bs_session.OnChar(c, false);
  bs_session.OnBackspace();
  EXPECT_EQ(bs_session.active_raw(), "edeli");
  bs_session.OnBackspace();
  EXPECT_EQ(bs_session.active_raw(), "ede");
  bs_session.OnBackspace();
  EXPECT_EQ(bs_session.active_raw(), "e");
  bs_session.OnBackspace();
  EXPECT_EQ(bs_session.active_raw(), "");
}

}  // namespace
}  // namespace natsc::mixed
