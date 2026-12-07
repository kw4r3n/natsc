#include <sys/stat.h>

#include <filesystem>
#include <iostream>
#include <string>
#include <string_view>
#include <system_error>

#include "absl/status/status.h"
#include "base/util.h"
#include "dictionary/user_dictionary_storage.h"
#include "dictionary/user_dictionary_util.h"
#include "natsc_profile/profile.h"
#include "protocol/user_dictionary_storage.pb.h"

namespace {
namespace fs = std::filesystem;
using Dictionary = mozc::user_dictionary::UserDictionary;

int Fail(std::string_view message) {
  std::cerr << "natsc_dictionary: " << message << '\n';
  return 1;
}

int Usage() {
  std::cerr << "Usage: natsc_dictionary add READING WORD [POS]\n"
               "       natsc_dictionary list\n"
               "       natsc_dictionary remove READING WORD [POS]\n"
               "       natsc_dictionary update OLD_READING OLD_WORD OLD_POS READING WORD POS\n"
               "       natsc_dictionary pos\n"
               "POS: Mozc enum name; default NOUN (e.g. PROPER_NOUN, PERSONAL_NAME, PLACE_NAME).\n";
  return 2;
}

int Run(int argc, char** argv) {
  if (argc < 2) return Usage();
  const std::string_view action = argv[1];
  if ((action == "list" && argc != 2) ||
      (action == "add" && argc != 4 && argc != 5) ||
      (action == "remove" && argc != 4 && argc != 5) ||
      (action == "update" && argc != 8) ||
      (action == "pos" && argc != 2) ||
      (action != "list" && action != "add" && action != "remove" && action != "update" && action != "pos")) return Usage();

  if (action == "pos") {
    for (int value = Dictionary::PosType_MIN; value <= Dictionary::PosType_MAX; ++value) {
      if (Dictionary::PosType_IsValid(value) && value != Dictionary::NO_POS)
        std::cout << Dictionary::PosType_Name(static_cast<Dictionary::PosType>(value)) << '\n';
    }
    return 0;
  }

  Dictionary::Entry entry;
  std::string_view raw_key;
  if (action != "list") {
    if (!mozc::Util::IsValidUtf8(argv[2]) || !mozc::Util::IsValidUtf8(argv[3])) return Fail("Invalid UTF-8.");
    raw_key = argv[2];
    entry.set_key(mozc::user_dictionary::NormalizeReading(argv[2]));
    entry.set_value(argv[3]);
    Dictionary::PosType pos = Dictionary::NOUN;
    if ((argc == 5 || action == "update") &&
        (!Dictionary::PosType_Parse(argv[4], &pos) || (action == "add" && pos == Dictionary::NO_POS))) {
      return Fail("Invalid POS name.");
    }
    entry.set_pos(pos);
    if (action == "add") {
      if (const auto status = mozc::user_dictionary::ValidateEntry(entry); !status.ok()) return Fail(status.ToString());
      if (!mozc::user_dictionary::IsValidReading(entry.key())) return Fail("Invalid reading.");
    }
  }

  Dictionary::Entry replacement;
  if (action == "update") {
    if (!mozc::Util::IsValidUtf8(argv[5]) || !mozc::Util::IsValidUtf8(argv[6])) return Fail("Invalid UTF-8.");
    replacement.set_key(mozc::user_dictionary::NormalizeReading(argv[5]));
    replacement.set_value(argv[6]);
    Dictionary::PosType pos;
    if (!Dictionary::PosType_Parse(argv[7], &pos) || pos == Dictionary::NO_POS) return Fail("Invalid POS name.");
    replacement.set_pos(pos);
    if (const auto status = mozc::user_dictionary::ValidateEntry(replacement); !status.ok()) return Fail(status.ToString());
    if (!mozc::user_dictionary::IsValidReading(replacement.key())) return Fail("Invalid reading.");
  }

  std::string profile_error;
  const auto profile = natsc::EnsureUserProfileDirectory(&profile_error);
  if (!profile) return Fail(profile_error);
  umask(0077);
  const auto filename = *profile / "user_dictionary.db";
  const auto lockfile = *profile / ".user_dictionary.db.lock";
  std::error_code error;
  for (const auto& path : {filename, fs::path(filename.string() + ".tmp"), lockfile}) {
    error.clear();
    if (fs::is_symlink(fs::symlink_status(path, error))) return Fail("Refusing a symlink dictionary file.");
  }

  mozc::UserDictionaryStorage storage(filename.string());
  if (action != "list" && !storage.Lock()) return Fail("Dictionary is busy; retry after the other editor exits.");
  const auto loaded = storage.Load();
  if (!loaded.ok() && !absl::IsNotFound(loaded)) return Fail(loaded.ToString());
  auto id = storage.GetUserDictionaryId("Natsc");
  if (!id.ok()) {
    if (action == "update") return Fail("Entry no longer exists; reload the dictionary.");
    if (action != "add") return 0;
    id = storage.CreateDictionary("Natsc");
    if (!id.ok()) return Fail(id.status().ToString());
  }
  auto* dictionary = storage.GetUserDictionary(*id);
  if (!dictionary) return Fail("Managed dictionary is unavailable.");
  if (action == "list") {
    for (const auto& item : dictionary->entries()) {
      std::cout << item.key() << '\t' << item.value() << '\t' << Dictionary::PosType_Name(item.pos()) << '\n';
    }
    return 0;
  }
  const auto matches_lookup = [&](const Dictionary::Entry& item, bool match_pos) {
    return (item.key() == entry.key() || item.key() == raw_key) &&
           item.value() == entry.value() && (!match_pos || item.pos() == entry.pos());
  };
  bool changed = false;
  if (action == "add") {
    for (const auto& item : dictionary->entries()) {
      if (item.key() == entry.key() && item.value() == entry.value() && item.pos() == entry.pos()) return 0;
    }
    if (storage.IsDictionaryFull(*dictionary)) return Fail("Dictionary is full.");
    *dictionary->add_entries() = entry;
    changed = true;
  } else if (action == "update") {
    Dictionary::Entry* target = nullptr;
    for (auto& item : *dictionary->mutable_entries()) {
      if (matches_lookup(item, true)) target = &item;
      else if (item.key() == replacement.key() && item.value() == replacement.value() && item.pos() == replacement.pos())
        return Fail("Entry already exists; original entry preserved.");
    }
    if (!target) return Fail("Entry no longer exists; reload the dictionary.");
    target->set_key(replacement.key());
    target->set_value(replacement.value());
    target->set_pos(replacement.pos());
    changed = true;
  } else {
    for (int index = dictionary->entries_size() - 1; index >= 0; --index) {
      const auto& item = dictionary->entries(index);
      if (matches_lookup(item, argc == 5)) {
        dictionary->mutable_entries()->DeleteSubrange(index, 1);
        changed = true;
      }
    }
  }
  if (changed) {
    if (const auto saved = storage.Save(); !saved.ok()) return Fail(saved.ToString());
  }
  return 0;
}
}  // namespace

int main(int argc, char** argv) {
  try {
    return Run(argc, argv);
  } catch (const std::exception& error) {
    return Fail(error.what());
  }
}
