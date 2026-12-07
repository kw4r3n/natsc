#include "natsc_settings/settings_client.h"

#include <QByteArray>
#include <QDBusArgument>
#include <QDBusConnection>
#include <QDBusMessage>
#include <QDBusVariant>
#include <QProcess>

namespace natsc {
namespace {
constexpr char kPath[] = "fcitx://config/addon/natsc/Mozc";
}

SettingsClient::SettingsClient()
    : controller_("org.fcitx.Fcitx5", "/controller",
                  "org.fcitx.Fcitx.Controller1", QDBusConnection::sessionBus()) {
  controller_.setTimeout(5000);
}

bool SettingsClient::CheckVersionOrRestartServer() {
  return controller_.isValid();
}

bool SettingsClient::Read(QVariantMap* state) {
  const auto reply = controller_.call("GetConfig", kPath);
  if (reply.type() == QDBusMessage::ErrorMessage || reply.arguments().isEmpty()) return false;
  *state = qdbus_cast<QVariantMap>(reply.arguments().front().value<QDBusVariant>().variant());
  return state->contains("Data");
}

bool SettingsClient::GetConfig(mozc::config::Config* config) {
  QVariantMap state;
  if (!Read(&state)) return false;
  const auto decoded = QByteArray::fromBase64Encoding(
      state.value("Data").toString().toLatin1(),
      QByteArray::Base64Encoding | QByteArray::AbortOnBase64DecodingErrors);
  if (decoded.decodingStatus != QByteArray::Base64DecodingStatus::Ok) return false;
  return config->ParseFromArray(decoded.decoded.constData(), decoded.decoded.size());
}

bool SettingsClient::Request(const QVariantMap& request) {
  const auto reply = controller_.call("SetConfig", kPath, QVariant::fromValue(QDBusVariant(request)));
  if (reply.type() == QDBusMessage::ErrorMessage) return false;
  QVariantMap state;
  return Read(&state) && state.value("Error").toString().isEmpty();
}

bool SettingsClient::SetConfig(const mozc::config::Config& config) {
  const auto data = QByteArray::fromStdString(config.SerializeAsString()).toBase64();
  return Request({{"Data", QString::fromLatin1(data)}});
}

bool SettingsClient::ClearUserHistory() {
  return Request({{"Command", "ClearUserHistory"}});
}

bool SettingsClient::ClearUserPrediction() {
  return Request({{"Command", "ClearUserPrediction"}});
}

bool SettingsClient::ClearUnusedUserPrediction() {
  return Request({{"Command", "ClearUnusedUserPrediction"}});
}

bool SettingsClient::LaunchTool(absl::string_view mode, absl::string_view) {
  return mode == "dictionary_tool" && QProcess::startDetached("gtk-launch", {"natsc-dictionary"});
}

}  // namespace natsc
