#include <QApplication>
#include <QByteArray>
#include <QCheckBox>
#include <QComboBox>
#include <QDBusConnection>
#include <QDBusInterface>
#include <QDBusMessage>
#include <QDBusVariant>
#include <QDialogButtonBox>
#include <QDir>
#include <QPushButton>
#include <QTabWidget>
#include <QTimer>
#include <QSettings>
#include <QLocale>
#include <QLabel>
#include <QLineEdit>
#include <QPalette>
#include <QScrollArea>
#include <QScrollBar>
#include <QMessageBox>
#include <QTranslator>
#include <QVBoxLayout>
#include <chrono>
#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <memory>
#include <optional>
#include <string>
#include <thread>
#include "base/system_util.h"
#include "client/client.h"
#include "gui/config_dialog/config_dialog.h"
#include "natsc_settings/settings_client.h"
#include "natsc_settings/ui_language.h"

namespace {
void Check(bool condition, const char* what) {
  if (!condition) { std::cerr << "FAIL: " << what << '\n'; std::exit(1); }
}
class Factory final : public mozc::client::ClientFactoryInterface {
 public:
  std::unique_ptr<mozc::client::ClientInterface> NewClient() override {
    return std::make_unique<natsc::SettingsClient>();
  }
};
}

int main(int argc, char** argv) {
  Q_INIT_RESOURCE(qrc_config_dialog);
  namespace fs = std::filesystem;
  const char* config_home = std::getenv("XDG_CONFIG_HOME");
  Check(config_home && fs::path(config_home).string().find("/build/") != std::string::npos, "isolated profile required");
  const auto profile = fs::path(config_home) / "natsc";
  mozc::SystemUtil::SetUserProfileDirectory(profile.string());
  const char* requested = std::getenv("NATSC_TEST_UI_LANGUAGE");
  const QString language = requested ? QString::fromUtf8(requested) : QStringLiteral("ja");
  { QSettings settings(QString::fromStdString((profile / "ui.ini").string()), QSettings::IniFormat);
    settings.setValue("UI/Language", language); settings.sync();
    Check(settings.status() == QSettings::NoError, "save test language"); }
  natsc::InitializeUiLanguage();
  QApplication app(argc, argv);
  if (std::getenv("NATSC_TEST_DARK")) {
    auto palette = app.palette();
    for (const auto& [role, color] : {
        std::pair{QPalette::Window, "#171d24"}, {QPalette::WindowText, "#edf2f7"},
        {QPalette::Base, "#212a34"}, {QPalette::AlternateBase, "#293441"},
        {QPalette::Text, "#edf2f7"}, {QPalette::Button, "#212a34"},
        {QPalette::ButtonText, "#edf2f7"}, {QPalette::Highlight, "#2f6fa6"},
        {QPalette::HighlightedText, "#ffffff"}, {QPalette::Mid, "#738193"},
        {QPalette::Midlight, "#394655"}, {QPalette::PlaceholderText, "#acb8c6"}}) {
      palette.setColor(role, QColor(color));
    }
    palette.setColor(QPalette::Disabled, QPalette::Text, QColor("#8c99a8"));
    palette.setColor(QPalette::Disabled, QPalette::ButtonText, QColor("#8c99a8"));
    app.setPalette(palette);
  }
  QTranslator translator;
  Check(translator.load(QLocale(), "config_dialog", "_", ":/", ".qm"), "language resource");
  app.installTranslator(&translator);
  Check((QLocale().language() == QLocale::Japanese) == (language == "ja"), "explicit language overrides OS");
  Factory factory;
  mozc::client::ClientFactory::SetClientFactory(&factory);
  {
    const auto previous = app.palette();
    auto palette = previous;
    palette.setColor(QPalette::Highlight, QColor("#102030"));
    palette.setColor(QPalette::HighlightedText, QColor(Qt::black));
    palette.setColor(QPalette::Base, QColor(Qt::white));
    palette.setColor(QPalette::Text, QColor(Qt::black));
    palette.setColor(QPalette::PlaceholderText, QColor(0, 0, 0, 20));
    app.setPalette(palette);
    QDialog probe;
    auto* probe_layout = new QVBoxLayout(&probe);
    auto* field = new QLineEdit(&probe);
    probe_layout->addWidget(field);
    natsc::AddUiLanguageSelector(probe);
    Check(probe.palette().color(QPalette::Highlight) == QColor("#102030"), "system accent preserved");
    Check(app.palette().color(QPalette::HighlightedText) == QColor(Qt::white), "dark highlight has readable text");
    Check(app.palette().color(QPalette::PlaceholderText) == QColor("#666666"), "placeholder is readable and distinct");
    field->ensurePolished();
    Check(field->palette().color(QPalette::HighlightedText) == QColor(Qt::white), "styled field keeps readable selection text");
    Check(field->palette().color(QPalette::PlaceholderText) == QColor("#666666"), "styled field keeps readable placeholder");
    field->setEnabled(false);
    Check(field->palette().color(QPalette::Disabled, QPalette::Text) == palette.color(QPalette::Disabled, QPalette::Text), "disabled text keeps native palette");
    app.setPalette(previous);
  }
  natsc::SettingsClient client;
  mozc::config::Config initial;
  Check(client.GetConfig(&initial), "bridge read");
  if (argc > 1 && std::string(argv[1]) == "--restart") {
    Check(initial.preedit_method() == mozc::config::Config::KANA, "kana survived process restart");
    Check(initial.punctuation_method() == mozc::config::Config::COMMA_PERIOD, "punctuation survived process restart");
    Check(!initial.use_zenz_live_correction(), "legacy INI did not enable AI");
    Check(initial.use_live_conversion(), "legacy INI did not disable live conversion");
    Check(!initial.use_zenz_strict_reading_preservation(), "explicit strict-reading choice preserved");
    Check(initial.custom_roman_table() == "ka\tか\t\n", "roman table survived process restart");
    std::cout << "PASS: full settings process restart and legacy INI isolation\n";
    return 0;
  }
  if (argc > 1 && std::string(argv[1]) == "--language-selector") {
    mozc::gui::ConfigDialog dialog;
    natsc::AddUiLanguageSelector(dialog);
    Check(!dialog.styleSheet().isEmpty(), "appearance embedded in the settings binary");
    auto* title = dialog.findChild<QLabel*>("natscTitle");
    Check(title && title->text() == (language == "ja" ? QString::fromUtf8("Natsc 設定") : QStringLiteral("Natsc Settings")), "localized settings heading");
    auto* selector = dialog.findChild<QComboBox*>("natscUiLanguage");
    auto* input = dialog.findChild<QComboBox*>("inputModeComboBox");
    auto* buttons = dialog.findChild<QDialogButtonBox*>("configDialogButtonBox");
    Check(selector && input && buttons, "language selector controls");
    for (const auto* code : {"en", "fr", "de", "hu"}) {
      for (const auto* feature : {"Enabled", "Completion", "Spelling", "Prediction", "Learning"}) {
        const auto key = QString("Latin_%1/%2").arg(code, feature);
        auto* control = dialog.findChild<QCheckBox*>(QString("natscLatin_%1_%2").arg(code, feature));
        const bool initial = std::string(feature) != "Enabled";
        Check(control && control->isChecked() == initial, "per-language feature defaults");
        control->click();
        QSettings saved(QString::fromStdString((profile / "ui.ini").string()), QSettings::IniFormat);
        Check(saved.value(key).toBool() == !initial, "each language feature saved independently");
        control->click();
      }
    }
    auto* design = dialog.findChild<QComboBox*>("natscCandidateDesign");
    Check(design && design->currentIndex() == 0, "Qt Quick design default");
    design->setCurrentIndex(1);
    {
      mozc::gui::ConfigDialog reopened;
      natsc::AddUiLanguageSelector(reopened);
      Check(reopened.findChild<QComboBox*>("natscCandidateDesign")->currentIndex() == 1, "candidate design survives reopening");
    }
    design->setCurrentIndex(0);
    auto* latin = dialog.findChild<QCheckBox*>("natscLatin_en_Enabled");
    Check(latin && !latin->isChecked(), "foreign completion defaults off");
    latin->click();
    {
      QSettings saved(QString::fromStdString((profile / "ui.ini").string()), QSettings::IniFormat);
      Check(saved.value("Latin_en/Enabled").toBool(), "foreign completion enabled and saved");
      Check(saved.value("UI/Language").toString() == language, "completion toggle preserves UI language");
    }
    {
      mozc::gui::ConfigDialog reopened;
      natsc::AddUiLanguageSelector(reopened);
      Check(reopened.findChild<QCheckBox*>("natscLatin_en_Enabled")->isChecked(), "completion choice survives reopening");
    }
    latin->click();
    {
      QSettings saved(QString::fromStdString((profile / "ui.ini").string()), QSettings::IniFormat);
      Check(!saved.value("Latin_en/Enabled").toBool(), "foreign completion disabled and saved");
    }
    const int old_index = selector->currentIndex();
    input->setCurrentIndex(input->currentIndex() == 0 ? 1 : 0);
    const int edited = input->currentIndex();
    QTimer::singleShot(0, [&] {
      auto* prompt = qobject_cast<QMessageBox*>(app.activeModalWidget());
      Check(prompt != nullptr, "unsaved language-switch confirmation");
      prompt->done(QMessageBox::No);
    });
    const auto next = language == "ja" ? "en" : "ja";
    selector->setCurrentIndex(selector->findData(next));
    Check(selector->currentIndex() == old_index && input->currentIndex() == edited, "cancel preserves unsaved settings and language");
    buttons->button(QDialogButtonBox::Apply)->setEnabled(false);
    QTimer::singleShot(0, [&] { selector->setCurrentIndex(selector->findData(next)); });
    Check(app.exec() == natsc::kRestartForUiLanguage, "language switch requests reopen");
    QSettings settings(QString::fromStdString((profile / "ui.ini").string()), QSettings::IniFormat);
    Check(settings.value("UI/Language").toString() == next, "selected language persisted");
    mozc::config::Config after;
    Check(client.GetConfig(&after) && after.SerializeAsString() == initial.SerializeAsString(), "language selection did not save unsaved conversion changes");
    std::cout << "PASS: language selector preserves edits on cancel and reopens on change\n";
    return 0;
  }
  initial.set_preedit_method(mozc::config::Config::ROMAN);
  initial.set_use_zenz_strict_reading_preservation(false);
  initial.set_use_zenz_live_correction(false);
  initial.set_session_keymap(mozc::config::Config::CUSTOM);
  initial.set_custom_keymap_table("status\tkey\tcommand\nDirectInput\tCtrl j\tIMEOn\nPrecomposition\tCtrl j\tIMEOff\n");
  initial.set_custom_roman_table("ka\tか\t\n");
  Check(client.SetConfig(initial), "bridge write");
  {
    mozc::gui::ConfigDialog dialog;
    natsc::AddUiLanguageSelector(dialog);
    dialog.resize(800, 740);
    dialog.show();
    app.processEvents();
    auto* tabs = dialog.findChild<QTabWidget*>("configDialogTabWidget");
    Check(tabs && tabs->count() == 6, "five Mozc tabs and per-language settings");
    const char* names[] = {"basicTab", "dictionaryTab", "inputsupport_tab", "suggestionsTab", "privacyTab", "natscForeignTab"};
    for (int index = 0; index < tabs->count(); ++index) {
      Check(tabs->widget(index)->objectName() == names[index], "Linux tab identity");
      tabs->setCurrentIndex(index);
      app.processEvents();
      if (index == 2) {
        auto* scroll = tabs->widget(index)->findChild<QScrollArea*>();
        Check(scroll && scroll->horizontalScrollBar()->maximum() == 0, "Advanced controls fit without horizontal scrolling");
      }
      if (const auto* output = std::getenv("NATSC_SETTINGS_SCREENSHOTS")) {
        QDir().mkpath(output);
        Check(dialog.grab().save(QString::fromUtf8(output) + "/" + names[index] + ".png"), "render screenshot");
      }
      std::cout << "TAB: " << tabs->tabText(index).toStdString() << '\n';
    }
    Check(tabs->tabText(0) == (language == "ja" ? QString::fromUtf8("一般") : QStringLiteral("General")), "localized tab label");
    auto* live = dialog.findChild<QCheckBox*>("liveConversionCheckBox");
    Check(live && live->text() == (language == "ja" ? QString::fromUtf8("ライブ変換を有効にする") : QStringLiteral("Enable live conversion")), "localized AI setting");
    tabs->setCurrentIndex(0);
    auto* input = dialog.findChild<QComboBox*>("inputModeComboBox");
    auto* punctuation = dialog.findChild<QComboBox*>("punctuationsSettingComboBox");
    auto* symbols = dialog.findChild<QComboBox*>("symbolsSettingComboBox");
    auto* space = dialog.findChild<QComboBox*>("spaceCharacterFormComboBox");
    Check(input && punctuation && symbols && space, "general controls");
    input->setCurrentIndex(1);
    punctuation->setCurrentIndex(1);
    symbols->setCurrentIndex(1);
    space->setCurrentIndex(2);
    auto* box = dialog.findChild<QDialogButtonBox*>("configDialogButtonBox");
    Check(box && box->button(QDialogButtonBox::Apply)->isEnabled(), "Apply enabled");
    box->button(QDialogButtonBox::Apply)->click();
    mozc::config::Config saved;
    Check(client.GetConfig(&saved), "read applied settings");
    Check(saved.preedit_method() == mozc::config::Config::KANA, "kana input saved");
    Check(saved.punctuation_method() == mozc::config::Config::COMMA_PERIOD, "punctuation saved");
    Check(saved.custom_keymap_table().find("Ctrl j") != std::string::npos, "custom keymap preserved");
    Check(saved.custom_roman_table() == initial.custom_roman_table(), "roman table preserved");
    input->setCurrentIndex(0);
    for (const auto* name : {"editKeymapButton", "editRomanTableButton"}) {
      auto* button = dialog.findChild<QPushButton*>(name);
      Check(button && button->isEnabled(), "custom editor enabled");
      bool opened = false;
      QTimer::singleShot(0, [&] {
        auto* editor = qobject_cast<QDialog*>(QApplication::activeModalWidget());
        Check(editor && editor != &dialog, "custom editor opened");
        opened = true;
        editor->reject();
      });
      button->click();
      Check(opened, "custom editor modal returned");
    }
  }
  {
    mozc::gui::ConfigDialog reopened;
    Check(reopened.findChild<QComboBox*>("inputModeComboBox")->currentIndex() == 1, "dialog reopen preserved kana");
  }
  QDBusInterface controller("org.fcitx.Fcitx5", "/controller", "org.fcitx.Fcitx.Controller1", QDBusConnection::sessionBus());
  auto legacy = controller.call("SetConfig", "fcitx://config/addon/natsc",
      QVariant::fromValue(QDBusVariant(QVariantMap{{"LiveConversion", "False"}, {"AICorrection", "True"}})));
  Check(legacy.type() != QDBusMessage::ErrorMessage, "legacy Fcitx Apply handled");
  mozc::config::Config canonical;
  Check(client.GetConfig(&canonical) && canonical.use_live_conversion() && !canonical.use_zenz_live_correction(),
        "legacy Fcitx Apply did not overwrite full settings");
  // A failed atomic write must leave both the file and applied config unchanged.
  mozc::config::Config before;
  Check(client.GetConfig(&before), "before failed save");
  const auto pending = profile / "config1.db.tmp";
  fs::create_directory(pending);
  auto changed = before;
  changed.set_incognito_mode(!before.incognito_mode());
  Check(!client.SetConfig(changed), "save failure reported");
  mozc::config::Config after;
  Check(client.GetConfig(&after) && after.SerializeAsString() == before.SerializeAsString(), "failed save preserved all applied config");
  fs::remove(pending);
  Check(client.SetConfig(changed), "same request succeeds after storage recovers");
  for (const QVariantMap& malformed : {
      QVariantMap{{"Data", "not base64"}}, QVariantMap{{"Data", "AQ=="}},
      QVariantMap{{"Data", QString(4 * 1024 * 1024 + 1, QChar('A'))}},
      QVariantMap{{"Command", "Unknown"}}, QVariantMap{{"Data", "AQ=="}, {"Command", "ClearUserHistory"}}}) {
    const auto reply = controller.call("SetConfig", "fcitx://config/addon/natsc/Mozc", QVariant::fromValue(QDBusVariant(malformed)));
    Check(reply.type() != QDBusMessage::ErrorMessage, "malformed request handled");
    Check(client.GetConfig(&after) && after.incognito_mode() == changed.incognito_mode(), "invalid request did not replace config");
  }
  Check(client.SetConfig(mozc::config::Config{}), "default 0-byte config accepted");
  Check(client.GetConfig(&after), "default 0-byte config readable");
  Check(client.SetConfig(changed), "restore config after 0-byte test");
  Check(client.ClearUserHistory(), "clear conversion learning in isolated profile");
  Check(client.ClearUserPrediction(), "clear prediction learning in isolated profile");
  Check(client.ClearUnusedUserPrediction(), "clear unused prediction in isolated profile");
  {
    const auto directory = profile / "tool-stub";
    fs::create_directories(directory);
    const auto executable = directory / "gtk-launch";
    {
      std::ofstream file(executable);
      file << "#!/bin/sh\nprintf '%s' \"$1\" > \"${0%/*}/called\"\n";
    }
    fs::permissions(executable, fs::perms::owner_all);
    const char* old_path = std::getenv("PATH");
    const auto previous = old_path ? std::optional<std::string>(old_path) : std::nullopt;
    struct PathGuard {
      std::optional<std::string> previous;
      ~PathGuard() {
        if (previous) ::setenv("PATH", previous->c_str(), 1);
        else ::unsetenv("PATH");
      }
    } guard{previous};
    const auto search = directory.string() + ":" + previous.value_or("");
    ::setenv("PATH", search.c_str(), 1);
    const auto marker = directory / "called";
    fs::remove(marker);
    Check(client.LaunchTool("dictionary_tool", ""), "launch dictionary tool");
    const auto deadline = std::chrono::steady_clock::now() + std::chrono::seconds(3);
    std::string launched;
    while (std::chrono::steady_clock::now() < deadline) {
      std::ifstream file(marker);
      std::getline(file, launched);
      if (!launched.empty()) break;
      std::this_thread::sleep_for(std::chrono::milliseconds(10));
    }
    Check(launched == "natsc-dictionary", "dictionary_tool launches natsc-dictionary");
    fs::remove(marker);
    Check(!client.LaunchTool("unknown_tool", ""), "unknown tool rejected");
    Check(!fs::exists(marker), "unknown tool did not invoke gtk-launch");
    fs::remove_all(directory);
  }
  mozc::client::ClientFactory::SetClientFactory(nullptr);
  std::cout << "PASS: full settings GUI, editors, bridge, save failure and isolated history controls\n";
}
