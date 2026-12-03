#include <fcitx-module/testfrontend/testfrontend_public.h>
#include <fcitx-utils/eventdispatcher.h>
#include <fcitx-utils/testing.h>
#include <fcitx/addonmanager.h>
#include <fcitx/candidatelist.h>
#include <fcitx/inputcontextmanager.h>
#include <fcitx/inputmethodgroup.h>
#include <fcitx/inputmethodmanager.h>
#include <fcitx/inputpanel.h>
#include <fcitx/instance.h>

#include <algorithm>
#include <cerrno>
#include <cstdlib>
#include <filesystem>
#include <iomanip>
#include <iostream>
#include <source_location>
#include <string>
#include <vector>
#include <sys/wait.h>
#include <unistd.h>

#ifndef NATSC_SYSTEM_FCITX5_LIBDIR
#define NATSC_SYSTEM_FCITX5_LIBDIR "/usr/lib/fcitx5"
#endif

namespace {
constexpr const char* kDictionaryReading = "なつすくじしょとうろく";
constexpr const char* kDictionaryWord = "検証用Natsc登録語";

void Check(bool condition, std::source_location where = std::source_location::current()) {
  if (!condition) {
    std::cerr << where.file_name() << ':' << where.line() << ": Japanese learning probe failed\n";
    std::exit(1);
  }
}

std::vector<std::string> Candidates(fcitx::InputContext* ic) {
  std::vector<std::string> words;
  const auto list = ic->inputPanel().candidateList();
  if (list) for (int i = 0; i < list->size(); ++i) words.push_back(list->candidate(i).text().toString());
  return words;
}

void Print(const std::string& phase, const std::string& preedit, const std::vector<std::string>& words) {
  std::cout << "RESULT {\"phase\":" << std::quoted(phase)
            << ",\"preedit\":" << std::quoted(preedit) << ",\"candidates\":[";
  for (size_t i = 0; i < words.size(); ++i) {
    if (i) std::cout << ',';
    std::cout << std::quoted(words[i]);
  }
  std::cout << "]}" << std::endl;
}

void DictionaryCommand(const std::string& executable, const char* action) {
  const auto pid = fork();
  Check(pid >= 0);
  if (pid == 0) {
    execl(executable.c_str(), executable.c_str(), action, kDictionaryReading, kDictionaryWord, nullptr);
    _exit(127);
  }
  int status = 0;
  while (waitpid(pid, &status, 0) < 0) Check(errno == EINTR);
  Check(WIFEXITED(status) && WEXITSTATUS(status) == 0);
}
}  // namespace

