#include "lexical.h"

#include <hunspell/hunspell.hxx>
#include <sqlite3.h>
#include <utf8proc.h>

#include <algorithm>
#include <cstdlib>
#include <memory>

namespace natsc::latin {

std::optional<CaseShape> InspectCase(const std::string& text) {
  if (text.empty()) return std::nullopt;
  CaseShape shape;
  int upper_count = 0;
  bool has_lower = false;
  for (size_t index = 0; index < text.size();) {
    utf8proc_int32_t codepoint = 0;
    const auto size = utf8proc_iterate(reinterpret_cast<const utf8proc_uint8_t*>(text.data() + index),
                                       static_cast<utf8proc_ssize_t>(text.size() - index), &codepoint);
    if (size <= 0) return std::nullopt;
    const auto category = utf8proc_category(codepoint);
    if (index == 0) shape.starts_upper = category == UTF8PROC_CATEGORY_LU;
    if (category == UTF8PROC_CATEGORY_LU) ++upper_count;
    else if (category == UTF8PROC_CATEGORY_LL) has_lower = true;
    ++shape.codepoints;
    index += static_cast<size_t>(size);
  }
  shape.all_upper = upper_count >= 2 && !has_lower;
  return shape;
}

std::string NormalizeNfc(const std::string& text) {
  if (text.empty()) return {};
  utf8proc_uint8_t* buffer = nullptr;
  const auto size = utf8proc_map(reinterpret_cast<const utf8proc_uint8_t*>(text.data()),
      static_cast<utf8proc_ssize_t>(text.size()), &buffer,
      static_cast<utf8proc_option_t>(UTF8PROC_STABLE | UTF8PROC_COMPOSE));
  std::unique_ptr<utf8proc_uint8_t, decltype(&std::free)> owned(buffer, &std::free);
  if (size <= 0) return {};
  return {reinterpret_cast<const char*>(buffer), static_cast<size_t>(size)};
}

std::string CaseMap(const std::string& text, bool title) {
  std::string result;
  for (size_t index = 0; index < text.size();) {
    utf8proc_int32_t codepoint = 0;
    const auto size = utf8proc_iterate(reinterpret_cast<const utf8proc_uint8_t*>(text.data() + index),
                                       static_cast<utf8proc_ssize_t>(text.size() - index), &codepoint);
    if (size <= 0) return {};
    codepoint = (index == 0 && title) ? utf8proc_toupper(codepoint) : utf8proc_tolower(codepoint);
    utf8proc_uint8_t encoded[4];
    const auto bytes = utf8proc_encode_char(codepoint, encoded);
    result.append(reinterpret_cast<char*>(encoded), static_cast<size_t>(bytes));
    index += static_cast<size_t>(size);
  }
  return result;
}

std::string NormalizeSuggestionCase(const std::string& word,
                                    const std::function<bool(const std::string&)>& known) {
  const auto shape = InspectCase(word);
  if (!shape || !shape->starts_upper) return word;
  const auto lower = CaseMap(word, false);
  if (!lower.empty() && lower != word && known(lower)) return lower;
  if (shape->all_upper) {
    const auto title = CaseMap(word, true);
    if (!title.empty() && title != word && known(title)) return title;
  }
  return word;
}

std::string Normalize(const std::string& text) {
  if (text.empty()) return {};
  std::string apostrophes = text;
  for (size_t position = 0; (position = apostrophes.find("’", position)) != std::string::npos;) {
    apostrophes.replace(position, std::string("’").size(), "'");
    ++position;
  }
  utf8proc_uint8_t* buffer = nullptr;
  const auto size = utf8proc_map(reinterpret_cast<const utf8proc_uint8_t*>(apostrophes.data()),
      static_cast<utf8proc_ssize_t>(apostrophes.size()), &buffer,
      static_cast<utf8proc_option_t>(UTF8PROC_STABLE | UTF8PROC_COMPOSE | UTF8PROC_CASEFOLD));
  std::unique_ptr<utf8proc_uint8_t, decltype(&std::free)> owned(buffer, &std::free);
  if (size < 0) return {};
  return {reinterpret_cast<const char*>(buffer), static_cast<size_t>(size)};
}

bool IsLetter(uint32_t codepoint) {
  const bool latin = codepoint < 0x250 || (codepoint >= 0x1e00 && codepoint <= 0x1eff);
  if (!latin) return false;
  const auto category = utf8proc_category(static_cast<utf8proc_int32_t>(codepoint));
  return category >= UTF8PROC_CATEGORY_LU && category <= UTF8PROC_CATEGORY_LO;
}

bool ValidSuggestion(const std::string& text) {
  if (text.empty() || text.size() > 256) return false;
  for (size_t index = 0; index < text.size();) {
    utf8proc_int32_t codepoint = 0;
    const auto size = utf8proc_iterate(reinterpret_cast<const utf8proc_uint8_t*>(text.data() + index),
                                      static_cast<utf8proc_ssize_t>(text.size() - index), &codepoint);
    if (size <= 0 || (!IsLetter(codepoint) && codepoint != '\'' && codepoint != 0x2019 &&
                     codepoint != '-' && codepoint != ' ')) return false;
    index += static_cast<size_t>(size);
  }
  return true;
}

Model::Model(const std::filesystem::path& file, const std::string& language) {
  if (file.empty()) return;
  sqlite3* opened = nullptr;
  if (sqlite3_open_v2(file.c_str(), &opened, SQLITE_OPEN_READONLY | SQLITE_OPEN_NOMUTEX, nullptr) != SQLITE_OK) {
    sqlite3_close(opened);
    return;
  }
  database_ = opened;
  sqlite3_busy_timeout(database_, 5);
  auto version = Query("SELECT value FROM metadata WHERE key=?", {"format_version"});
  auto stored_language = Query("SELECT value FROM metadata WHERE key=?", {"language"});
  if (version != std::vector<std::string>{"2"} || stored_language != std::vector<std::string>{language}) {
    sqlite3_close(database_);
    database_ = nullptr;
    return;
  }
  const auto affix = file.parent_path() / (language + ".aff");
  const auto dictionary = file.parent_path() / (language + ".dic");
  std::error_code error;
  if (std::filesystem::is_regular_file(affix, error) && std::filesystem::is_regular_file(dictionary, error)) {
    auto spelling = std::make_unique<Hunspell>(affix.c_str(), dictionary.c_str());
    const auto* encoding = spelling->get_dic_encoding();
    if (encoding && std::string(encoding) == "UTF-8") spelling_ = std::move(spelling);
  }
}

Model::~Model() { sqlite3_close(database_); }

std::vector<std::string> Model::Query(const char* sql,
                                     const std::vector<std::string>& parameters) const {
  if (!database_) return {};
  sqlite3_stmt* raw = nullptr;
  if (sqlite3_prepare_v2(database_, sql, -1, &raw, nullptr) != SQLITE_OK) return {};
  std::unique_ptr<sqlite3_stmt, decltype(&sqlite3_finalize)> statement(raw, sqlite3_finalize);
  for (size_t index = 0; index < parameters.size(); ++index) {
    if (sqlite3_bind_text(raw, static_cast<int>(index + 1), parameters[index].c_str(),
                          static_cast<int>(parameters[index].size()), SQLITE_TRANSIENT) != SQLITE_OK) return {};
  }
  std::vector<std::string> values;
  int result = SQLITE_OK;
  while ((result = sqlite3_step(raw)) == SQLITE_ROW && values.size() < 5) {
    const auto* value = reinterpret_cast<const char*>(sqlite3_column_text(raw, 0));
    const auto size = sqlite3_column_bytes(raw, 0);
    if (!value || size < 1 || size > 256) continue;
    std::string text(value, static_cast<size_t>(size));
    if (!Normalize(text).empty() && text.find('\0') == std::string::npos) values.push_back(std::move(text));
  }
  return result == SQLITE_DONE || values.size() == 5 ? values : std::vector<std::string>{};
}

std::vector<std::string> Model::Complete(const std::string& prefix) const {
  const auto normalized = Normalize(prefix);
  if (normalized.empty()) return {};
  return Query("SELECT display FROM words WHERE word>=? AND word<? ORDER BY count DESC,word LIMIT 5",
               {normalized, normalized + "\xF4\x8F\xBF\xBF"});
}

std::vector<std::string> Model::Predict(const std::vector<std::string>& context,
                                       const std::string& prefix) const {
  if (context.empty()) return {};
  const auto normalized = Normalize(prefix);
  if (!prefix.empty() && normalized.empty()) return {};
  for (size_t width = std::min<size_t>(2, context.size()); width > 0; --width) {
    std::string key;
    for (size_t index = context.size() - width; index < context.size(); ++index) {
      if (!key.empty()) key += ' ';
      key += context[index];
    }
    auto values = normalized.empty()
        ? Query("SELECT w.display FROM ngrams n JOIN words w ON w.word=n.word "
                "WHERE n.context=? ORDER BY n.count DESC,n.word LIMIT 5",
                {key})
        : Query("SELECT w.display FROM ngrams n JOIN words w ON w.word=n.word "
                "WHERE n.context=? AND n.word>=? AND n.word<? "
                "ORDER BY n.count DESC,n.word LIMIT 5",
                {key, normalized, normalized + "\xF4\x8F\xBF\xBF"});
    if (!values.empty()) return values;
  }
  return {};
}

std::vector<std::string> Model::Correct(const std::string& word) const {
  if (!spelling_ || word.empty() || word.size() > 256) return {};
  const auto nfc = NormalizeNfc(word);
  if (nfc.empty() || nfc.size() > 64) return {};
  const auto input_shape = InspectCase(nfc);
  if (!input_shape || input_shape->codepoints < 3 || spelling_->spell(nfc)) return {};
  auto values = spelling_->suggest(nfc);
  if (values.size() > 5) values.resize(5);
  if (!input_shape->starts_upper) return values;
  std::vector<std::string> normalized;
  normalized.reserve(values.size());
  for (auto& value : values) {
    value = NormalizeSuggestionCase(value, [this](const std::string& candidate) {
      return spelling_->spell(candidate);
    });
    if (std::ranges::find(normalized, value) == normalized.end()) normalized.push_back(std::move(value));
  }
  return normalized;
}

}  // namespace natsc::latin
