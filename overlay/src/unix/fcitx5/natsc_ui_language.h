// SPDX-License-Identifier: LGPL-2.1-or-later
// Japanese labels follow the bundled Fcitx Mozc ja.po catalog.
#ifndef NATSC_FCITX_UI_LANGUAGE_H_
#define NATSC_FCITX_UI_LANGUAGE_H_

#include <fcitx-config/iniparser.h>
#include <fcitx-config/rawconfig.h>
#include <clocale>
#include <cstdlib>
#include <string>
#include <string_view>
#include <utility>
#include "base/system_util.h"

namespace fcitx {
inline bool natscJapaneseUi = false;
inline void ReloadNatscUiLanguage() {
  RawConfig config;
  readAsIni(config, mozc::SystemUtil::GetUserProfileDirectory() + "/ui.ini");
  const auto selected = config.get("UI/Language");
  const auto choice = selected ? selected->value() : "system";
  if (choice == "ja" || choice == "en") {
    natscJapaneseUi = choice == "ja";
    return;
  }
  std::string_view locale;
  if (const char* language = std::getenv("LANGUAGE"); language && *language) {
    std::string_view list(language);
    while (!list.empty()) {
      const size_t colon = list.find(':');
      const std::string_view entry = list.substr(0, colon);
      if (!entry.empty()) {
        locale = entry;
        break;
      }
      if (colon == std::string_view::npos) break;
      list.remove_prefix(colon + 1);
    }
  }
  if (locale.empty()) {
    for (const char* name : {"LC_ALL", "LC_MESSAGES", "LANG"}) {
      if (const char* value = std::getenv(name); value && *value) {
        locale = value;
        break;
      }
    }
  }
  if (locale.empty()) {
    if (const char* current = std::setlocale(LC_MESSAGES, nullptr);
        current && *current) {
      locale = current;
    }
  }
  natscJapaneseUi =
      locale == "ja" || locale.starts_with("ja_") ||
      locale.starts_with("ja-") || locale.starts_with("ja.") ||
      locale.starts_with("ja@");
}
inline const char* NatscUiText(const char* source) {
  if (!natscJapaneseUi) return source;
  static constexpr std::pair<std::string_view, const char*> translations[] = {
      {"All", "すべて"},
      {"Always", "常に"},
      {"Auto-detect Japanese and English in mixed input", "日英混在入力を自動判定する"},
      {"Direct", "直接入力"},
      {"Expand Usage (Requires vertical candidate list)", "用例の表示 (候補が縦並びのとき)"},
      {"Fix embedded preedit cursor at the beginning of the preedit", "プリエディットカーソルをプリエディットの先頭に固定する"},
      {"Follow Global Configuration", "グローバル設定に従う"},
      {"Full ASCII", "全角英数"},
      {"Full Katakana", "全角カナ"},
      {"Half ASCII", "半角英数"},
      {"Half Katakana", "半角カナ"},
      {"Hiragana", "ひらがな"},
      {"Hotkey", "ホットキー"},
      {"Hotkey to expand usage", "用例を表示するホットキー"},
      {"Initial Mode", "初期モード"},
      {"No", "しない"},
      {"On Focus", "フォーカス時"},
      {"Press %s to show usages.", "%s で用例表示"},
      {"Press Escape to go back", "Esc キーを押して戻る"},
      {"Program", "プログラム"},
      {"Shared Input State", "入力状態の共有"},
      {"Turn off input method with Escape when nothing is being typed", "入力中でなければ Esc キーで入力メソッドをオフにする"},
      {"Vertical candidate list", "候補を縦に並べる"},
      {"Natsc Settings", "Natsc 設定"},
      {"User Dictionary", "ユーザー辞書"},
      {"Open Natsc settings", "Natsc の設定を開く"},
      {"Edit user dictionary", "ユーザー辞書を編集"},
  };
  for (const auto& [english, japanese] : translations) {
    if (english == source) return japanese;
  }
  return source;
}
}
#endif
