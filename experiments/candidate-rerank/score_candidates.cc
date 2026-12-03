#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <iostream>
#include <limits>
#include <memory>
#include <stdexcept>
#include <string>
#include <string_view>
#include <vector>

#include "ggml-backend.h"
#include "llama.h"

namespace {
using Tokens = std::vector<llama_token>;
using Clock = std::chrono::steady_clock;

double LogProbability(const float* logits, int count, int target) {
  if (target < 0 || target >= count || count == 0)
    throw std::runtime_error("invalid target");
  const float maximum = *std::max_element(logits, logits + count);
  if (!std::isfinite(maximum)) throw std::runtime_error("nonfinite logits");
  double sum = 0;
  for (int i = 0; i < count; ++i)
    sum += std::exp(static_cast<double>(logits[i]) - maximum);
  const double score =
      static_cast<double>(logits[target]) - maximum - std::log(sum);
  if (!std::isfinite(score)) throw std::runtime_error("nonfinite score");
  return score;
}

std::vector<std::string> Split(const std::string& text) {
  std::vector<std::string> fields;
  size_t start = 0;
  do {
    const auto end = text.find('\t', start);
    fields.push_back(
        text.substr(start, end == std::string::npos ? end : end - start));
    if (end == std::string::npos) break;
    start = end + 1;
  } while (true);
  return fields;
}

std::string Unhex(const std::string& text) {
  if (text.size() % 2 != 0 || text.size() > 16384)
    throw std::runtime_error("invalid hex size");
  std::string result;
  for (size_t i = 0; i < text.size(); i += 2) {
    auto digit = [](char c) -> unsigned {
      if (c >= '0' && c <= '9') return c - '0';
      if (c >= 'a' && c <= 'f') return c - 'a' + 10;
      throw std::runtime_error("invalid hex digit");
    };
    result += static_cast<char>((digit(text[i]) << 4) | digit(text[i + 1]));
  }
  return result;
}

std::string Hex(std::string_view text) {
  constexpr char digits[] = "0123456789abcdef";
  std::string result;
  for (unsigned char c : text) {
    result += digits[c >> 4];
    result += digits[c & 15];
  }
  return result;
}

double Milliseconds(Clock::time_point start) {
  return std::chrono::duration<double, std::milli>(Clock::now() - start)
      .count();
}

class Scorer {
 public:
  explicit Scorer(const char* path) {
    auto model_params = llama_model_default_params();
    model_params.n_gpu_layers = 0;
    model_.reset(llama_model_load_from_file(path, model_params));
    if (!model_) throw std::runtime_error("model load failed");
    vocab_ = llama_model_get_vocab(model_.get());
    auto params = llama_context_default_params();
    params.n_ctx = 1024;
    params.n_batch = 512;
    params.n_ubatch = 512;
    params.n_threads = 4;
    params.n_threads_batch = 4;
    params.no_perf = true;
    context_.reset(llama_init_from_model(model_.get(), params));
    if (!context_) throw std::runtime_error("context init failed");
  }

  Tokens Tokenize(const std::string& text) const {
    int count =
        llama_tokenize(vocab_, text.data(), static_cast<int>(text.size()),
                       nullptr, 0, false, true);
    if (count == std::numeric_limits<int>::min())
      throw std::runtime_error("token count overflow");
    Tokens tokens(static_cast<size_t>(std::abs(count)));
    count = llama_tokenize(vocab_, text.data(), static_cast<int>(text.size()),
                           tokens.data(), static_cast<int>(tokens.size()),
                           false, true);
    if (count < 0) throw std::runtime_error("tokenization failed");
    tokens.resize(count);
    return tokens;
  }

  void Clear() {
    llama_memory_clear(llama_get_memory(context_.get()), false);
    cached_.clear();
  }

  // Reuse only the verified common prefix; re-evaluate its last token for
  // logits.
  int Decode(const Tokens& input, size_t first_logit) {
    if (input.empty() || input.size() > 512 || first_logit >= input.size())
      throw std::runtime_error("token range out of bounds");
    size_t keep = 0;
    while (keep < cached_.size() && keep < input.size() &&
           cached_[keep] == input[keep])
      ++keep;
    keep = std::min(keep, first_logit);
    if (!llama_memory_seq_rm(llama_get_memory(context_.get()), 0,
                             static_cast<int>(keep), -1))
      throw std::runtime_error("cache trim failed");
    auto batch = llama_batch_init(static_cast<int>(input.size() - keep), 0, 1);
    batch.n_tokens = static_cast<int>(input.size() - keep);
    for (int i = 0; i < batch.n_tokens; ++i) {
      batch.token[i] = input[keep + i];
      batch.pos[i] = static_cast<int>(keep) + i;
      batch.n_seq_id[i] = 1;
      batch.seq_id[i][0] = 0;
      batch.logits[i] = keep + i >= first_logit;
    }
    const int code = llama_decode(context_.get(), batch);
    llama_batch_free(batch);
    if (code != 0) throw std::runtime_error("decode failed");
    cached_ = input;
    return static_cast<int>(keep);
  }

