#ifndef NATSC_SETTINGS_CLIENT_H_
#define NATSC_SETTINGS_CLIENT_H_

#include <QDBusInterface>
#include <QVariantMap>
#include <memory>

#include "absl/strings/string_view.h"
#include "absl/time/time.h"
#include "client/client_interface.h"

namespace natsc {

// Reuse Mozc's config editors while directing their operations to embedded Natsc.
class SettingsClient final : public mozc::client::ClientInterface {
 public:
  SettingsClient();
  void SetIPCClientFactory(mozc::IPCClientFactoryInterface*) override {}
  void SetServerLauncher(
      std::unique_ptr<mozc::client::ServerLauncherInterface>) override {}
  bool IsValidRunLevel() const override { return false; }
  bool EnsureConnection() override { return false; }
  bool EnsureSession() override { return false; }
  bool CheckVersionOrRestartServer() override;
  bool SendKeyWithContext(const mozc::commands::KeyEvent&,
                          const mozc::commands::Context&,
                          mozc::commands::Output*) override {
    return false;
  }
  bool TestSendKeyWithContext(const mozc::commands::KeyEvent&,
                              const mozc::commands::Context&,
                              mozc::commands::Output*) override {
    return false;
  }
  bool SendCommandWithContext(const mozc::commands::SessionCommand&,
                              const mozc::commands::Context&,
                              mozc::commands::Output*) override {
    return false;
  }
  bool IsDirectModeCommand(const mozc::commands::KeyEvent&) const override {
    return false;
  }
  bool GetConfig(mozc::config::Config* config) override;
  bool SetConfig(const mozc::config::Config& config) override;
  bool ClearUserHistory() override;
  bool ClearUserPrediction() override;
  bool ClearUnusedUserPrediction() override;
  bool Shutdown() override { return false; }
  bool SyncData() override { return false; }
  bool Reload() override { return false; }
  bool Cleanup() override { return false; }
  void Reset() override {}
  bool PingServer() const override { return false; }
  bool NoOperation() override { return false; }
  void EnableCascadingWindow(bool) override {}
  void set_timeout(absl::Duration) override {}
  void set_suppress_error_dialog(bool) override {}
  void set_client_capability(const mozc::commands::Capability&) override {}
  bool LaunchTool(absl::string_view mode, absl::string_view argument) override;
  bool LaunchToolWithProtoBuf(const mozc::commands::Output&) override {
    return false;
  }
  bool OpenBrowser(absl::string_view) override { return false; }

 private:
  bool Read(QVariantMap* state);
  bool Request(const QVariantMap& request);
  QDBusInterface controller_;
};

}  // namespace natsc
#endif
