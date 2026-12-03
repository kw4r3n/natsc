#include <fcitx-module/testfrontend/testfrontend_public.h>
#include <fcitx-utils/eventdispatcher.h>
#include <fcitx-utils/testing.h>
#include <fcitx-utils/utf8.h>
#include <fcitx/addonmanager.h>
#include <fcitx/candidatelist.h>
#include <fcitx/globalconfig.h>
#include <fcitx/inputcontextmanager.h>
#include <fcitx/inputmethodgroup.h>
#include <fcitx/inputmethodmanager.h>
#include <fcitx/inputpanel.h>
#include <fcitx/instance.h>
#include <sqlite3.h>
#include <utf8proc.h>
#include <sys/wait.h>
#include <unistd.h>

#include <algorithm>
#include <chrono>
#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <source_location>
#include <string>
#include <tuple>
#include <vector>

#ifndef NATSC_SYSTEM_FCITX5_LIBDIR
#define NATSC_SYSTEM_FCITX5_LIBDIR "/usr/lib/fcitx5"
#endif

struct Cleanup {
  std::filesystem::path profile;
  std::vector<std::filesystem::path> files;
  static inline Cleanup* active = nullptr;
  explicit Cleanup(std::vector<std::filesystem::path> paths) : files(std::move(paths)) { active = this; }
  void run() noexcept {
    std::error_code error;
    for (const auto& file : files) std::filesystem::remove(file, error);
    if (!profile.empty()) std::filesystem::remove_all(profile, error);
    files.clear();
    profile.clear();
  }
  ~Cleanup() {
    run();
    if (active == this) active = nullptr;
  }
};

void Check(bool condition, std::source_location location = std::source_location::current()) {
  if (!condition) {
    std::cerr << location.file_name() << ':' << location.line() << ": lexical smoke check failed" << std::endl;
    if (Cleanup::active) Cleanup::active->run();
    std::abort();
  }
}

std::vector<std::string> Candidates(fcitx::InputContext* ic) {
  std::vector<std::string> result;
  const auto list = ic->inputPanel().candidateList();
  if (list) for (int index = 0; index < list->size(); ++index) result.push_back(list->candidate(index).text().toString());
  return result;
}

bool PrefixMatches(const std::string& word, const std::string& prefix) {
  auto* folded_word = utf8proc_NFKC_Casefold(reinterpret_cast<const utf8proc_uint8_t*>(word.c_str()));
  auto* folded_prefix = utf8proc_NFKC_Casefold(reinterpret_cast<const utf8proc_uint8_t*>(prefix.c_str()));
  Check(folded_word && folded_prefix);
  const bool result = std::string(reinterpret_cast<const char*>(folded_word)).starts_with(reinterpret_cast<const char*>(folded_prefix));
  std::free(folded_word);
  std::free(folded_prefix);
  return result;
}

std::pair<std::string, std::string> Prediction(const std::filesystem::path& path) {
  sqlite3* database = nullptr;
  Check(sqlite3_open_v2(path.c_str(), &database, SQLITE_OPEN_READONLY, nullptr) == SQLITE_OK);
  sqlite3_stmt* statement = nullptr;
  const char* sql = "SELECT n.context,w.display FROM ngrams n JOIN words w ON w.word=n.word "
                    "WHERE n.context NOT LIKE '% %' AND n.context NOT GLOB '*[^a-z]*' "
                    "AND length(n.context)>2 AND length(n.word)>2 ORDER BY n.count DESC,n.word LIMIT 1";
  Check(sqlite3_prepare_v2(database, sql, -1, &statement, nullptr) == SQLITE_OK);
  Check(sqlite3_step(statement) == SQLITE_ROW);
  std::pair<std::string, std::string> result{
      reinterpret_cast<const char*>(sqlite3_column_text(statement, 0)),
      reinterpret_cast<const char*>(sqlite3_column_text(statement, 1))};
  sqlite3_finalize(statement);
  sqlite3_close(database);
  return result;
}

int64_t SelectionCount(const std::filesystem::path& path) {
  sqlite3* database = nullptr;
  Check(sqlite3_open_v2(path.c_str(), &database, SQLITE_OPEN_READONLY, nullptr) == SQLITE_OK);
  sqlite3_stmt* statement = nullptr;
  Check(sqlite3_prepare_v2(database, "SELECT COALESCE(SUM(count),0) FROM selections", -1, &statement, nullptr) == SQLITE_OK);
  Check(sqlite3_step(statement) == SQLITE_ROW);
  const auto count = sqlite3_column_int64(statement, 0);
  sqlite3_finalize(statement);
  sqlite3_close(database);
  return count;
}