// Each invocation is a separate Fcitx/Mozc process. Profiles are supplied by the caller.
int main(int argc, char** argv) {
  if (argc != 4 && argc != 5) {
    std::cerr << "usage: probe_japanese_learning ADDON_ROOT TEST_PROFILE ROMAJI [CANDIDATE]\n"
                 "       probe_japanese_learning ADDON_ROOT TEST_PROFILE --dictionary-command CLI\n";
    return 2;
  }
  const auto root = std::filesystem::absolute(argv[1]);
  const auto profile = std::filesystem::weakly_canonical(argv[2]);
  const bool dictionary_mode = argc == 5 && std::string(argv[3]) == "--dictionary-command";
  const std::string reading = dictionary_mode ? "natsusukujishotouroku" : argv[3];
  const std::string selected = argc == 5 && !dictionary_mode ? argv[4] : "";
  const auto dictionary_command = dictionary_mode ? std::filesystem::canonical(argv[4]).string() : "";
  // Test inputs are public synthetic examples; keep this utility off real profiles.
  Check(profile.string().starts_with((std::filesystem::current_path() / "build").string() + "/"));
  std::filesystem::create_directories(profile);
  fcitx::setupTestingEnvironment(
      root.string(),
      {(root / "addon").string(), NATSC_SYSTEM_FCITX5_LIBDIR},
      {(root / "share/fcitx5").string(), "/usr/share/fcitx5", "/usr/share/fcitx5/testing"});
  setenv("XDG_CONFIG_HOME", profile.c_str(), 1);
  char name[] = "natsc-japanese-learning-probe";
  char disable[] = "--disable=all";
  char enable[] = "--enable=natsc,testfrontend";
  char* args[] = {name, disable, enable};
  fcitx::Instance instance(3, args);
  instance.addonManager().registerDefaultLoader(nullptr);
  bool finished = false;
  fcitx::EventDispatcher dispatcher;
  dispatcher.attach(&instance.eventLoop());
  dispatcher.schedule([&] {
    auto group = instance.inputMethodManager().currentGroup();
    group.inputMethodList().clear();
    group.inputMethodList().emplace_back("natsc");
    group.setDefaultInputMethod("natsc");
    instance.inputMethodManager().setGroup(std::move(group));
    auto* frontend = instance.addonManager().addon("testfrontend");
    Check(frontend);
    const auto uuid = frontend->call<fcitx::ITestFrontend::createInputContext>("natsc-japanese-learning-probe");
    auto* ic = instance.inputContextManager().findByUUID(uuid);
    Check(ic);
    ic->setCapabilityFlags(fcitx::CapabilityFlags(fcitx::CapabilityFlag::Preedit));
    ic->focusIn();
    instance.setCurrentInputMethod(ic, "natsc", true);
    auto key = [&](const std::string& value) {
      const bool accepted = frontend->call<fcitx::ITestFrontend::sendKeyEvent>(uuid, fcitx::Key(value), false);
      frontend->call<fcitx::ITestFrontend::sendKeyEvent>(uuid, fcitx::Key(value), true);
      return accepted;
    };
    auto convert = [&](const std::string& phase, const std::string& input) {
      for (char ch : input) Check(key(std::string(1, ch)));
      Check(!ic->inputPanel().clientPreedit().empty());
      Check(key("space"));
      const auto visible = ic->inputPanel().clientPreedit().toString();
      if (Candidates(ic).empty()) Check(key("space"));
      auto words = Candidates(ic);
      Check(!words.empty());
      Print(phase, visible, words);
    };
    auto select = [&](const std::string& chosen) {
      bool found = false;
      for (int page = 0; page < 8 && !found; ++page) {
        const auto list = ic->inputPanel().candidateList();
        for (int index = 0; list && index < list->size(); ++index) {
          if (list->candidate(index).text().toString() != chosen) continue;
          frontend->call<fcitx::ITestFrontend::pushCommitExpectation>(chosen);
          list->candidate(index).select(ic);
          if (!ic->inputPanel().clientPreedit().empty()) Check(key("Return"));
          Check(ic->inputPanel().clientPreedit().empty());
          found = true;
          break;
        }
        if (!found) Check(key("Next"));
      }
      Check(found);
    };
    auto cancel = [&] {
      key("Escape");
      key("Escape");
      Check(ic->inputPanel().clientPreedit().empty());
    };
    if (dictionary_mode) {
      convert("before_pending_selection", "koushou");
      Check(Candidates(ic).front() != "公証");
      select("公証");
      convert("after_pending_selection", "koushou");
      Check(Candidates(ic).front() == "公証");
      cancel();
      const auto history_file = profile / "natsc/.history.db";
      Check(!std::filesystem::exists(history_file));
      const auto save_fault = profile / "natsc/.history.db.tmp";
      Check(std::filesystem::create_directory(save_fault));
      instance.save();
      convert("after_failed_history_save", "koushou");
      Check(Candidates(ic).front() == "公証");
      Check(!std::filesystem::exists(history_file));
      cancel();
      auto registered = [&] {
        const auto words = Candidates(ic);
        return std::find(words.begin(), words.end(), kDictionaryWord) != words.end();
      };
      convert("before_dictionary_add", reading);
      Check(!registered());
      cancel();
      // The failed history save must not let dictionary reload erase memory.
      DictionaryCommand(dictionary_command, "add");
      convert("after_dictionary_add", reading);
      Check(registered());
      cancel();
      DictionaryCommand(dictionary_command, "remove");
      convert("after_dictionary_remove", reading);
      Check(!registered());
      cancel();
      convert("after_dictionary_reload_learning", "koushou");
      Check(Candidates(ic).front() == "公証");
      Check(!std::filesystem::exists(history_file));
      Check(std::filesystem::remove(save_fault));
    } else {
      convert("before", reading);
      if (!selected.empty()) {
        Check(Candidates(ic).front() != selected);
        select(selected);
        convert("after_selection", reading);
        Check(Candidates(ic).front() == selected);
      }
    }
    cancel();
    instance.save();  // MozcEngine::save invokes SYNC_DATA and waits for saver tasks.
    if (dictionary_mode) {
      const auto history_file = profile / "natsc/.history.db";
      Check(std::filesystem::is_regular_file(history_file) && std::filesystem::file_size(history_file) > 0);
    }
    frontend->call<fcitx::ITestFrontend::destroyInputContext>(uuid);
    finished = true;
    instance.exit();
  });
  const int status = instance.exec();
  Check(finished);
  return status;
}
