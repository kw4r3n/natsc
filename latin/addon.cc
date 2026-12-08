#include "lexical.h"
#include "history.h"

#include <fcitx-config/iniparser.h>
#include <fcitx-config/rawconfig.h>
#include <fcitx-module/spell/spell_public.h>
#include <fcitx-utils/key.h>
#if __has_include(<fcitx-utils/standardpaths.h>)
#include <fcitx-utils/standardpaths.h>
#else
#include <fcitx-utils/standardpath.h>
#endif
#include <fcitx-utils/utf8.h>
#include <fcitx/addonfactory.h>
#include <fcitx/addonmanager.h>
#include <fcitx/candidatelist.h>
#include <fcitx/inputcontext.h>
#include <fcitx/inputcontextmanager.h>
#include <fcitx/inputcontextproperty.h>
#include <fcitx/inputmethodengine.h>
#include <fcitx/inputpanel.h>
#include <fcitx/instance.h>

#include <algorithm>
#include <cctype>
#include <cstdlib>
#include <filesystem>
#include <functional>
#include <map>
#include <memory>
#include <optional>
#include <utf8proc.h>

namespace natsc::latin {
namespace {
struct State final : fcitx::InputContextProperty {
  bool active = false;
  std::string language;
  std::string buffer;
  std::vector<std::string> context;
  uint64_t generation = 0;
};

struct Options {
  bool enabled = false;
  bool completion = true;
  bool spelling = true;
  bool prediction = true;
  bool learning = true;
  bool operator==(const Options&) const = default;
};

bool Sensitive(fcitx::CapabilityFlags flags) {
  return flags.test(fcitx::CapabilityFlag::Password) || flags.test(fcitx::CapabilityFlag::Sensitive) ||
         flags.test(fcitx::CapabilityFlag::NoSpellCheck);
}

bool Sensitive(fcitx::InputContext* ic) { return Sensitive(ic->capabilityFlags()); }

bool ValidLanguage(const std::string& language) {
  return language.size() >= 2 && language.size() <= 16 &&
      std::ranges::all_of(language, [](unsigned char value) { return std::isalnum(value) || value == '_' || value == '-'; });
}

bool IsWordText(const std::string& text, bool has_buffer) {
  if (text.empty()) return false;
  for (size_t index = 0; index < text.size();) {
    utf8proc_int32_t codepoint = 0;
    const auto size = utf8proc_iterate(reinterpret_cast<const utf8proc_uint8_t*>(text.data() + index),
                                       static_cast<utf8proc_ssize_t>(text.size() - index), &codepoint);
    if (size <= 0) return false;
    const bool non_empty = has_buffer || index > 0;
    const bool combining = codepoint >= 0x300 && codepoint <= 0x36f && non_empty;
    const bool apostrophe = (codepoint == '\'' || codepoint == 0x2019) && non_empty;
    if (!IsLetter(codepoint) && !combining && !apostrophe) return false;
    index += static_cast<size_t>(size);
  }
  return true;
}

std::string MatchCase(const std::string& word, const std::string& prefix) {
  const auto shape = InspectCase(prefix);
  if (!shape || !shape->starts_upper) return word;
  const bool all_upper = shape->all_upper;
  std::string result;
  for (size_t index = 0; index < word.size();) {
    utf8proc_int32_t codepoint = 0;
    const auto size = utf8proc_iterate(reinterpret_cast<const utf8proc_uint8_t*>(word.data() + index),
                                      static_cast<utf8proc_ssize_t>(word.size() - index), &codepoint);
    if (size <= 0) return word;
    if (index == 0 || all_upper) codepoint = utf8proc_toupper(codepoint);
    utf8proc_uint8_t encoded[4];
    const auto bytes = utf8proc_encode_char(codepoint, encoded);
    result.append(reinterpret_cast<char*>(encoded), static_cast<size_t>(bytes));
    index += static_cast<size_t>(size);
  }
  return result;
}

class Candidate final : public fcitx::CandidateWord {
 public:
  Candidate(std::string word, std::function<void(fcitx::InputContext*, std::string)> selected)
      : fcitx::CandidateWord(fcitx::Text(word)), word_(std::move(word)), selected_(std::move(selected)) {}
  void select(fcitx::InputContext* ic) const override {
    const auto word = word_;
    const auto selected = selected_;
    selected(ic, word);
  }
 private:
  std::string word_;
  std::function<void(fcitx::InputContext*, std::string)> selected_;
};
}  // namespace

class Engine final : public fcitx::InputMethodEngine {
 public:
  explicit Engine(fcitx::AddonManager* manager) : instance_(manager->instance()), manager_(manager) {
    instance_->inputContextManager().registerProperty("natsc-latin-state", &states_);
    reloadConfig();
    capabilities_ = instance_->watchEvent(fcitx::EventType::InputContextCapabilityAboutToChange,
        fcitx::EventWatcherPhase::PreInputMethod, [this](fcitx::Event& event) {
          auto& change = static_cast<fcitx::CapabilityEvent&>(event);
          auto* ic = change.inputContext();
          auto* state = ic->propertyFor(&states_);
          if (state->active && Sensitive(change.newFlags())) Clear(ic, *state);
        });
  }