std::string LearnedFirst(const std::filesystem::path& path, const std::string& language, const std::string& prefix) {
  sqlite3* database = nullptr;
  Check(sqlite3_open_v2(path.c_str(), &database, SQLITE_OPEN_READONLY, nullptr) == SQLITE_OK);
  sqlite3_stmt* statement = nullptr;
  Check(sqlite3_prepare_v2(database, "SELECT display FROM selections WHERE language=? AND context='' AND input=? ORDER BY count DESC,last_selected DESC,word LIMIT 1", -1, &statement, nullptr) == SQLITE_OK);
  Check(sqlite3_bind_text(statement, 1, language.c_str(), -1, SQLITE_TRANSIENT) == SQLITE_OK);
  Check(sqlite3_bind_text(statement, 2, prefix.c_str(), -1, SQLITE_TRANSIENT) == SQLITE_OK);
  Check(sqlite3_step(statement) == SQLITE_ROW);
  const std::string result(reinterpret_cast<const char*>(sqlite3_column_text(statement, 0)));
  sqlite3_finalize(statement);
  sqlite3_close(database);
  return result;
}

int main(int argc, char** argv) {
  Check(argc == 2 || (argc == 4 && (std::string(argv[3]) == "--verify-learning" || std::string(argv[3]) == "--unavailable-learning")));
  const auto root = std::filesystem::absolute(argv[1]);
  const auto zz_conf = root / "share/fcitx5/inputmethod/natsc-latin-zz.conf";
  const auto xx_conf = root / "share/fcitx5/inputmethod/natsc-latin-xx.conf";
  const auto custom_model = root / "share/fcitx5/natsc-latin/xx.sqlite3";
  Cleanup cleanup(argc == 2 ? std::vector<std::filesystem::path>{zz_conf, xx_conf, custom_model}
                            : std::vector<std::filesystem::path>{zz_conf});
  // A missing-language entry exercises the real plain-text fallback.
  std::ofstream(zz_conf) <<
      "[InputMethod]\nName=Natsc missing dictionary test\nLangCode=zz\nAddon=natsclatin\n";
  if (argc == 2) {
    std::ofstream(xx_conf) <<
        "[InputMethod]\nName=Natsc custom language test\nLangCode=xx\nAddon=natsclatin\n";
    std::filesystem::remove(custom_model);
    sqlite3* db = nullptr;
    Check(sqlite3_open(custom_model.c_str(), &db) == SQLITE_OK);
    Check(sqlite3_exec(db,
        "CREATE TABLE metadata(key TEXT,value TEXT);"
        "INSERT INTO metadata VALUES('format_version','2'),('language','xx');"
        "CREATE TABLE words(word TEXT,display TEXT,count INT);"
        "INSERT INTO words VALUES('salut','salut',5);"
        "CREATE TABLE ngrams(context TEXT,word TEXT,count INT);",
        nullptr, nullptr, nullptr) == SQLITE_OK);
    sqlite3_close(db);
  }
  fcitx::setupTestingEnvironment(
      root.string(),
      {(root / "addon").string(), NATSC_SYSTEM_FCITX5_LIBDIR},
      {(root / "share/fcitx5").string(), "/usr/share/fcitx5", "/usr/share/fcitx5/testing"});
  std::string profile = (root / "profile-XXXXXX").string();
  Check(mkdtemp(profile.data()));
  cleanup.profile = profile;
  setenv("XDG_CONFIG_HOME", profile.c_str(), 1);
  const std::string state_home = argc == 4 ? argv[2] : profile + "/state";
  setenv("XDG_STATE_HOME", state_home.c_str(), 1);
  const auto history_file = std::filesystem::path(state_home) / "natsc/latin-selections.sqlite3";
  char name[] = "natsc-lexical-smoke";
  char disable[] = "--disable=all";
  char enable[] = "--enable=natsclatin,spell,testfrontend";
  char* args[] = {name, disable, enable};
  fcitx::Instance instance(3, args);
  instance.addonManager().registerDefaultLoader(nullptr);
  bool completed = false;
  fcitx::EventDispatcher dispatcher;
  dispatcher.attach(&instance.eventLoop());
  dispatcher.schedule([&] {
    fcitx::RawConfig hotkeys;
    hotkeys.setValueByPath("Hotkey/EnumerateForwardKeys/0", "Control+Shift+space");
    instance.globalConfig().load(hotkeys, true);
    Check(instance.globalConfig().enumerateForwardKeys() == fcitx::KeyList{fcitx::Key("Control+Shift+space")});
    std::filesystem::remove(root / "share/fcitx5/inputmethod/natsc-latin-zz.conf");
    std::filesystem::remove(root / "share/fcitx5/inputmethod/natsc-latin-xx.conf");
    auto group = instance.inputMethodManager().currentGroup();
    group.inputMethodList().clear();
    for (const auto* id : {"natsc-latin-en", "natsc-latin-fr", "natsc-latin-de", "natsc-latin-hu", "natsc-latin-zz", "natsc-latin-xx"}) group.inputMethodList().emplace_back(id);
    group.setDefaultInputMethod("natsc-latin-en");
    instance.inputMethodManager().setGroup(std::move(group));
    auto* frontend = instance.addonManager().addon("testfrontend");
    Check(frontend);
    const auto uuid = frontend->call<fcitx::ITestFrontend::createInputContext>("natsc-lexical-smoke");
    auto* ic = instance.inputContextManager().findByUUID(uuid);
    Check(ic);
    const auto normal = fcitx::CapabilityFlags(fcitx::CapabilityFlag::Preedit);
    ic->setCapabilityFlags(normal);
    ic->focusIn();
    auto key = [&](const fcitx::Key& value) {
      const bool accepted = frontend->call<fcitx::ITestFrontend::sendKeyEvent>(uuid, value, false);
      frontend->call<fcitx::ITestFrontend::sendKeyEvent>(uuid, value, true);
      return accepted;
    };
    auto type = [&](const std::string& text) {
      for (size_t index = 0; index < text.size();) {
        utf8proc_int32_t codepoint = 0;
        const auto size = utf8proc_iterate(reinterpret_cast<const utf8proc_uint8_t*>(text.data() + index),
                                          static_cast<utf8proc_ssize_t>(text.size() - index), &codepoint);
        Check(size > 0);
        key(fcitx::Key(fcitx::Key::keySymFromUnicode(codepoint)));
        index += static_cast<size_t>(size);
      }
    };
    auto language = [&](const std::string& id) {
      key(fcitx::Key("Escape"));
      instance.setCurrentInputMethod(ic, id, true);
      Check(instance.inputMethod(ic) == id);
      Check(ic->inputPanel().clientPreedit().empty());
    };
    auto expect = [&](std::string text) { frontend->call<fcitx::ITestFrontend::pushCommitExpectation>(std::move(text)); };
    auto choose = [&](const std::string& word) {
      const auto values = Candidates(ic);
      auto found = std::find(values.begin(), values.end(), word);
      if (found == values.end()) {
        std::cerr << "missing candidate " << word << ":";
        for (const auto& value : values) std::cerr << " " << value;
        std::cerr << std::endl;
      }
      Check(found != values.end());
      expect(word + " ");
      const auto index = std::distance(values.begin(), found) + 1;
      Check(key(fcitx::Key("Alt+" + std::to_string(index))));
      Check(ic->inputPanel().clientPreedit().empty());
    };

    language("natsc-latin-en");
    for (const auto* value : {"c", "o", "m", "p", "Tab", "space"}) Check(!key(fcitx::Key(value)));
    Check(Candidates(ic).empty() && ic->inputPanel().clientPreedit().empty());
    if (argc == 2) Check(!std::filesystem::exists(history_file));
    auto* engine = instance.addonManager().addon("natsclatin");
    Check(engine);
    auto enable = [&](bool enabled) {
      std::filesystem::create_directories(std::filesystem::path(profile) / "natsc");
      std::ofstream file(std::filesystem::path(profile) / "natsc/ui.ini");
      for (const auto* code : {"en", "fr", "de", "hu"})
        file << "[Latin_" << code << "]\nEnabled=" << (enabled ? "true" : "false") << '\n';
      file.close();
      engine->reloadConfig();
    };
    auto features = [&](const std::string& code, bool completion, bool spelling, bool prediction, bool learning = false) {
      std::filesystem::create_directories(std::filesystem::path(profile) / "natsc");
      std::ofstream file(std::filesystem::path(profile) / "natsc/ui.ini");
      file << "[Latin_" << code << "]\nEnabled=true\nCompletion=" << (completion ? "true" : "false")
           << "\nSpelling=" << (spelling ? "true" : "false") << "\nPrediction=" << (prediction ? "true" : "false")
           << "\nLearning=" << (learning ? "true" : "false") << "\n";
      file.close();
      engine->reloadConfig();
    };
    for (const auto* code : {"en", "fr", "de", "hu"}) {
      features(code, true, false, false);
      for (const auto* other : {"en", "fr", "de", "hu"}) {
        if (std::string(code) == other) continue;
        language(std::string("natsc-latin-") + other);
        Check(!key(fcitx::Key("a")) && Candidates(ic).empty());
      }
    }
    language("natsc-latin-en");
    features("en", true, false, false);
    type("comp");
    std::ofstream(std::filesystem::path(profile) / "natsc/ui.ini", std::ios::app) << "[Latin_fr]\nEnabled=true\n";
    engine->reloadConfig();
    Check(ic->inputPanel().clientPreedit().toString() == "comp" && !Candidates(ic).empty());
    key(fcitx::Key("Escape"));
    language("natsc-latin-fr");
    features("fr", true, false, false);
    type("bon");
    Check(!Candidates(ic).empty());
    choose(Candidates(ic).front());
    if (argc == 2) Check(!std::filesystem::exists(history_file));
    key(fcitx::Key("Escape"));
    type("bonjor");
    const auto uncorrected = Candidates(ic);
    Check(std::find(uncorrected.begin(), uncorrected.end(), "bonjour") == uncorrected.end());
    key(fcitx::Key("Escape"));
    features("fr", false, true, false);
    type("bonjor");
    const auto corrected = Candidates(ic);
    Check(std::find(corrected.begin(), corrected.end(), "bonjour") != corrected.end());
    key(fcitx::Key("Escape"));
    type("bon");
    Check(Candidates(ic).empty());
    key(fcitx::Key("Escape"));
    language("natsc-latin-en");
    features("en", false, true, false);
    type("english");
    Check(Candidates(ic).empty());
    key(fcitx::Key("Escape"));
    language("natsc-latin-en");
    features("en", false, false, true);
    const auto [only_context, only_next] = Prediction(root / "share/fcitx5/natsc-latin/en.sqlite3");
    type(only_context);
    Check(Candidates(ic).empty());
    expect(only_context + " ");
    key(fcitx::Key("space"));
    Check(!Candidates(ic).empty());
    type(only_next.substr(0, 1));
    Check(Candidates(ic).empty());
    key(fcitx::Key("Escape"));
    features("en", false, false, false);
    Check(!key(fcitx::Key("a")));
    if (argc == 2) Check(!std::filesystem::exists(history_file));
    std::cout << "independent language/completion/spelling/prediction/learning controls" << std::endl;
    enable(true);
    type("comp");
    Check(!Candidates(ic).empty());
    auto disabled_candidates = ic->inputPanel().candidateList();
    expect("comp");
    enable(false);
    Check(Candidates(ic).empty() && ic->inputPanel().clientPreedit().empty());
    disabled_candidates->candidate(0).select(ic);
    Check(!key(fcitx::Key("x")));
    Check(Candidates(ic).empty());
    if (argc == 2) Check(SelectionCount(history_file) == 0);
    enable(true);
    std::cout << "default off, live enable/disable, literal flush and stale-candidate rejection" << std::endl;

    const auto started = std::chrono::steady_clock::now();
    for (const auto& [code, prefix] : std::vector<std::pair<std::string, std::string>>{
             {"en", "comp"}, {"fr", "bon"}, {"de", "str"}, {"hu", "sz"}}) {
      language("natsc-latin-" + code);
      type(prefix);
      const auto values = Candidates(ic);
      Check(values.size() >= 2);
      if (argc == 4 && std::string(argv[3]) == "--verify-learning") {
        Check(values.front() == LearnedFirst(history_file, code, prefix));
      } else {
        const auto selected = values[1];
        choose(selected);
        language("natsc-latin-" + code);
        type(prefix);
        Check(Candidates(ic).front() == (argc == 2 ? selected : values.front()));
      }
    }
    if (argc == 4) {
      key(fcitx::Key("Escape"));
      frontend->call<fcitx::ITestFrontend::destroyInputContext>(uuid);
      completed = true;
      std::cout << (std::string(argv[3]) == "--verify-learning"
          ? "four-language selected candidate ranking survives Fcitx process restart: OK"
          : "four-language normal completion/selection survives corrupt history: OK") << std::endl;
      instance.exit();
      return;
    }
    std::cout << "four-language explicit selection promotes lower-ranked candidate: OK" << std::endl;
    language("natsc-latin-en");
    type("hel");
    Check(ic->inputPanel().clientPreedit().toString() == "hel");
    const auto english = Candidates(ic);
    Check(!english.empty() && PrefixMatches(english.front(), "hel"));
    expect(english.front() + " ");
    Check(key(fcitx::Key("Tab")));

    language("natsc-latin-en");
    type("hellp");
    choose("hello");
    language("natsc-latin-en");
    type("hellp");
    const auto before_literal_count = SelectionCount(history_file);
    expect("hellp ");
    Check(key(fcitx::Key("space"))); // Literal Space never silently autocorrects.
    Check(SelectionCount(history_file) == before_literal_count);
    language("natsc-latin-en");
    type("literal");
    const auto before_enter_count = SelectionCount(history_file);
    expect("literal");
    Check(key(fcitx::Key("Return")));
    Check(SelectionCount(history_file) == before_enter_count);

    for (const auto* code : {"en", "fr", "de", "hu"}) {
      language(std::string("natsc-latin-") + code);
      const auto [context, next] = Prediction(root / "share/fcitx5/natsc-latin" / (std::string(code) + ".sqlite3"));
      type(context);
      expect(context + " ");
      Check(key(fcitx::Key("space")));
      Check(ic->inputPanel().clientPreedit().empty());
      choose(next);
      std::cout << code << " next-word: " << context << " -> " << next << std::endl;
    }
    for (const auto& [code, prefix, typo, corrected] : std::vector<std::tuple<std::string, std::string, std::string, std::string>>{
             {"de", "über", "deutschh", "deutsch"}, {"hu", "kösz", "magyaar", "magyar"}}) {
      language("natsc-latin-" + code);
      type(prefix);
      Check(ic->inputPanel().clientPreedit().toString() == prefix);
      Check(!Candidates(ic).empty() && PrefixMatches(Candidates(ic).front(), prefix));
      choose(Candidates(ic).front());
      language("natsc-latin-" + code);
      type(typo);
      choose(corrected);
      std::cout << code << " prefix/spelling: " << prefix << "/" << typo << " -> " << corrected << std::endl;
    }
    language("natsc-latin-de");
    type("straß");
    choose("Straße");
    language("natsc-latin-de");
    type("groß");
    choose("groß");
    language("natsc-latin-de");
    type("Grüse");
    choose("Grüße");
    language("natsc-latin-de");
    type("Grüße");
    Check(ic->inputPanel().clientPreedit().toString() == "Grüße");
    expect("Grüße ");
    Check(key(fcitx::Key("space")));
    language("natsc-latin-hu");
    type("tű");
    choose("tűnik");
    language("natsc-latin-hu");
    type("idő");
    choose("idő");
    language("natsc-latin-hu");
    type("tűrő");
    Check(ic->inputPanel().clientPreedit().toString() == "tűrő");
    Check(key(fcitx::Key("BackSpace")));
    Check(ic->inputPanel().clientPreedit().toString() == "tűr");
    type("ő");
    expect("tűrő ");
    Check(key(fcitx::Key("space")));

    language("natsc-latin-de");
    type("über");
    const auto german_candidates = ic->inputPanel().candidateList();
    Check(german_candidates && !german_candidates->empty());
    expect("über");
    Check(key(fcitx::Key("Control+Shift+space")));
    Check(instance.inputMethod(ic) == "natsc-latin-hu");
    Check(ic->inputPanel().clientPreedit().empty() && Candidates(ic).empty());
    german_candidates->candidate(0).select(ic);
    Check(ic->inputPanel().clientPreedit().empty() && Candidates(ic).empty());
    type("kösz");
    Check(!Candidates(ic).empty() && PrefixMatches(Candidates(ic).front(), "kösz"));
    std::cout << "de -> hu hotkey switch: literal commit once, old candidates rejected" << std::endl;
    language("natsc-latin-fr");
    type("bonjor");
    choose("bonjour");
    language("natsc-latin-fr");
    type("éco");
    Check(ic->inputPanel().clientPreedit().toString() == "éco");
    Check(!Candidates(ic).empty());
    Check(key(fcitx::Key("BackSpace")));
    Check(ic->inputPanel().clientPreedit().toString() == "éc");
    language("natsc-latin-en");
    type("Hel");
    Check(!Candidates(ic).empty() && Candidates(ic).front().starts_with("Hel"));
    const auto stale = ic->inputPanel().candidateList();
    const auto before_stale_count = SelectionCount(history_file);
    key(fcitx::Key("Escape"));
    stale->candidate(0).select(ic);
    Check(SelectionCount(history_file) == before_stale_count);
    Check(ic->inputPanel().clientPreedit().empty() && Candidates(ic).empty());
    type("HEL");
    Check(!Candidates(ic).empty() && Candidates(ic).front().starts_with("HEL"));

    language("natsc-latin-en");
    const auto [switch_context, switch_next] = Prediction(root / "share/fcitx5/natsc-latin/en.sqlite3");
    type(switch_context);
    expect(switch_context + " ");
    Check(key(fcitx::Key("space")));
    const auto switch_prefix = switch_next.substr(0, 1);
    type(switch_prefix);
    const auto old_language_candidates = ic->inputPanel().candidateList();
    Check(old_language_candidates && !old_language_candidates->empty());
    expect(switch_prefix);
    instance.setCurrentInputMethod(ic, "natsc-latin-fr", true); // No Escape: switch must flush and reset itself.
    Check(instance.inputMethod(ic) == "natsc-latin-fr");
    Check(ic->inputPanel().clientPreedit().empty() && Candidates(ic).empty());
    old_language_candidates->candidate(0).select(ic);
    Check(ic->inputPanel().clientPreedit().empty() && Candidates(ic).empty());
    type("bonj");
    Check(!Candidates(ic).empty() && PrefixMatches(Candidates(ic).front(), "bonj"));
    std::cout << "active preedit/context language switch: literal commit once, old candidates rejected" << std::endl;
    language("natsc-latin-en");
    type("hel");

    for (const auto flag : {fcitx::CapabilityFlag::Password, fcitx::CapabilityFlag::Sensitive,
                           fcitx::CapabilityFlag::NoSpellCheck}) {
      const auto before_private = ic->inputPanel().candidateList();
      const auto before_private_count = SelectionCount(history_file);
      ic->setCapabilityFlags(normal | flag);
      Check(ic->inputPanel().clientPreedit().empty() && Candidates(ic).empty());
      before_private->candidate(0).select(ic);
      Check(ic->inputPanel().clientPreedit().empty() && Candidates(ic).empty());
      Check(!key(fcitx::Key("a")));
      Check(SelectionCount(history_file) == before_private_count);
      Check(ic->inputPanel().clientPreedit().empty() && Candidates(ic).empty());
      ic->setCapabilityFlags(normal);
      type("hel");
    }
    language("natsc-latin-fr");
    Check(Candidates(ic).empty());
    type("café");
    Check(!Candidates(ic).empty());
    key(fcitx::Key("Escape"));
    type("café");
    const auto before_focus_count = SelectionCount(history_file);
    expect("café");
    ic->focusOut();
    Check(SelectionCount(history_file) == before_focus_count);
    Check(ic->inputPanel().clientPreedit().empty() && Candidates(ic).empty());
    ic->focusIn();
    Check(Candidates(ic).empty());
    const auto before_disable_count = SelectionCount(history_file);
    Check(before_disable_count > 0);
    enable(false);
    for (const auto* code : {"en", "fr", "de", "hu"}) {
      language(std::string("natsc-latin-") + code);
      Check(!key(fcitx::Key("a")));
      Check(Candidates(ic).empty() && ic->inputPanel().clientPreedit().empty());
    }
    Check(SelectionCount(history_file) == before_disable_count);
    enable(true);
    language("natsc-latin-zz");
    Check(!key(fcitx::Key("a")));
    Check(ic->inputPanel().clientPreedit().empty() && Candidates(ic).empty());

    // High #2: modifier and lock keys never mutate or flush buffer/context.
    language("natsc-latin-en");
    type("comp");
    const auto alt_expected = Candidates(ic).front();
    Check(!alt_expected.empty());
    Check(!frontend->call<fcitx::ITestFrontend::sendKeyEvent>(uuid, fcitx::Key(FcitxKey_Alt_L), false));
    Check(ic->inputPanel().clientPreedit().toString() == "comp" && Candidates(ic).front() == alt_expected);
    expect(alt_expected + " ");
    Check(key(fcitx::Key("Alt+1")));
    frontend->call<fcitx::ITestFrontend::sendKeyEvent>(uuid, fcitx::Key(FcitxKey_Alt_L), true);

    language("natsc-latin-en");
    type("hel");
    Check(!key(fcitx::Key(FcitxKey_Shift_L)));
    Check(!key(fcitx::Key(FcitxKey_Caps_Lock)));
    Check(!key(fcitx::Key(FcitxKey_ISO_Level3_Shift)));
    Check(!key(fcitx::Key(FcitxKey_Mode_switch)));
    Check(!key(fcitx::Key(FcitxKey_ISO_Level3_Latch)));
    Check(ic->inputPanel().clientPreedit().toString() == "hel" && !Candidates(ic).empty());
    type("p");
    Check(ic->inputPanel().clientPreedit().toString() == "help");
    expect("help ");
    Check(key(fcitx::Key("space")));

    const auto [mod_ctx, mod_next] = Prediction(root / "share/fcitx5/natsc-latin/en.sqlite3");
    language("natsc-latin-en");
    type(mod_ctx);
    expect(mod_ctx + " ");
    Check(key(fcitx::Key("space")));
    const auto post_space_pred = Candidates(ic);
    Check(!post_space_pred.empty());
    Check(!key(fcitx::Key(FcitxKey_Shift_L)));
    Check(Candidates(ic) == post_space_pred);

    // Med #9: non-space printable ASCII delimiters clear next-word prediction.
    Check(!key(fcitx::Key("comma")));
    Check(Candidates(ic).empty());
    type(mod_ctx);
    expect(mod_ctx + " ");
    Check(key(fcitx::Key("space")));
    Check(!Candidates(ic).empty());
    Check(!key(fcitx::Key("slash")));
    Check(Candidates(ic).empty());
    type(mod_ctx);
    expect(mod_ctx + "/");
    Check(key(fcitx::Key("slash")));
    Check(Candidates(ic).empty());
    type(mod_ctx);
    expect(mod_ctx + " ");
    Check(key(fcitx::Key("space")));
    Check(!Candidates(ic).empty());
    Check(!key(fcitx::Key("1")));
    Check(Candidates(ic).empty());

    // High #3: dead-key, Multi_key compose, Escape cancelling compose, and non-word composed text.
    language("natsc-latin-fr");
    Check(key(fcitx::Key(FcitxKey_dead_circumflex)));
    Check(ic->inputPanel().clientPreedit().empty());
    Check(key(fcitx::Key("e")));
    Check(ic->inputPanel().clientPreedit().toString() == "ê" && !Candidates(ic).empty());
    Check(key(fcitx::Key("Escape")));
    Check(key(fcitx::Key(FcitxKey_dead_circumflex)));
    Check(key(fcitx::Key("Escape")));
    Check(key(fcitx::Key("e")));
    Check(ic->inputPanel().clientPreedit().toString() == "e");
    key(fcitx::Key("Escape"));
    type("caf");
    Check(key(fcitx::Key(FcitxKey_Multi_key)));
    Check(key(fcitx::Key(FcitxKey_apostrophe)));
    Check(key(fcitx::Key("e")));
    Check(ic->inputPanel().clientPreedit().toString() == "café" && !Candidates(ic).empty());
    expect("café");
    expect("©");
    Check(key(fcitx::Key(FcitxKey_Multi_key)));
    Check(key(fcitx::Key("o")));
    Check(key(fcitx::Key("c")));
    Check(ic->inputPanel().clientPreedit().empty() && Candidates(ic).empty());

    // Med #7: single uppercase letter + apostrophe must not force all-caps, unlike HEL.
    language("natsc-latin-en");
    type("I'");
    Check(!Candidates(ic).empty() && Candidates(ic).front() == "I'm");
    key(fcitx::Key("Escape"));
    type("HEL");
    Check(!Candidates(ic).empty() && Candidates(ic).front() == "HELP");
    language("natsc-latin-fr");
    type("L'");
    Check(!Candidates(ic).empty() && Candidates(ic).front() == "L'analyse");
    key(fcitx::Key("Escape"));
    type("C'");
    Check(!Candidates(ic).empty() && Candidates(ic).front() == "C’était");

    // Med #8: non-Preedit clients use inputPanel().preedit() and commit explicitly on focusOut.
    key(fcitx::Key("Escape"));
    ic->setCapabilityFlags(fcitx::CapabilityFlags{});
    language("natsc-latin-en");
    type("hel");
    Check(ic->inputPanel().clientPreedit().empty());
    Check(ic->inputPanel().preedit().toString() == "hel" && !Candidates(ic).empty());
    expect("hel");
    ic->focusOut();
    Check(ic->inputPanel().preedit().empty() && ic->inputPanel().clientPreedit().empty() && Candidates(ic).empty());
    ic->focusIn();
    ic->setCapabilityFlags(normal);

    // Med #11: Learning works with Completion=false, Spelling=true, Learning=true.
    features("en", false, true, false, true);
    language("natsc-latin-en");
    type("heloo");
    const auto spell_only_candidates = Candidates(ic);
    Check(spell_only_candidates.size() >= 2);
    const auto spell_learned = spell_only_candidates[1];
    choose(spell_learned);
    language("natsc-latin-en");
    type("heloo");
    Check(!Candidates(ic).empty() && Candidates(ic).front() == spell_learned);
    key(fcitx::Key("Escape"));
    enable(true);

    // Low #6: uppercase/all-caps spelling typos normalize valid lowercase history without corrupting lowercase lookup,
    // while preserving intrinsically capitalized nouns.
    language("natsc-latin-en");
    type("Englsh");
    choose("English");
    language("natsc-latin-en");
    type("ENGLSH");
    choose("ENGLISH");
    language("natsc-latin-en");
    type("englsh");
    Check(!Candidates(ic).empty() && Candidates(ic).front() == "english");
    language("natsc-latin-fr");
    type("Bonjor");
    choose("Bonjour");
    language("natsc-latin-fr");
    type("BONJOR");
    choose("BONJOUR");
    language("natsc-latin-fr");
    type("bonjor");
    Check(!Candidates(ic).empty() && Candidates(ic).front() == "bonjour");
    language("natsc-latin-de");
    type("Strase");
    choose("Straße");
    language("natsc-latin-de");
    type("strase");
    Check(!Candidates(ic).empty() && Candidates(ic).front() == "Straße");

    // Omitted L: İ and uncomposed combining marks do not poison SelectionHistory context.
    language("natsc-latin-en");
    const auto [hist_ctx, hist_next] = Prediction(root / "share/fcitx5/natsc-latin/en.sqlite3");
    type(hist_ctx);
    expect(hist_ctx + " ");
    Check(key(fcitx::Key("space")));
    const auto hist_preds = Candidates(ic);
    Check(hist_preds.size() >= 2);
    const auto hist_chosen = hist_preds[1];
    choose(hist_chosen);
    key(fcitx::Key("Escape"));
    const auto before_invalid_ctx = SelectionCount(history_file);
    for (const std::string invalid_word : {"İ", "q\u0301"}) {
      type(invalid_word);
      expect(invalid_word + " ");
      Check(key(fcitx::Key("space")));
      type(hist_ctx);
      expect(hist_ctx + " ");
      Check(key(fcitx::Key("space")));
      Check(!Candidates(ic).empty() && Candidates(ic).front() == hist_chosen);
      choose(hist_chosen);
    }
    Check(SelectionCount(history_file) == before_invalid_ctx + 2);
    key(fcitx::Key("Escape"));

    // Low #9: dynamic Latin_<lang> loading from ui.ini.
    std::ofstream(std::filesystem::path(profile) / "natsc/ui.ini", std::ios::app) << "[Latin_xx]\nEnabled=true\n";
    engine->reloadConfig();
    language("natsc-latin-xx");
    type("sal");
    Check(!Candidates(ic).empty() && Candidates(ic).front() == "salut");
    key(fcitx::Key("Escape"));
    enable(true);

    frontend->call<fcitx::ITestFrontend::destroyInputContext>(uuid);
    const auto elapsed = std::chrono::duration_cast<std::chrono::milliseconds>(std::chrono::steady_clock::now() - started).count();
    std::cout << "completion/correction/prediction/selection/privacy/reset/fallback: OK; elapsed_ms=" << elapsed << std::endl;
    completed = true;
    instance.exit();
  });
  const int result = instance.exec();
  Check(completed);
  if (argc == 2) {
    const auto unavailable_state = std::filesystem::path(profile) / "corrupt-state";
    const auto corrupt_file = unavailable_state / "natsc/latin-selections.sqlite3";
    std::filesystem::create_directories(corrupt_file.parent_path());
    std::ofstream(corrupt_file) << "preserve malformed history";
    for (const auto& [state, mode] : std::vector<std::pair<std::string, std::string>>{
             {state_home, "--verify-learning"}, {unavailable_state.string(), "--unavailable-learning"}}) {
      const pid_t child = fork();
      Check(child >= 0);
      if (child == 0) {
        execl(argv[0], argv[0], root.c_str(), state.c_str(), mode.c_str(), nullptr);
        _exit(127);
      }
      int status = 0;
      Check(waitpid(child, &status, 0) == child && WIFEXITED(status) && WEXITSTATUS(status) == 0);
    }
    std::ifstream preserved(corrupt_file);
    const std::string contents((std::istreambuf_iterator<char>(preserved)), {});
    Check(contents == "preserve malformed history");
    std::filesystem::remove(custom_model);
  }
  return result;
}
