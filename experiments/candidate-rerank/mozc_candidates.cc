#include <chrono>
#include <cstdlib>
#include <iostream>
#include <memory>
#include <string>
#include <unordered_set>
#include <vector>

#include "base/system_util.h"
#include "base/util.h"
#include "composer/composer.h"
#include "config/config_handler.h"
#include "converter/segments.h"
#include "data_manager/data_manager.h"
#include "engine/engine.h"
#include "protocol/commands.pb.h"
#include "protocol/config.pb.h"
#include "request/conversion_request.h"

// Experimental stdin/stdout TSV. Only public benchmark/synthetic input is used.
int main(int argc, char** argv) {
  if (argc != 3) return 2;
  mozc::SystemUtil::SetUserProfileDirectory(argv[2]);
  auto data = mozc::DataManager::CreateFromFile(argv[1]);
  if (!data.ok()) {
    std::cerr << data.status() << '\n';
    return 1;
  }
  auto engine = mozc::Engine::CreateEngine(*std::move(data));
  if (!engine.ok()) {
    std::cerr << engine.status() << '\n';
    return 1;
  }
  const auto converter = (*engine)->GetConverter();
  auto config = mozc::config::ConfigHandler::DefaultConfig();
  config.set_incognito_mode(true);
  mozc::commands::Request request;
  std::string line;
  while (std::getline(std::cin, line)) {
    const auto tab = line.find('\t');
    if (tab == std::string::npos ||
        line.find('\t', tab + 1) != std::string::npos)
      return 2;
    const auto id = line.substr(0, tab), key = line.substr(tab + 1);
    if (id.empty() || key.empty() || !mozc::Util::IsValidUtf8(key) ||
        mozc::Util::CharsLen(key) > 255)
      return 2;
    mozc::ConversionRequest::Options options;
    options.request_type = mozc::ConversionRequest::CONVERSION;
    options.max_conversion_candidates_size = 16;
    options.enable_user_history_for_conversion = false;
    options.use_actual_converter_for_realtime_conversion = true;
    mozc::composer::Composer composer(request, config);
    composer.SetPreeditTextForTestOnly(key);
    const auto conversion = mozc::ConversionRequestBuilder()
                                .SetComposer(composer)
                                .SetRequestView(request)
                                .SetConfigView(config)
                                .SetOptions(options)
                                .SetKey(key)
                                .Build();
    const auto started = std::chrono::steady_clock::now();
    mozc::Segments segments;
    if (!converter->StartConversion(conversion, &segments) ||
        segments.conversion_segments_size() == 0)
      return 1;
    std::string baseline;
    for (const auto& segment : segments.conversion_segments()) {
      if (segment.candidates_size() == 0) return 1;
      baseline += segment.candidate(0).value;
    }
    options.request_type = mozc::ConversionRequest::PREDICTION;
    const auto prediction = mozc::ConversionRequestBuilder()
                                .SetComposer(composer)
                                .SetRequestView(request)
                                .SetConfigView(config)
                                .SetOptions(options)
                                .SetKey(key)
                                .Build();
    mozc::Segments predicted;
    const bool available = converter->StartPrediction(prediction, &predicted);
    const auto elapsed = std::chrono::duration<double, std::milli>(
                             std::chrono::steady_clock::now() - started)
                             .count();
    std::cout << id << "\tbaseline\t" << key << '\t' << baseline << "\t0\t"
              << elapsed << '\n';
    std::unordered_set<std::string> seen;
    seen.insert(baseline);
    if (available && predicted.conversion_segments_size() == 1) {
      const auto& segment = predicted.conversion_segment(0);
      for (int i = 0; i < segment.candidates_size() && seen.size() < 8; ++i) {
        const auto& candidate = segment.candidate(i);
        if (candidate.key != key ||
            candidate.value.find_first_of("\t\r\n") != std::string::npos ||
            !seen.insert(candidate.value).second)
          continue;
        std::cout << id << "\tcandidate\t" << candidate.key << '\t'
                  << candidate.value << '\t' << candidate.cost << '\t'
                  << elapsed << '\n';
      }
    }
  }
}