  void reloadConfig() override {
    const char* xdg = std::getenv("XDG_CONFIG_HOME");
    const char* home = std::getenv("HOME");
    std::filesystem::path root;
    if (xdg && std::filesystem::path(xdg).is_absolute()) root = xdg;
    else if (home && std::filesystem::path(home).is_absolute()) root = std::filesystem::path(home) / ".config";
    fcitx::RawConfig config;
    if (!root.empty()) fcitx::readAsIni(config, (root / "natsc/ui.ini").string());
    const auto previous = options_;
    options_.clear();
    auto load_language = [&](const std::string& language) {
      auto read = [&](const char* key, bool fallback) {
        const auto value = config.get("Latin_" + language + "/" + key);
        return value ? value->value() == "true" : fallback;
      };
      options_[language] = {read("Enabled", false), read("Completion", true), read("Spelling", true),
                            read("Prediction", true), read("Learning", true)};
    };
    for (const auto* language : {"en", "fr", "de", "hu"}) load_language(language);
    for (const auto& item : config.subItems()) {
      if (!item.starts_with("Latin_")) continue;
      const auto language = item.substr(6);
      if (ValidLanguage(language) && !options_.contains(language)) load_language(language);
    }
    if (history_ && !history_->available()) history_.reset();
    std::erase_if(models_, [](const auto& entry) { return !entry.second || !entry.second->available(); });
    instance_->inputContextManager().foreach([this, &previous](fcitx::InputContext* ic) {
      auto* state = ic->propertyFor(&states_);
      const auto old = previous.find(state->language);
      if (state->active && (old == previous.end() || old->second != OptionsFor(state->language))) {
        if (!Sensitive(ic)) Flush(ic, *state, "");
        Clear(ic, *state);
      }
      return true;
    });
  }

  void activate(const fcitx::InputMethodEntry& entry, fcitx::InputContextEvent& event) override {
    auto* state = event.inputContext()->propertyFor(&states_);
    Clear(event.inputContext(), *state);
    state->active = true;
    state->language = entry.languageCode();
  }

  void deactivate(const fcitx::InputMethodEntry&, fcitx::InputContextEvent& event) override {
    auto* ic = event.inputContext();
    auto* state = ic->propertyFor(&states_);
    const bool capability_switch = event.type() == fcitx::EventType::InputContextSwitchInputMethod &&
        static_cast<fcitx::InputContextSwitchInputMethodEvent&>(event).reason() ==
            fcitx::InputMethodSwitchedReason::CapabilityChanged;
    const bool focus_out_preedit = event.type() == fcitx::EventType::InputContextFocusOut &&
        ic->capabilityFlags().test(fcitx::CapabilityFlag::Preedit);
    // Fcitx commits client preedit itself on focus-out when CapabilityFlag::Preedit is set.
    if (!capability_switch && !focus_out_preedit &&
        !Sensitive(ic) && !state->buffer.empty()) ic->commitString(state->buffer);
    Clear(ic, *state);
    state->active = false;
  }

