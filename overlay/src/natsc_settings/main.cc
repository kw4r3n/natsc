#include <cstdio>
#include <unistd.h>
#include <iostream>
#include <memory>
#include <string>
#include <vector>

#include "base/init_mozc.h"
#include "client/client.h"
#include "natsc_profile/profile.h"
#include "natsc_settings/settings_client.h"
#include "natsc_settings/ui_language.h"

int RunConfigDialog(int argc, char* argv[]);

namespace {
class Factory final : public mozc::client::ClientFactoryInterface {
 public:
  std::unique_ptr<mozc::client::ClientInterface> NewClient() override {
    return std::make_unique<natsc::SettingsClient>();
  }
};
}

int main(int argc, char* argv[]) {
  std::vector<std::string> restart_arguments(argv, argv + argc);
  std::string profile_error;
  if (!natsc::EnsureUserProfileDirectory(&profile_error)) {
    if (!profile_error.empty()) {
      std::cerr << "natsc_settings: " << profile_error << '\n';
    }
    return 1;
  }
  mozc::InitMozc(argv[0], &argc, &argv);
  natsc::InitializeUiLanguage();
  Factory factory;
  mozc::client::ClientFactory::SetClientFactory(&factory);
  const int result = RunConfigDialog(argc, argv);
  mozc::client::ClientFactory::SetClientFactory(nullptr);
  if (result == natsc::kRestartForUiLanguage) {
    std::vector<char*> restart_argv;
    for (auto& argument : restart_arguments) restart_argv.push_back(argument.data());
    restart_argv.push_back(nullptr);
    execvp(restart_argv[0], restart_argv.data());
    std::perror("Could not reopen Natsc settings");
    return 1;
  }
  return result;
}
