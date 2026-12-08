// Natsc mixed Japanese/English input: the state of one composition. MIT
// licensed.
#include "natsc_mixed/session.h"

#include <utility>

#include "natsc_mixed/romaji.h"

namespace natsc::mixed {
namespace {

std::string TrimOneSpace(std::string text) {
  if (!text.empty()) text.pop_back();
  return text;
}

}  // namespace

MixedSession::MixedSession(const EnglishLexicon& lexicon, LearningStore& learning, Freezer freezer)
    : lexicon_(lexicon), learning_(learning), freezer_(std::move(freezer)) {}

std::string MixedSession::PrefixDisplay() const {
  std::string text;
  for (const Chunk& chunk : chunks_) text += chunk.display;
  return text;
}

std::string MixedSession::EnglishPreedit() const {
  return PrefixDisplay() + (mode_ == Mode::kEnglish ? raw_ : std::string());
}

std::string MixedSession::ContextText() const { return PrefixDisplay(); }

void MixedSession::PushChunk(Chunk::Kind kind, const std::string& raw) {
  Chunk chunk;
  chunk.kind = kind;
  chunk.raw = raw;
  if (kind == Chunk::Kind::kJapanese && freezer_) chunk.display = freezer_(raw);
  if (chunk.display.empty()) chunk.display = raw;
  chunks_.push_back(std::move(chunk));
}

void MixedSession::SaveLearning() {
  for (const Chunk& chunk : chunks_) {
    if (chunk.forced) learning_.Record(chunk.raw, *chunk.forced);
  }
  if (forced_ && mode_ != Mode::kIdle && !raw_.empty()) learning_.Record(raw_, *forced_);
}

void MixedSession::Reset() {
  chunks_.clear();
  mode_ = Mode::kIdle;
  raw_.clear();
  forced_.reset();
  raw_valid_ = true;
}

void MixedSession::Committed() {
  SaveLearning();
  Reset();
}

std::string MixedSession::TakeText() {
  std::string text = EnglishPreedit();
  SaveLearning();
  Reset();
  return text;
}

void MixedSession::MozcPreeditEmpty() {
  if (mode_ != Mode::kJapanese) return;
  mode_ = Mode::kIdle;
  raw_.clear();
  forced_.reset();
  raw_valid_ = true;
}

void MixedSession::RestartJapanese(char c) {
  mode_ = Mode::kJapanese;
  raw_ = std::string(1, c);
  forced_.reset();
  raw_valid_ = true;
}

MixedSession::Action MixedSession::ApplyJapanese(const std::string& new_raw) {
  if (forced_) {
    raw_ = new_raw;
    return Action::kForwardToMozc;
  }
  const JapaneseDecision decision = AnalyzeJapaneseTail(new_raw, lexicon_, learning_);
  switch (decision.action) {
    case JapaneseAction::kStayJapanese:
      raw_ = new_raw;
      return Action::kForwardToMozc;
    case JapaneseAction::kFlipAllToEnglish:
      mode_ = Mode::kEnglish;
      raw_ = new_raw;
      return Action::kRevertAndRedraw;
    case JapaneseAction::kSplitJpEn:
      if (decision.en_start > 0) PushChunk(Chunk::Kind::kJapanese, new_raw.substr(0, decision.en_start));
      mode_ = Mode::kEnglish;
      raw_ = new_raw.substr(decision.en_start);
      return Action::kRevertAndRedraw;
    case JapaneseAction::kSplitJpEnJp:
      if (decision.en_start > 0) PushChunk(Chunk::Kind::kJapanese, new_raw.substr(0, decision.en_start));
      PushChunk(Chunk::Kind::kEnglish,
                new_raw.substr(decision.en_start, decision.en_end - decision.en_start));
      mode_ = Mode::kJapanese;
      raw_ = new_raw.substr(decision.en_end);
      return Action::kReplayJapanese;
  }
  return Action::kForwardToMozc;
}

MixedSession::Action MixedSession::ApplyEnglish(const std::string& new_raw, bool english_context) {
  if (forced_) {
    raw_ = new_raw;
    return Action::kRedrawEnglish;
  }
  const EnglishDecision decision = AnalyzeEnglishTail(new_raw, english_context, lexicon_, learning_);
  switch (decision.action) {
    case EnglishAction::kStayEnglish:
      raw_ = new_raw;
      return Action::kRedrawEnglish;
    case EnglishAction::kFlipAllToJapanese:
      mode_ = Mode::kJapanese;
      raw_ = new_raw;
      raw_valid_ = true;
      return Action::kReplayJapanese;
    case EnglishAction::kSplitEnJp:
      PushChunk(Chunk::Kind::kEnglish, new_raw.substr(0, decision.jp_start));
      mode_ = Mode::kJapanese;
      raw_ = new_raw.substr(decision.jp_start);
      raw_valid_ = true;
      return Action::kReplayJapanese;
  }
  return Action::kRedrawEnglish;
}

MixedSession::Action MixedSession::OnChar(char c, bool english_context) {
  const bool letter = IsAsciiLetter(c);
  switch (mode_) {
    case Mode::kIdle: {
      forced_.reset();
      const bool english_chunks =
          !chunks_.empty() && chunks_.back().kind == Chunk::Kind::kEnglish;
      if (english_chunks || IsAsciiUpper(c) || english_context) {
        mode_ = Mode::kEnglish;
        raw_.clear();
        return ApplyEnglish(std::string(1, c), english_context);
      }
      mode_ = Mode::kJapanese;
      raw_.clear();
      raw_valid_ = true;
      if (letter || IsJapanesePassthroughChar(c)) return ApplyJapanese(std::string(1, c));
      raw_valid_ = false;
      return Action::kForwardToMozc;
    }
    case Mode::kJapanese:
      if (!raw_valid_) return Action::kForwardToMozc;
      if (letter || IsJapanesePassthroughChar(c)) return ApplyJapanese(raw_ + c);
      raw_valid_ = false;
      return Action::kForwardToMozc;
    case Mode::kEnglish:
      return ApplyEnglish(raw_ + c, english_context);
  }
  return Action::kForwardToMozc;
}

bool MixedSession::FlipOnBoundary(bool english_context, bool mozc_in_candidates) const {
  return mode_ == Mode::kJapanese && raw_valid_ && !forced_ && !mozc_in_candidates &&
         ShouldFlipJapaneseToEnglishOnBoundary(raw_, english_context, lexicon_, learning_);
}

MixedSession::Action MixedSession::OnSpace(bool english_context, bool mozc_in_candidates,
                                           bool shift) {
  switch (mode_) {
    case Mode::kEnglish: {
      if (shift && !raw_.empty()) {
        mode_ = Mode::kJapanese;
        raw_valid_ = true;
        forced_.reset();
        return Action::kReplayJapanese;
      }
      Chunk chunk;
      chunk.kind = Chunk::Kind::kEnglish;
      chunk.raw = raw_ + " ";
      chunk.display = raw_ + " ";
      chunk.forced = forced_;
      chunks_.push_back(std::move(chunk));
      mode_ = Mode::kIdle;
      raw_.clear();
      forced_.reset();
      return Action::kRedrawEnglish;
    }
    case Mode::kJapanese:
      if (FlipOnBoundary(english_context, mozc_in_candidates)) {
        Chunk chunk;
        chunk.kind = Chunk::Kind::kEnglish;
        chunk.raw = raw_ + " ";
        chunk.display = raw_ + " ";
        chunks_.push_back(std::move(chunk));
        mode_ = Mode::kIdle;
        raw_.clear();
        forced_.reset();
        return Action::kRevertAndRedraw;
      }
      return Action::kForwardToMozc;
    case Mode::kIdle:
      if (chunks_.empty()) return Action::kForwardToMozc;
      chunks_.push_back({Chunk::Kind::kEnglish, " ", " ", std::nullopt});
      return Action::kRedrawEnglish;
  }
  return Action::kForwardToMozc;
}

MixedSession::Commit MixedSession::OnEnter(bool english_context, bool mozc_in_candidates) {
  switch (mode_) {
    case Mode::kJapanese:
      if (FlipOnBoundary(english_context, mozc_in_candidates)) {
        Commit commit{true, true, PrefixDisplay() + raw_};
        SaveLearning();
        Reset();
        return commit;
      }
      return {};
    case Mode::kEnglish: {
      Commit commit{true, false, EnglishPreedit()};
      SaveLearning();
      Reset();
      return commit;
    }
    case Mode::kIdle:
      if (chunks_.empty()) return {};
      Commit commit{true, false, PrefixDisplay()};
      SaveLearning();
      Reset();
      return commit;
  }
  return {};
}

void MixedSession::DropLastMora() {
  const RomajiParse parse = ParseStandardRomaji(ToLowerAscii(raw_));
  size_t keep = 0;
  if (!parse.valid_prefix || !parse.complete) {
    keep = raw_.empty() ? 0 : raw_.size() - 1;
  } else {
    keep = parse.mora_boundaries.size() >= 2
               ? parse.mora_boundaries[parse.mora_boundaries.size() - 2]
               : 0;
  }
  raw_.resize(keep);
}

MixedSession::Action MixedSession::OnBackspace() {
  switch (mode_) {
    case Mode::kEnglish:
      if (!raw_.empty()) raw_.pop_back();
      forced_.reset();
      if (raw_.empty()) mode_ = Mode::kIdle;
      return Action::kRedrawEnglish;
    case Mode::kJapanese:
      if (!raw_valid_) return Action::kForwardToMozc;
      DropLastMora();
      if (raw_.empty()) {
        mode_ = Mode::kIdle;
        forced_.reset();
      }
      return Action::kForwardToMozc;
    case Mode::kIdle: {
      if (chunks_.empty()) return Action::kForwardToMozc;
      Chunk last = std::move(chunks_.back());
      chunks_.pop_back();
      if (last.kind == Chunk::Kind::kEnglish) {
        const std::string raw = TrimOneSpace(last.raw);
        if (!raw.empty()) {
          mode_ = Mode::kEnglish;
          raw_ = raw;
        }
        return Action::kRedrawEnglish;
      }
      mode_ = Mode::kJapanese;
      raw_ = last.raw;
      raw_valid_ = true;
      DropLastMora();
      if (raw_.empty()) {
        mode_ = Mode::kIdle;
        return Action::kRedrawEnglish;
      }
      return Action::kReplayJapanese;
    }
  }
  return Action::kForwardToMozc;
}

std::optional<MixedSession::Action> MixedSession::OnF10(bool mozc_in_candidates) {
  switch (mode_) {
    case Mode::kJapanese:
      if (!raw_valid_ || raw_.empty()) return std::nullopt;
      forced_ = LearnedLang::kEnglish;
      if (mozc_in_candidates) return Action::kForwardToMozc;
      mode_ = Mode::kEnglish;
      return Action::kRevertAndRedraw;
    case Mode::kEnglish:
      if (raw_.empty()) return std::nullopt;
      forced_ = LearnedLang::kEnglish;
      return Action::kRedrawEnglish;
    case Mode::kIdle: {
      if (chunks_.empty()) return std::nullopt;
      Chunk last = std::move(chunks_.back());
      chunks_.pop_back();
      std::string raw = last.raw;
      while (!raw.empty() && raw.back() == ' ') raw.pop_back();
      if (raw.empty()) return Action::kRedrawEnglish;
      mode_ = Mode::kEnglish;
      raw_ = raw;
      forced_ = LearnedLang::kEnglish;
      return Action::kRedrawEnglish;
    }
  }
  return std::nullopt;
}

std::optional<MixedSession::Action> MixedSession::OnF6() {
  switch (mode_) {
    case Mode::kEnglish:
      if (raw_.empty()) return std::nullopt;
      mode_ = Mode::kJapanese;
      raw_valid_ = true;
      forced_ = LearnedLang::kJapanese;
      return Action::kReplayJapaneseF6;
    case Mode::kJapanese:
      if (!raw_valid_ || raw_.empty()) return std::nullopt;
      forced_ = LearnedLang::kJapanese;
      return Action::kForwardToMozc;
    case Mode::kIdle: {
      if (chunks_.empty() || chunks_.back().kind != Chunk::Kind::kEnglish) return std::nullopt;
      Chunk last = std::move(chunks_.back());
      chunks_.pop_back();
      std::string raw = last.raw;
      while (!raw.empty() && raw.back() == ' ') raw.pop_back();
      if (raw.empty()) return Action::kRedrawEnglish;
      mode_ = Mode::kJapanese;
      raw_ = raw;
      raw_valid_ = true;
      forced_ = LearnedLang::kJapanese;
      return Action::kReplayJapaneseF6;
    }
  }
  return std::nullopt;
}

}  // namespace natsc::mixed