  void reset(const fcitx::InputMethodEntry&, fcitx::InputContextEvent& event) override {
    auto* ic = event.inputContext();
    auto* state = ic->propertyFor(&states_);
    Clear(ic, *state);
  }

  void keyEvent(const fcitx::InputMethodEntry&, fcitx::KeyEvent& event) override {
    if (event.isRelease()) return;
    auto* ic = event.inputContext();
    auto* state = ic->propertyFor(&states_);
    const auto& options = OptionsFor(state->language);
    if (!options.enabled || (!options.completion && !options.spelling && !options.prediction) || Sensitive(ic)) {
      ClearIfDirty(ic, *state);
      return;
    }
    if (options.spelling && !spell_) spell_ = manager_->addon("spell", true);
    if (options.learning && !history_) history_ = std::make_unique<SelectionHistory>(SelectionHistoryPath());
    if (ValidLanguage(state->language) && !models_.contains(state->language)) {
#if __has_include(<fcitx-utils/standardpaths.h>)
      const auto file = fcitx::StandardPaths::global().locate(fcitx::StandardPathsType::PkgData,
          "natsc-latin/" + state->language + ".sqlite3");
#else
      const std::filesystem::path file = fcitx::StandardPath::global().locate(
          fcitx::StandardPath::Type::PkgData,
          "natsc-latin/" + state->language + ".sqlite3");
#endif
      models_[state->language] = std::make_unique<Model>(file, state->language);
    }
    auto model = models_.find(state->language);
    if (model == models_.end() || !model->second->available()) {
      ClearIfDirty(ic, *state);
      return;
    }
    const auto key = event.key();
    if (key.isModifier() ||
        key.sym() == FcitxKey_Mode_switch || key.sym() == FcitxKey_ISO_Lock ||
        key.sym() == FcitxKey_ISO_Level2_Latch || key.sym() == FcitxKey_ISO_Level3_Shift ||
        key.sym() == FcitxKey_ISO_Level3_Latch || key.sym() == FcitxKey_ISO_Level3_Lock ||
        key.sym() == FcitxKey_ISO_Level5_Shift || key.sym() == FcitxKey_ISO_Level5_Latch ||
        key.sym() == FcitxKey_ISO_Level5_Lock || key.sym() == FcitxKey_Caps_Lock ||
        key.sym() == FcitxKey_Shift_Lock || key.sym() == FcitxKey_Num_Lock ||
        key.sym() == FcitxKey_Scroll_Lock) {
      return;
    }
    const auto list = ic->inputPanel().candidateList();
    if (key.check(FcitxKey_Tab) && list && !list->empty()) {
      list->candidate(std::max(0, list->cursorIndex())).select(ic);
      event.filterAndAccept();
      return;
    }
    for (int index = 0; list && index < list->size(); ++index) {
      if (key.check(fcitx::Key("Alt+" + std::to_string(index + 1)))) {
        list->candidate(index).select(ic);
        event.filterAndAccept();
        return;
      }
    }
    if (key.states().test(fcitx::KeyState::Ctrl) || key.states().test(fcitx::KeyState::Alt) ||
        key.states().test(fcitx::KeyState::Super) || key.states().test(fcitx::KeyState::Super2) ||
        key.states().test(fcitx::KeyState::Meta) || key.states().test(fcitx::KeyState::Hyper)) {
      Flush(ic, *state, "");
      Clear(ic, *state);
      return;
    }
    if (key.check(FcitxKey_Escape)) {
      const bool active = !state->buffer.empty() || (list && !list->empty()) || instance_->isComposing(ic);
      Clear(ic, *state);
      if (active) event.filterAndAccept();
      return;
    }
    if (key.check(FcitxKey_BackSpace)) {
      if (instance_->isComposing(ic)) {
        instance_->resetCompose(ic);
        event.filterAndAccept();
        return;
      }
      if (state->buffer.empty()) {
        Clear(ic, *state);
        return;
      }
      auto length = state->buffer.size() - 1;
      while (length && (static_cast<unsigned char>(state->buffer[length]) & 0xc0) == 0x80) --length;
      state->buffer.resize(length);
      ++state->generation;
      Update(ic, *state, *model->second);
      event.filterAndAccept();
      return;
    }
    if (key.check(FcitxKey_Return) || key.check(FcitxKey_KP_Enter)) {
      if (!state->buffer.empty()) {
        Flush(ic, *state, "");
        Clear(ic, *state);
        event.filterAndAccept();
      } else Clear(ic, *state);
      return;
    }
    auto composed = instance_->processComposeString(ic, key.sym());
    if (!composed.has_value()) {
      event.filterAndAccept();
      return;
    }
    const std::string text = !composed->empty() ? *composed : fcitx::Key::keySymToUTF8(key.sym());
    if (IsWordText(text, !state->buffer.empty())) {
      if (fcitx::utf8::length(state->buffer) >= 64) Flush(ic, *state, "");
      state->buffer += text;
      ++state->generation;
      Update(ic, *state, *model->second);
      event.filterAndAccept();
      return;
    }
    if (text.size() == 1 && static_cast<unsigned char>(text[0]) >= 0x20 && static_cast<unsigned char>(text[0]) <= 0x7e) {
      const bool from_compose = !composed->empty();
      const bool had_buffer = !state->buffer.empty();
      if (had_buffer) {
        Flush(ic, *state, text);
      } else if (from_compose) {
        ic->commitString(text);
      }
      if (text[0] != ' ') state->context.clear();
      ++state->generation;
      Update(ic, *state, *model->second);
      if (had_buffer || from_compose) event.filterAndAccept();
      return;
    }
    if (!composed->empty() && !text.empty()) {
      Flush(ic, *state, "");
      ic->commitString(text);
      Clear(ic, *state);
      event.filterAndAccept();
      return;
    }
    Flush(ic, *state, "");
    Clear(ic, *state);
  }

