#include <fcitx-utils/event.h>
#include <fcitx-utils/eventdispatcher.h>
#include <fcitx-utils/testing.h>
#include <fcitx-utils/utf8.h>
#include <fcitx/addonmanager.h>
#include <fcitx/inputcontextmanager.h>
#include <fcitx/inputmethodgroup.h>
#include <fcitx/inputmethodmanager.h>
#include <fcitx/inputpanel.h>
#include <fcitx/userinterfacemanager.h>
#include <fcitx/inputmethodengine.h>
#include <fcitx/action.h>
#include <fcitx/candidatelist.h>
#include <fcitx-utils/signals.h>
#include <fstream>
#include <fcitx/instance.h>
#include <fcitx-module/testfrontend/testfrontend_public.h>

#include <chrono>
#include <cstdlib>
#include <filesystem>
#include <iostream>
#include <memory>
#include <string>
#include <system_error>
#include <tuple>
#include <vector>

#ifndef NATSC_SYSTEM_FCITX5_LIBDIR
#define NATSC_SYSTEM_FCITX5_LIBDIR "/usr/lib/fcitx5"
#endif

namespace {
void Check(bool condition, const char* expr, int line) {
  if (!condition) {
    std::cerr << "Check failed at tests/smoke_fcitx.cc:" << line << ": " << expr << std::endl;
    std::abort();
  }
}
}  // namespace

#define NATSC_CHECK(expr) Check(static_cast<bool>(expr), #expr, __LINE__)