  double Score(const Tokens& prefix, const std::string& prompt,
               const std::string& candidate, size_t* scored_tokens) {
    auto target = Tokenize(prompt + candidate);
    if (target.size() <= prefix.size() ||
        !std::equal(prefix.begin(), prefix.end(), target.begin()))
      throw std::runtime_error("unstable prompt/candidate token boundary");
    const auto eos = llama_vocab_eos(vocab_);
    if (eos < 0) throw std::runtime_error("model has no EOS");
    target.push_back(eos);
    Tokens input(target.begin(), target.end() - 1);
    const auto decoded_start = Decode(input, prefix.size() - 1);
    double score = 0;
    for (size_t position = prefix.size(); position < target.size();
         ++position) {
      const auto* logits = llama_get_logits_ith(
          context_.get(), static_cast<int>(position - 1) - decoded_start);
      if (!logits) throw std::runtime_error("missing logits");
      score += LogProbability(logits, llama_vocab_n_tokens(vocab_),
                              target[position]);
    }
    *scored_tokens = target.size() - prefix.size();
    return score;
  }

  std::pair<std::string, std::string> Greedy(const Tokens& prompt) {
    Tokens input = prompt;
    std::string output;
    for (int step = 0; step < 64; ++step) {
      Decode(input, input.size() - 1);
      const auto* logits = llama_get_logits_ith(context_.get(), -1);
      if (!logits) throw std::runtime_error("missing greedy logits");
      const int count = llama_vocab_n_tokens(vocab_);
      const auto token = static_cast<llama_token>(
          std::max_element(logits, logits + count) - logits);
      if (llama_vocab_is_eog(vocab_, token)) return {output, "eos"};
      std::vector<char> piece(32);
      int size = llama_token_to_piece(vocab_, token, piece.data(),
                                      static_cast<int>(piece.size()), 0, true);
      if (size < 0) {
        piece.resize(-size);
        size = llama_token_to_piece(vocab_, token, piece.data(),
                                    static_cast<int>(piece.size()), 0, true);
      }
      if (size < 0) throw std::runtime_error("piece conversion failed");
      output.append(piece.data(), size);
      size_t stop = output.find_first_of("\n\r");
      for (int i = 0; i < 16; ++i) {
        std::string marker = "\xee\xb8";
        marker += static_cast<char>(0x80 + i);
        stop = std::min(stop, output.find(marker));
      }
      if (stop != std::string::npos) return {output.substr(0, stop), "marker"};
      input.push_back(token);
    }
    return {output, "limit"};
  }

 private:
  std::unique_ptr<llama_model, decltype(&llama_model_free)> model_{
      nullptr, llama_model_free};
  std::unique_ptr<llama_context, decltype(&llama_free)> context_{nullptr,
                                                                 llama_free};
  const llama_vocab* vocab_ = nullptr;
  Tokens cached_;
};
}  // namespace

int main(int argc, char** argv) {
  if (argc == 2 && std::string(argv[1]) == "--self-test") {
    const float logits[] = {1000 + std::log(.1f), 1000 + std::log(.9f)};
    if (std::abs(LogProbability(logits, 2, 1) - std::log(.9)) > .0001) return 1;
    if (Unhex(Hex("紙\t\n")) != "紙\t\n") return 1;
    try {
      Unhex("zz");
      return 1;
    } catch (const std::runtime_error&) {
    }
    std::cout << "log-softmax and transport self-check: OK\n";
    return 0;
  }
  if (argc != 2) return 2;
  llama_log_set([](ggml_log_level, const char*, void*) {}, nullptr);
  ggml_backend_load_all();
  try {
    Scorer scorer(argv[1]);
    std::string line;
    while (std::getline(std::cin, line)) {
      const auto fields = Split(line);
      if (fields.size() < 3 || fields.size() > 11 || fields[0].empty())
        return 2;
      const auto prompt = Unhex(fields[1]);
      const auto tokens = scorer.Tokenize(prompt);
      if (tokens.empty()) return 2;
      scorer.Clear();
      auto started = Clock::now();
      const auto greedy = scorer.Greedy(tokens);
      const auto greedy_ms = Milliseconds(started);
      scorer.Clear();
      started = Clock::now();
      std::vector<double> scores;
      std::vector<size_t> counts;
      for (size_t i = 2; i < fields.size(); ++i) {
        size_t count = 0;
        scores.push_back(
            scorer.Score(tokens, prompt, Unhex(fields[i]), &count));
        counts.push_back(count);
      }
      const auto rerank_ms = Milliseconds(started);
      std::cout.precision(12);
      std::cout << fields[0] << '\t' << Hex(greedy.first) << '\t' << greedy_ms
                << '\t' << rerank_ms << '\t' << greedy.second << '\t';
      for (size_t i = 0; i < scores.size(); ++i)
        std::cout << (i ? "," : "") << scores[i];
      std::cout << '\t';
      for (size_t i = 0; i < counts.size(); ++i)
        std::cout << (i ? "," : "") << counts[i];
      std::cout << '\n' << std::flush;
    }
  } catch (const std::exception& error) {
    std::cerr << error.what() << '\n';
    return 1;
  }
  llama_backend_free();
}
