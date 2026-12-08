#include <charconv>
#include <csignal>
#include <cstdlib>
#include <iostream>
#include <string>
#include <string_view>
#include <utility>

#include "zenz/zenz_unix_socket_path.h"
#include "zenz_scorer/jinen_prompt.h"
#include "zenz_scorer/llama_backend.h"
#include "zenz_scorer/posix_server.h"

namespace {
volatile std::sig_atomic_t stopped = 0;
void Stop(int) { stopped = 1; }

bool IsSafeApiKey(std::string_view api_key) {
  if (api_key.empty() || api_key.size() > 256) {
    return false;
  }
  for (const unsigned char c : api_key) {
    if (c < 0x21 || c > 0x7E || c == ':' || c == '\\') {
      return false;
    }
  }
  return true;
}
}  // namespace

int main(int argc, char** argv) {
  int port = 0;
  if (argc != 2) {
    std::cerr << "Usage: natsc_scorer PORT (NATSC_LLAMA_API_KEY required)\n";
    return 2;
  }
  const std::string_view value(argv[1]);
  const auto parsed = std::from_chars(value.data(), value.data() + value.size(), port);
  const char* key = std::getenv("NATSC_LLAMA_API_KEY");
  if (parsed.ec != std::errc() || parsed.ptr != value.data() + value.size() ||
      port < 1 || port > 65535 || !key || !*key) {
    std::cerr << "Invalid port or missing NATSC_LLAMA_API_KEY\n";
    return 2;
  }
  const std::string api_key(key);
  if (!IsSafeApiKey(api_key)) {
    std::cerr << "Invalid NATSC_LLAMA_API_KEY\n";
    return 2;
  }

  mozc::zenz_scorer::LlamaBackendOptions options;
  options.port = port;
  options.api_key = api_key;
  auto backend = mozc::zenz_scorer::CreateLlamaHttpBackend(std::move(options));
  mozc::zenz_scorer::PosixZenzScorerServer server(
      mozc::zenz::GetZenzUnixSocketPath(),
      [backend = std::move(backend)](const mozc::zenz_scorer::PosixZenzRequest& request) {
        auto prompt = mozc::zenz_scorer::NormalizeJinenPrompt(
            request.prompt, mozc::zenz_scorer::kMaxJinenPromptBytes);
        if (!prompt) {
          mozc::zenz_scorer::PosixZenzResponse response;
          response.debug = "jinen_prompt_normalization_failed";
          return response;
        }
        auto normalized = request;
        normalized.prompt = std::move(*prompt);
        return backend(normalized);
      });
  std::signal(SIGPIPE, SIG_IGN);
  std::signal(SIGINT, Stop);
  std::signal(SIGTERM, Stop);
  std::string error;
  if (!server.Start(&error)) {
    std::cerr << error << '\n';
    return 1;
  }
  while (!stopped) {
    if (!server.ServeOne(100, &error)) {
      std::cerr << error << '\n';
      return 1;
    }
  }
}