 private:
  const Options& OptionsFor(const std::string& language) const {
    const auto found = options_.find(language);
    static const Options disabled;
    return found == options_.end() ? disabled : found->second;
  }

  void ClearIfDirty(fcitx::InputContext* ic, State& state) {
    if (!state.buffer.empty() || !state.context.empty() || !ic->inputPanel().empty() || instance_->isComposing(ic)) {
      Clear(ic, state);
    }
  }

  void Clear(fcitx::InputContext* ic, State& state) {
    state.buffer.clear();
    state.context.clear();
    ++state.generation;
    instance_->resetCompose(ic);
    ic->inputPanel().reset();
    ic->updatePreedit();
    ic->updateUserInterface(fcitx::UserInterfaceComponent::InputPanel);
  }

  void Remember(State& state, const std::string& word) {
    const auto normalized = Normalize(word);
    if (!ValidSuggestion(normalized)) {
      state.context.clear();
      return;
    }
    bool added = false;
    for (size_t start = 0; start < normalized.size();) {
      while (start < normalized.size() && normalized[start] == ' ') ++start;
      size_t end = start;
      while (end < normalized.size() && normalized[end] != ' ') ++end;
      if (end > start) {
        state.context.push_back(normalized.substr(start, end - start));
        if (state.context.size() > 2) state.context.erase(state.context.begin());
        added = true;
      }
      start = end;
    }
    if (!added) state.context.clear();
  }

  void Flush(fcitx::InputContext* ic, State& state, const std::string& delimiter) {
    if (state.buffer.empty()) return;
    const auto word = state.buffer;
    state.buffer.clear();
    Remember(state, word);
    ic->commitString(word + delimiter);
  }