int main(int argc, char** argv) {
  NATSC_CHECK(argc == 2 || argc == 3);
  const bool paper = argc == 3 && std::string(argv[2]) == "--ai-paper";
  const bool paced = argc == 3 && std::string(argv[2]) == "--ai-paced";
  const bool ai = paper || paced || (argc == 3 && std::string(argv[2]) == "--ai");
  const auto root = std::filesystem::absolute(argv[1]);
  fcitx::setupTestingEnvironment(
      root.string(),
      {(root / "addon").string(), NATSC_SYSTEM_FCITX5_LIBDIR},
      {(root / "share/fcitx5").string(), "/usr/share/fcitx5", "/usr/share/fcitx5/testing"});
  std::string profile = (root / "profile-XXXXXX").string();
  const auto* created = mkdtemp(profile.data());
  NATSC_CHECK(created);
  struct ProfileCleanup {
    std::filesystem::path path;
    ~ProfileCleanup() {
      std::error_code error;
      std::filesystem::remove_all(path, error);
    }
  } profile_cleanup{profile};
  if (const char* config = std::getenv("NATSC_SMOKE_CONFIG")) {
    const auto directory = std::filesystem::path(profile) / "natsc";
    std::filesystem::create_directories(directory);
    std::filesystem::copy_file(config, directory / "config1.db");
  }
  setenv("XDG_CONFIG_HOME", profile.c_str(), 1);
  char name[] = "natsc-smoke";
  char disable[] = "--disable=all";
  char enable[] = "--enable=natsc,testfrontend,testim";
  char* args[] = {name, disable, enable};
  fcitx::Instance instance(3, args);
  instance.addonManager().registerDefaultLoader(nullptr);
  bool completed = false;
  std::string before_ai;
  auto input_started = std::chrono::steady_clock::now();
  double correction_elapsed_ms = -1;
  auto trace = instance.watchEvent(fcitx::EventType::InputContextUpdatePreedit,
      fcitx::EventWatcherPhase::PostInputMethod, [&](fcitx::Event& event) {
        auto& update = static_cast<fcitx::InputContextEvent&>(event);
        const auto visible = update.inputContext()->inputPanel().clientPreedit().toString();
        if (ai && before_ai.empty() && visible == (paper ? "神を切る" : "歯医者")) {
          before_ai = visible;
          std::cout << "before AI: " << before_ai << std::endl;
        }
        if (ai && correction_elapsed_ms < 0 &&
            visible == (paper ? "紙を切る" : "廃車")) {
          correction_elapsed_ms = std::chrono::duration<double, std::milli>(
              std::chrono::steady_clock::now() - input_started).count();
          std::cout << "AI correction elapsed_ms: " << correction_elapsed_ms << std::endl;
        }
      });
  std::unique_ptr<fcitx::EventSourceTime> typing, converted, unfocused, watchdog;
  const std::string keys = paper ? "kamiwokiru" : ai ? "haisha" : "kyouha";
  size_t key_index = 0;
  fcitx::EventDispatcher dispatcher;
  dispatcher.attach(&instance.eventLoop());
  dispatcher.schedule([&] {
    auto group = instance.inputMethodManager().currentGroup();
    group.inputMethodList().clear();
    group.inputMethodList().emplace_back("keyboard-us");
    group.inputMethodList().emplace_back("natsc");
    group.setDefaultInputMethod("natsc");
    instance.inputMethodManager().setGroup(std::move(group));
    auto* frontend = instance.addonManager().addon("testfrontend");
    NATSC_CHECK(frontend);
    const auto uuid = frontend->call<fcitx::ITestFrontend::createInputContext>("natsc-smoke");
    auto* ic = instance.inputContextManager().findByUUID(uuid);
    NATSC_CHECK(ic);
    ic->setCapabilityFlags(fcitx::CapabilityFlags(fcitx::CapabilityFlag::Preedit) |
                            fcitx::CapabilityFlag::SurroundingText);
    ic->focusIn();
    instance.setCurrentInputMethod(ic, "natsc", true);
    NATSC_CHECK(instance.inputMethod(ic) == "natsc");
    if (!ai) {
      NATSC_CHECK(!instance.userInterfaceManager().lookupAction("natsc-tool-add"));
      NATSC_CHECK(!instance.userInterfaceManager().lookupAction("natsc-tool-about"));
      int tool_updates = 0;
      int config_updates = 0;
      int dict_updates = 0;
      int mode_updates = 0;
      std::vector<fcitx::ScopedConnection> connections;
      auto track_update = [&](const char* name, int& count) {
        auto* action = instance.userInterfaceManager().lookupAction(name);
        NATSC_CHECK(action);
        connections.emplace_back(action->connect<fcitx::Action::Update>(
            [&](fcitx::InputContext* updated_ic) {
              if (updated_ic == ic) {
                ++count;
              }
            }));
      };
      track_update("natsc-tool", tool_updates);
      track_update("natsc-tool-config", config_updates);
      track_update("natsc-tool-dict", dict_updates);
      track_update("natsc-mode-alpha_half", mode_updates);
      auto* engine = instance.inputMethodEngine(ic);
      for (const auto* language : {"ja", "en", "ja"}) {
        { std::ofstream out(std::filesystem::path(profile) / "natsc/ui.ini");
          out << "[UI]\nLanguage=" << language << "\n"; }
        const int before_tool = tool_updates;
        const int before_config = config_updates;
        const int before_dict = dict_updates;
        const int before_mode = mode_updates;
        engine->reloadConfig();
        NATSC_CHECK(tool_updates > before_tool);
        NATSC_CHECK(config_updates > before_config);
        NATSC_CHECK(dict_updates > before_dict);
        NATSC_CHECK(mode_updates > before_mode);
        for (const auto& [name, japanese, english] : {
            std::tuple{"natsc-mode-alpha_half", "半角英数", "Half ASCII"},
            std::tuple{"natsc-mode-alpha_full", "全角英数", "Full ASCII"}}) {
          auto* action = instance.userInterfaceManager().lookupAction(name);
          NATSC_CHECK(action);
          const std::string expected = std::string(language) == "ja" ? japanese : english;
          NATSC_CHECK(action->shortText(ic) == expected);
          action->activate(ic);
          const auto* entry = instance.inputMethodManager().entry("natsc");
          NATSC_CHECK(entry && engine->subMode(*entry, *ic) == expected);
        }
      }
      auto* hiragana = instance.userInterfaceManager().lookupAction("natsc-mode-hiragana");
      NATSC_CHECK(hiragana);
      hiragana->activate(ic);
      std::cout << "PASS: ja/en menus match half/full ASCII actions after language reload" << std::endl;
      auto escape = [&] { return frontend->call<fcitx::ITestFrontend::sendKeyEvent>(uuid, fcitx::Key("Escape"), false); };
      fcitx::RawConfig option;
      const auto* natsc = instance.inputMethodManager().entry("natsc");
      auto mode = [&] { return engine->subMode(*natsc, *ic); };
      option.setValueByPath("EscapeDeactivates", "True");
      engine->setConfig(option);
      frontend->call<fcitx::ITestFrontend::sendKeyEvent>(uuid, fcitx::Key("a"), false);
      NATSC_CHECK(escape() && instance.inputMethod(ic) == "natsc");  // cancels the preedit only
      NATSC_CHECK(!escape() && instance.inputMethod(ic) == "keyboard-us");  // turns off, app still gets Esc
      instance.activate();  // what the Fcitx trigger key does
      NATSC_CHECK(instance.inputMethod(ic) == "natsc" && mode() == "ひらがな");
      option.setValueByPath("EscapeDeactivates", "False");
      engine->setConfig(option);
      NATSC_CHECK(!escape() && instance.inputMethod(ic) == "natsc");
      std::cout << "PASS: Escape turns the input method off only when enabled and idle" << std::endl;
      const auto base_flags = ic->capabilityFlags();
      for (char ch : std::string("kyou")) {
        NATSC_CHECK(frontend->call<fcitx::ITestFrontend::sendKeyEvent>(
            uuid, fcitx::Key(std::string(1, ch)), false));
        frontend->call<fcitx::ITestFrontend::sendKeyEvent>(
            uuid, fcitx::Key(std::string(1, ch)), true);
      }
      NATSC_CHECK(frontend->call<fcitx::ITestFrontend::sendKeyEvent>(
          uuid, fcitx::Key("space"), false));
      frontend->call<fcitx::ITestFrontend::sendKeyEvent>(
          uuid, fcitx::Key("space"), true);
      if (!ic->inputPanel().candidateList()) {
        NATSC_CHECK(frontend->call<fcitx::ITestFrontend::sendKeyEvent>(
            uuid, fcitx::Key("space"), false));
        frontend->call<fcitx::ITestFrontend::sendKeyEvent>(
            uuid, fcitx::Key("space"), true);
      }
      auto stale_candidates = ic->inputPanel().candidateList();
      NATSC_CHECK(!ic->inputPanel().clientPreedit().empty() && stale_candidates &&
             stale_candidates->size() > 0);
      ic->setCapabilityFlags(base_flags | fcitx::CapabilityFlag::Sensitive);
      NATSC_CHECK(ic->inputPanel().clientPreedit().empty());
      NATSC_CHECK(!ic->inputPanel().candidateList());
      stale_candidates->candidate(0).select(ic);
      NATSC_CHECK(ic->inputPanel().clientPreedit().empty());
      NATSC_CHECK(!ic->inputPanel().candidateList());
      NATSC_CHECK(!frontend->call<fcitx::ITestFrontend::sendKeyEvent>(
          uuid, fcitx::Key("a"), false));
      NATSC_CHECK(ic->inputPanel().clientPreedit().empty());
      ic->setCapabilityFlags(base_flags);
      std::cout << "PASS: dynamic Sensitive capability transition resets composition and blocks selection" << std::endl;

      auto send_ascii_text = [&](const std::string& text) {
        for (char ch : text) {
          const fcitx::Key key = (ch == ' ')
              ? fcitx::Key("space")
              : fcitx::Key(static_cast<fcitx::KeySym>(static_cast<unsigned char>(ch)));
          NATSC_CHECK(frontend->call<fcitx::ITestFrontend::sendKeyEvent>(uuid, key, false));
          frontend->call<fcitx::ITestFrontend::sendKeyEvent>(uuid, key, true);
        }
      };
      auto send_special = [&](const char* key_name) {
        NATSC_CHECK(frontend->call<fcitx::ITestFrontend::sendKeyEvent>(
            uuid, fcitx::Key(key_name), false));
        frontend->call<fcitx::ITestFrontend::sendKeyEvent>(
            uuid, fcitx::Key(key_name), true);
      };
      auto read_learning_file = [&]() {
        std::ifstream in(std::filesystem::path(profile) / "natsc/mixed_learning.tsv");
        return std::string((std::istreambuf_iterator<char>(in)),
                           std::istreambuf_iterator<char>());
      };

      // 1. Auto-mixed Japanese + English + Japanese
      send_ascii_text("kyouhagoogledekensaku");
      send_special("space");
      const auto mixed_preedit = ic->inputPanel().clientPreedit().toString();
      NATSC_CHECK(mixed_preedit == "今日はgoogleで検索");
      frontend->call<fcitx::ITestFrontend::pushCommitExpectation>(mixed_preedit);
      send_special("Return");
      NATSC_CHECK(ic->inputPanel().clientPreedit().empty());

      // 2. English sentence
      send_ascii_text("I want to go to the park");
      NATSC_CHECK(ic->inputPanel().clientPreedit().toString() == "I want to go to the park");
      frontend->call<fcitx::ITestFrontend::pushCommitExpectation>("I want to go to the park");
      send_special("Return");
      NATSC_CHECK(ic->inputPanel().clientPreedit().empty());

      // 3. F10 forces English and learns it across compositions
      send_ascii_text("sushi");
      send_special("F10");
      NATSC_CHECK(ic->inputPanel().clientPreedit().toString() == "sushi");
      frontend->call<fcitx::ITestFrontend::pushCommitExpectation>("sushi");
      send_special("Return");
      NATSC_CHECK(ic->inputPanel().clientPreedit().empty());
      NATSC_CHECK(read_learning_file().find("sushi\tEN\n") != std::string::npos);

      send_ascii_text("kyouhasushi");
      NATSC_CHECK(ic->inputPanel().clientPreedit().toString() == "今日はsushi");
      frontend->call<fcitx::ITestFrontend::pushCommitExpectation>("今日はsushi");
      send_special("Return");
      NATSC_CHECK(ic->inputPanel().clientPreedit().empty());

      // 4. F6 overrides back to Japanese and persists learning
      send_ascii_text("sushi");
      NATSC_CHECK(ic->inputPanel().clientPreedit().toString() == "sushi");
      send_special("F6");
      NATSC_CHECK(ic->inputPanel().clientPreedit().toString() == "すし");
      frontend->call<fcitx::ITestFrontend::pushCommitExpectation>("すし");
      send_special("Return");
      NATSC_CHECK(ic->inputPanel().clientPreedit().empty());
      NATSC_CHECK(read_learning_file().find("sushi\tJA\n") != std::string::npos);

      send_ascii_text("sushi");
      NATSC_CHECK(ic->inputPanel().clientPreedit().toString() == "すし");
      frontend->call<fcitx::ITestFrontend::pushCommitExpectation>("すし");
      send_special("Return");
      NATSC_CHECK(ic->inputPanel().clientPreedit().empty());

      // 5. Escape discards F10 without writing to learning store
      send_ascii_text("ramen");
      send_special("F10");
      NATSC_CHECK(ic->inputPanel().clientPreedit().toString() == "ramen");
      send_special("Escape");
      NATSC_CHECK(ic->inputPanel().clientPreedit().empty());
      NATSC_CHECK(read_learning_file().find("ramen") == std::string::npos);
      std::cout << "PASS: auto-mixed Japanese/English input and F10/F6 learning" << std::endl;
    }
    if (ai) {
      const std::string context = paper ? "折り紙の作り方です。" : "車が壊れたので";
      const auto cursor = fcitx::utf8::length(context);
      ic->surroundingText().setText(context, cursor, cursor);
    }
    if (paced) {
      typing = instance.eventLoop().addTimeEvent(CLOCK_MONOTONIC,
          fcitx::now(CLOCK_MONOTONIC) + 50000, 1,
          [&, frontend, uuid](fcitx::EventSourceTime* source, uint64_t) {
            const fcitx::Key key(std::string(1, keys[key_index++]));
            frontend->call<fcitx::ITestFrontend::sendKeyEvent>(uuid, key, false);
            frontend->call<fcitx::ITestFrontend::sendKeyEvent>(uuid, key, true);
            input_started = std::chrono::steady_clock::now();
            if (key_index < keys.size()) {
              source->setTime(fcitx::now(CLOCK_MONOTONIC) + 50000);
              source->setOneShot();
            }
            return true;
          });
      typing->setOneShot();
    } else {
      for (char ch : keys) {
        frontend->call<fcitx::ITestFrontend::sendKeyEvent>(uuid, fcitx::Key(std::string(1, ch)), false);
        frontend->call<fcitx::ITestFrontend::sendKeyEvent>(uuid, fcitx::Key(std::string(1, ch)), true);
      }
    }
    input_started = std::chrono::steady_clock::now();
    converted = instance.eventLoop().addTimeEvent(CLOCK_MONOTONIC,
        fcitx::now(CLOCK_MONOTONIC) + (ai ? 1800000 : 600000) +
            (paced ? keys.size() * 50000 : 0), 0,
        [&, frontend, uuid, ic](fcitx::EventSourceTime*, uint64_t) {
          const auto visible = ic->inputPanel().clientPreedit().toString();
          std::cout << "live preedit: " << visible << std::endl;
          NATSC_CHECK(visible == (paper ? "紙を切る" : ai ? "廃車" : "今日は"));
          if (ai) {
            NATSC_CHECK(!before_ai.empty() && before_ai != visible);
            NATSC_CHECK(correction_elapsed_ms >= 0);
          }
          frontend->call<fcitx::ITestFrontend::pushCommitExpectation>(visible);
          frontend->call<fcitx::ITestFrontend::sendKeyEvent>(uuid, fcitx::Key("Return"), false);
          NATSC_CHECK(ic->inputPanel().clientPreedit().empty());
          for (char ch : std::string("ashita")) {
            frontend->call<fcitx::ITestFrontend::sendKeyEvent>(uuid, fcitx::Key(std::string(1, ch)), false);
          }
          frontend->call<fcitx::ITestFrontend::pushCommitExpectation>(
              ic->inputPanel().clientPreedit().toString());
          ic->focusOut();
          unfocused = instance.eventLoop().addTimeEvent(CLOCK_MONOTONIC,
              fcitx::now(CLOCK_MONOTONIC) + 600000, 0,
              [&, frontend, uuid, ic](fcitx::EventSourceTime*, uint64_t) {
                NATSC_CHECK(ic->inputPanel().clientPreedit().empty());
                frontend->call<fcitx::ITestFrontend::destroyInputContext>(uuid);
                std::cout << "commit and focus cancellation: OK" << std::endl;
                completed = true;
                instance.exit();
                return false;
              });
          return false;
        });
  });
  watchdog = instance.eventLoop().addTimeEvent(CLOCK_MONOTONIC,
      fcitx::now(CLOCK_MONOTONIC) + 15000000, 0,
      [](fcitx::EventSourceTime*, uint64_t) { std::abort(); return false; });
  const int result = instance.exec();
  NATSC_CHECK(completed);
  return result;
}
