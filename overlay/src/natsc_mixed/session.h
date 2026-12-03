// Natsc mixed Japanese/English input: the state of one composition. It holds
// the chunks already decided (English, or Japanese frozen to its converted
// text), the segment being typed, and what the user fixed with F10 / F6.
// It knows nothing about Mozc or Fcitx; the caller applies the returned
// actions. MIT licensed.
#ifndef NATSC_MIXED_SESSION_H_
#define NATSC_MIXED_SESSION_H_

#include <functional>
#include <optional>
#include <string>
#include <vector>

#include "natsc_mixed/detector.h"
#include "natsc_mixed/learning_store.h"
#include "natsc_mixed/lexicon.h"

namespace natsc::mixed {

struct Chunk {
  enum class Kind { kJapanese, kEnglish };
  Kind kind = Kind::kEnglish;
  std::string raw;      // letters as typed (English chunks may end with a space)
  std::string display;  // text shown and committed
  std::optional<LearnedLang> forced;  // set when fixed with F10 / F6
};

class MixedSession {
 public:
  enum class Mode { kIdle, kJapanese, kEnglish };
  enum class Action {
    kForwardToMozc,     // Mozc handles the key as usual
    kRedrawEnglish,     // only the shown text changed
    kRevertAndRedraw,   // drop Mozc's composition silently, then redraw
    kReplayJapanese,    // drop Mozc's composition, retype `active_raw()`
    kReplayJapaneseF6,  // as above, then press F6 in Mozc
  };
  struct Commit {
    bool handled = false;
    bool revert_mozc = false;
    std::string text;
  };
  // Turns Japanese letters into the text Mozc would convert them to.
  using Freezer = std::function<std::string(const std::string& raw)>;

  MixedSession(const EnglishLexicon& lexicon, LearningStore& learning, Freezer freezer);

  Mode mode() const { return mode_; }
  const std::string& active_raw() const { return raw_; }
  const std::vector<Chunk>& chunks() const { return chunks_; }
  bool active() const { return mode_ != Mode::kIdle || !chunks_.empty(); }
  bool active_forced() const { return forced_.has_value(); }
  // Frozen text plus the English segment being typed.
  std::string PrefixDisplay() const;
  std::string EnglishPreedit() const;
  // Text before the caret that belongs to this composition.
  std::string ContextText() const;

  Action OnChar(char c, bool english_context);
  Action OnSpace(bool english_context, bool mozc_in_candidates, bool shift);
  Commit OnEnter(bool english_context, bool mozc_in_candidates);
  Action OnBackspace();
  // F10 (English) / F6 (Japanese). The bool tells whether the key was used.
  std::optional<Action> OnF10(bool mozc_in_candidates);
  std::optional<Action> OnF6();
  // Escape, focus change, password field: forget everything, learn nothing.
  void Reset();
  // Mozc committed text; the caller prepends PrefixDisplay() itself first.
  // Saves what the user fixed and clears the session.
  void Committed();
  // Mozc's preedit became empty while Japanese was active.
  void MozcPreeditEmpty();
  // A key Mozc handles itself (cursor movement, ...) made the typed letters
  // an unreliable copy of Mozc's composition; stop detecting until it ends.
  void DisableDetection() { raw_valid_ = false; }
  // A key forwarded to Mozc committed a conversion and started a new segment.
  void RestartJapanese(char c);
  // The text to commit now (frozen text and the English segment), for events
  // like focus out. Saves what the user fixed.
  std::string TakeText();

 private:
  Action ApplyJapanese(const std::string& new_raw);
  Action ApplyEnglish(const std::string& new_raw, bool english_context);
  void PushChunk(Chunk::Kind kind, const std::string& raw);
  void SaveLearning();
  void DropLastMora();
  bool FlipOnBoundary(bool english_context, bool mozc_in_candidates) const;

  const EnglishLexicon& lexicon_;
  LearningStore& learning_;
  Freezer freezer_;
  std::vector<Chunk> chunks_;
  Mode mode_ = Mode::kIdle;
  std::string raw_;
  std::optional<LearnedLang> forced_;
  bool raw_valid_ = true;
};

}  // namespace natsc::mixed

#endif  // NATSC_MIXED_SESSION_H_