  void Update(fcitx::InputContext* ic, State& state, Model& model) {
    ic->inputPanel().reset();
    fcitx::Text preedit(state.buffer, fcitx::TextFormatFlag::Underline);
    preedit.setCursor(static_cast<int>(state.buffer.size()));
    if (ic->capabilityFlags().test(fcitx::CapabilityFlag::Preedit)) {
      ic->inputPanel().setClientPreedit(preedit);
    } else {
      ic->inputPanel().setPreedit(preedit);
    }
    std::vector<std::string> candidates;
    std::map<std::string, std::string> originals;
    auto append = [&](const std::vector<std::string>& values) {
      for (const auto& original : values) {
        if (!ValidSuggestion(original)) continue;
        const auto value = MatchCase(original, state.buffer);
        if (candidates.size() >= 5) break;
        if (std::ranges::find(candidates, value) == candidates.end()) {
          candidates.push_back(value);
          originals.emplace(value, original);
        }
      }
    };
    const auto& options = OptionsFor(state.language);
    if (options.learning && history_ && (state.buffer.empty() ? options.prediction : (options.completion || options.spelling)))
      append(history_->Candidates(state.language, state.context, state.buffer));
    if (options.prediction && (state.buffer.empty() || options.completion)) append(model.Predict(state.context, state.buffer));
    if (!state.buffer.empty()) {
      if (options.completion) append(model.Complete(state.buffer));
      if (options.spelling && candidates.size() < 5 && spell_ && state.buffer.size() <= 256) {
        const auto nfc = NormalizeNfc(state.buffer);
        const auto input_shape = InspectCase(nfc);
        if (!nfc.empty() && nfc.size() <= 64 && input_shape && input_shape->codepoints >= 3 &&
            spell_->call<fcitx::ISpell::checkDict>(state.language)) {
          auto hints = spell_->call<fcitx::ISpell::hint>(state.language, nfc, 5);
          if (std::ranges::find(hints, nfc) == hints.end()) {
            if (input_shape->starts_upper) {
              for (auto& hint : hints) {
                hint = NormalizeSuggestionCase(hint, [&](const std::string& candidate) {
                  return spell_->call<fcitx::ISpell::hint>(state.language, candidate, 1) ==
                         std::vector<std::string>{candidate};
                });
              }
            }
            append(hints);
          }
        }
      }
      if (options.spelling && candidates.size() < 5) append(model.Correct(state.buffer));
    }
    if (!candidates.empty()) {
      auto list = std::make_unique<fcitx::CommonCandidateList>();
      list->setSelectionKey({fcitx::Key("Alt+1"), fcitx::Key("Alt+2"), fcitx::Key("Alt+3"), fcitx::Key("Alt+4"), fcitx::Key("Alt+5")});
      list->setPageSize(5);
      for (auto& word : candidates) {
        const auto generation = state.generation;
        list->append<Candidate>(word, [this, generation, original = originals[word]](fcitx::InputContext* context, std::string value) {
          auto* current = context->propertyFor(&states_);
          const auto& options = OptionsFor(current->language);
          if (!options.enabled || !current->active || Sensitive(context) || current->generation != generation) return;
          if (options.learning && history_) history_->Learn(current->language, current->context, current->buffer, original);
          current->buffer.clear();
          instance_->resetCompose(context);
          Remember(*current, value);
          ++current->generation;
          context->commitString(value + " ");
          const auto model = models_.find(current->language);
          if (model != models_.end()) Update(context, *current, *model->second);
        });
      }
      list->setGlobalCursorIndex(0);
      ic->inputPanel().setCandidateList(std::move(list));
    }
    ic->updatePreedit();
    ic->updateUserInterface(fcitx::UserInterfaceComponent::InputPanel);
  }

  fcitx::Instance* instance_;
  fcitx::AddonManager* manager_;
  fcitx::AddonInstance* spell_ = nullptr;
  std::map<std::string, Options> options_;
  std::unique_ptr<SelectionHistory> history_;
  fcitx::SimpleInputContextPropertyFactory<State> states_;
  std::unique_ptr<fcitx::HandlerTableEntry<fcitx::EventHandler>> capabilities_;
  std::map<std::string, std::unique_ptr<Model>> models_;
};

class Factory final : public fcitx::AddonFactory {
 public:
  fcitx::AddonInstance* create(fcitx::AddonManager* manager) override { return new Engine(manager); }
};
}  // namespace natsc::latin

#ifdef FCITX_ADDON_FACTORY_V2
FCITX_ADDON_FACTORY_V2(natsclatin, natsc::latin::Factory)
#else
FCITX_ADDON_FACTORY(natsc::latin::Factory)
#endif
