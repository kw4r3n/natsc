#include <fcitx-utils/misc.h>
#include <algorithm>
#include <chrono>
#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <memory>
#include <optional>
#include <string>
#include <thread>
#include <vector>
#include "base/system_util.h"
#include "config/config_handler.h"
#include "dictionary/user_dictionary_storage.h"
#include "protocol/candidate_window.pb.h"
#include "protocol/commands.pb.h"
#include "protocol/config.pb.h"
#include "protocol/user_dictionary_storage.pb.h"
#include "testing/gunit.h"
#include "testing/mozctest.h"
#include "unix/fcitx5/mozc_direct_client.h"
#include "unix/fcitx5/natsc_ui_language.h"

namespace fcitx {
namespace {

// GetSessionHandler() caches the user profile directory once per process, so
// tests in this suite share one isolated temporary profile directory.
class NatscSettingsClientTest : public ::testing::Test {
 protected:
  static void SetUpTestSuite() {
    temp_dir_ = std::make_unique<mozc::TempDirectory>(
        mozc::testing::MakeTempDirectoryOrDie());
    mozc::SystemUtil::SetUserProfileDirectory(temp_dir_->path());
  }

  static void TearDownTestSuite() { temp_dir_.reset(); }

 private:
  static inline std::unique_ptr<mozc::TempDirectory> temp_dir_;
};

std::vector<std::string> ConvertCandidates(MozcDirectClient& client,
                                           const std::string& romaji) {
  mozc::commands::Output output;
  mozc::commands::SessionCommand mode_command;
  mode_command.set_type(mozc::commands::SessionCommand::SWITCH_COMPOSITION_MODE);
  mode_command.set_composition_mode(mozc::commands::HIRAGANA);
  EXPECT_TRUE(client.SendCommand(mode_command, &output));

  for (char ch : romaji) {
    mozc::commands::KeyEvent key;
    key.set_key_code(ch);
    EXPECT_TRUE(client.SendKeyWithContext(
        key, mozc::commands::Context::default_instance(), &output));
  }

  mozc::commands::KeyEvent space;
  space.set_special_key(mozc::commands::KeyEvent::SPACE);
  EXPECT_TRUE(client.SendKeyWithContext(
      space, mozc::commands::Context::default_instance(), &output));
  if (output.candidate_window().candidate_size() == 0) {
    EXPECT_TRUE(client.SendKeyWithContext(
        space, mozc::commands::Context::default_instance(), &output));
  }

  std::vector<std::string> words;
  for (const auto& candidate : output.all_candidate_words().candidates()) {
    words.push_back(candidate.value());
  }
  for (const auto& candidate : output.candidate_window().candidate()) {
    words.push_back(candidate.value());
  }

  mozc::commands::SessionCommand revert;
  revert.set_type(mozc::commands::SessionCommand::REVERT);
  EXPECT_TRUE(client.SendCommand(revert, &output));
  return words;
}

bool ContainsCandidate(const std::vector<std::string>& words,
                       const std::string& target) {
  return std::find(words.begin(), words.end(), target) != words.end();
}

void WriteSingleEntryDictionary(const std::filesystem::path& path,
                                const std::string& reading,
                                const std::string& word) {
  mozc::UserDictionaryStorage storage(path.string());
  ASSERT_TRUE(storage.Lock());
  auto id = storage.CreateDictionary("Natsc");
  ASSERT_TRUE(id.ok()) << id.status();
  auto* dict = storage.GetUserDictionary(*id);
  ASSERT_NE(dict, nullptr);
  auto* entry = dict->add_entries();
  entry->set_key(reading);
  entry->set_value(word);
  entry->set_pos(mozc::user_dictionary::UserDictionary::NOUN);
  ASSERT_TRUE(storage.Save().ok());
  ASSERT_TRUE(storage.UnLock());
}

TEST_F(NatscSettingsClientTest, MenuLanguageIsSharedAndReloadable) {
  const auto path = std::filesystem::path(mozc::SystemUtil::GetUserProfileDirectory()) / "ui.ini";
  for (const auto* language : {"ja", "en", "ja"}) {
    { std::ofstream out(path); out << "[UI]\nLanguage=" << language << "\n"; }
    ReloadNatscUiLanguage();
    EXPECT_STREQ(NatscUiText("Natsc Settings"), std::string(language) == "ja" ? "Natsc 設定" : "Natsc Settings");
    EXPECT_STREQ(NatscUiText("User Dictionary"), std::string(language) == "ja" ? "ユーザー辞書" : "User Dictionary");
    EXPECT_STREQ(NatscUiText("Hiragana"), std::string(language) == "ja" ? "ひらがな" : "Hiragana");
    EXPECT_STREQ(NatscUiText("Auto-detect Japanese and English in mixed input"),
                 std::string(language) == "ja"
                     ? "日英混在入力を自動判定する"
                     : "Auto-detect Japanese and English in mixed input");
    EXPECT_STREQ(NatscUiText("Untranslated"), "Untranslated");
  }
}

TEST_F(NatscSettingsClientTest, SystemUiLanguageParsesLanguageListAndFallbacks) {
  const auto path = std::filesystem::path(mozc::SystemUtil::GetUserProfileDirectory()) / "ui.ini";
  { std::ofstream out(path); out << "[UI]\nLanguage=system\n"; }
  auto save_env = [](const char* name) -> std::optional<std::string> {
    if (const char* v = std::getenv(name)) return std::string(v);
    return std::nullopt;
  };
  const auto prev_language = save_env("LANGUAGE");
  const auto prev_lc_all = save_env("LC_ALL");
  const auto prev_lc_messages = save_env("LC_MESSAGES");
  const auto prev_lang = save_env("LANG");
  ScopeExit restore([&] {
    auto restore_one = [](const char* name, const std::optional<std::string>& value) {
      if (value) setenv(name, value->c_str(), 1);
      else unsetenv(name);
    };
    restore_one("LANGUAGE", prev_language);
    restore_one("LC_ALL", prev_lc_all);
    restore_one("LC_MESSAGES", prev_lc_messages);
    restore_one("LANG", prev_lang);
    ReloadNatscUiLanguage();
  });

  unsetenv("LANGUAGE");
  unsetenv("LC_ALL");
  unsetenv("LC_MESSAGES");
  unsetenv("LANG");

  setenv("LANGUAGE", ":en_US:ja_JP", 1);
  ReloadNatscUiLanguage();
  EXPECT_FALSE(natscJapaneseUi);

  setenv("LANGUAGE", "::ja_JP:en_US", 1);
  ReloadNatscUiLanguage();
  EXPECT_TRUE(natscJapaneseUi);

  setenv("LANGUAGE", "::", 1);
  setenv("LC_ALL", "ja_JP.UTF-8", 1);
  ReloadNatscUiLanguage();
  EXPECT_TRUE(natscJapaneseUi);

  setenv("LC_ALL", "C", 1);
  setenv("LC_MESSAGES", "ja_JP.UTF-8", 1);
  ReloadNatscUiLanguage();
  EXPECT_FALSE(natscJapaneseUi);

  unsetenv("LC_ALL");
  ReloadNatscUiLanguage();
  EXPECT_TRUE(natscJapaneseUi);

  unsetenv("LC_MESSAGES");
  setenv("LANG", "ja_JP.UTF-8", 1);
  ReloadNatscUiLanguage();
  EXPECT_TRUE(natscJapaneseUi);
}

TEST_F(NatscSettingsClientTest, ExistingClientsRefreshDirectModeBindings) {
  MozcDirectClient first, second;
  mozc::commands::KeyEvent key;
  key.set_key_code('j');
  key.set_modifiers(mozc::commands::KeyEvent::CTRL | mozc::commands::KeyEvent::SHIFT);
  EXPECT_FALSE(first.IsDirectModeCommand(key));
  EXPECT_FALSE(second.IsDirectModeCommand(key));
  auto config = mozc::config::ConfigHandler::GetCopiedConfig();
  config.set_session_keymap(mozc::config::Config::CUSTOM);
  config.set_custom_keymap_table("status\tkey\tcommand\nDirectInput\tCtrl Shift j\tIMEOn\n");
  ASSERT_TRUE(first.SetConfig(config));
  EXPECT_TRUE(first.IsDirectModeCommand(key));
  EXPECT_TRUE(second.IsDirectModeCommand(key));
  config.set_session_keymap(mozc::config::Config::MSIME);
  ASSERT_TRUE(first.SetConfig(config));
  EXPECT_FALSE(first.IsDirectModeCommand(key));
  EXPECT_FALSE(second.IsDirectModeCommand(key));
}

TEST_F(NatscSettingsClientTest, UserDictionaryCreateModifyAndDeleteReloadCleanly) {
  const std::filesystem::path dictionary =
      mozc::UserDictionaryStorage::GetDefaultUserDictionaryFileName();
  std::filesystem::remove(dictionary);
  const std::string romaji = "natsusukusakujo";
  const std::string reading = "なつすくさくじょ";

  MozcDirectClient client;
  EXPECT_FALSE(ContainsCandidate(ConvertCandidates(client, romaji),
                                 "Natsc削除検証語"));

  WriteSingleEntryDictionary(dictionary, reading, "Natsc削除検証語");
  const auto created_mtime = std::filesystem::last_write_time(dictionary);
  EXPECT_TRUE(ContainsCandidate(ConvertCandidates(client, romaji),
                                "Natsc削除検証語"));

  WriteSingleEntryDictionary(dictionary, reading, "Natsc削除検証語改");
  if (std::filesystem::last_write_time(dictionary) == created_mtime) {
    std::filesystem::last_write_time(
        dictionary, created_mtime + std::chrono::seconds(1));
  }
  const auto modified_words = ConvertCandidates(client, romaji);
  EXPECT_FALSE(ContainsCandidate(modified_words, "Natsc削除検証語"));
  EXPECT_TRUE(ContainsCandidate(modified_words, "Natsc削除検証語改"));

  ASSERT_TRUE(std::filesystem::remove(dictionary));
  const auto after_delete = ConvertCandidates(client, romaji);
  EXPECT_FALSE(ContainsCandidate(after_delete, "Natsc削除検証語"));
  EXPECT_FALSE(ContainsCandidate(after_delete, "Natsc削除検証語改"));

  const auto recreated_mtime = created_mtime + std::chrono::seconds(2);
  WriteSingleEntryDictionary(dictionary, reading, "Natsc再作成語");
  std::filesystem::last_write_time(dictionary, recreated_mtime);
  EXPECT_TRUE(ContainsCandidate(ConvertCandidates(client, romaji),
                                "Natsc再作成語"));
  ASSERT_TRUE(std::filesystem::remove(dictionary));
  EXPECT_FALSE(ContainsCandidate(ConvertCandidates(client, romaji),
                                 "Natsc再作成語"));

  WriteSingleEntryDictionary(dictionary, reading, "Natsc同時刻復元語");
  std::filesystem::last_write_time(dictionary, recreated_mtime);
  EXPECT_TRUE(ContainsCandidate(ConvertCandidates(client, romaji),
                                "Natsc同時刻復元語"));
  ASSERT_TRUE(std::filesystem::remove(dictionary));
  EXPECT_FALSE(ContainsCandidate(ConvertCandidates(client, romaji),
                                 "Natsc同時刻復元語"));
}

TEST_F(NatscSettingsClientTest, ToolBindingsUseNatscApplications) {
  namespace fs = std::filesystem;
  const auto directory = fs::path(mozc::SystemUtil::GetUserProfileDirectory()) / "tool-stub";
  fs::create_directories(directory);
  const auto executable = directory / "gtk-launch";
  { std::ofstream file(executable); file << "#!/bin/sh\nprintf '%s' \"$1\" > \"${0%/*}/called\"\n"; }
  fs::permissions(executable, fs::perms::owner_all);
  const char* path = std::getenv("PATH");
  const auto previous = path ? std::optional<std::string>(path) : std::nullopt;
  ScopeExit restore([&] {
    if (previous) setenv("PATH", previous->c_str(), 1);
    else unsetenv("PATH");
  });
  const auto search = directory.string() + ":" + previous.value_or("");
  setenv("PATH", search.c_str(), 1);
  MozcDirectClient client;
  const auto marker = directory / "called";
  for (const auto& [mode, application] : {std::pair{"config_dialog", "natsc-settings"},
       std::pair{"dictionary_tool", "natsc-dictionary"}, std::pair{"word_register_dialog", "natsc-dictionary"}}) {
    fs::remove(marker);
    ASSERT_TRUE(client.LaunchTool(mode, ""));
    const auto deadline = std::chrono::steady_clock::now() + std::chrono::seconds(3);
    std::string actual;
    while (std::chrono::steady_clock::now() < deadline) {
      std::ifstream file(marker);
      std::getline(file, actual);
      if (!actual.empty()) break;
      std::this_thread::sleep_for(std::chrono::milliseconds(10));
    }
    EXPECT_EQ(actual, application);
  }
  EXPECT_FALSE(client.LaunchTool("unknown-tool", "untrusted argument"));
}

}  // namespace
}  // namespace fcitx
