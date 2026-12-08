#include "natsc_settings/ui_language.h"

#include <algorithm>
#include <cmath>
#include <QApplication>
#include <QColor>
#include <QComboBox>
#include <QCheckBox>
#include <QDBusConnection>
#include <QDBusInterface>
#include <QDialog>
#include <QDialogButtonBox>
#include <QFile>
#include <QFrame>
#include <QGridLayout>
#include <QHBoxLayout>
#include <QLabel>
#include <QLocale>
#include <QMessageBox>
#include <QPalette>
#include <QPushButton>
#include <QSettings>
#include <QSignalBlocker>
#include <QScrollArea>
#include <QTabWidget>
#include <QVBoxLayout>

#include "base/system_util.h"

static void InitializeAppearanceResources() {
  Q_INIT_RESOURCE(natsc_appearance);
}

namespace natsc {
namespace {
QString SettingsPath() {
  return QString::fromStdString(mozc::SystemUtil::GetUserProfileDirectory()) + "/ui.ini";
}
QString Choice() {
  QSettings settings(SettingsPath(), QSettings::IniFormat);
  const auto choice = settings.value("UI/Language", "system").toString();
  return choice == "ja" || choice == "en" ? choice : "system";
}
QString Text(const char* japanese, const char* english) {
  return QString::fromUtf8(QLocale().language() == QLocale::Japanese ? japanese : english);
}
bool SaveAddonChoice(QDialog& dialog, const QString& key, bool enabled, const QString& addon) {
  QSettings settings(SettingsPath(), QSettings::IniFormat);
  settings.setValue(key, enabled);
  settings.sync();
  if (settings.status() != QSettings::NoError) {
    QMessageBox::warning(&dialog, Text("Natsc 設定", "Natsc Settings"),
                        Text("設定を保存できませんでした。", "Could not save the setting."));
    return false;
  }
  QDBusInterface controller("org.fcitx.Fcitx5", "/controller", "org.fcitx.Fcitx.Controller1", QDBusConnection::sessionBus());
  controller.setTimeout(1000);
  controller.call("ReloadAddonConfig", addon);
  return true;
}
double Contrast(QColor foreground, const QColor& background) {
  const auto alpha = foreground.alphaF();
  foreground.setRgbF(foreground.redF() * alpha + background.redF() * (1 - alpha),
                     foreground.greenF() * alpha + background.greenF() * (1 - alpha),
                     foreground.blueF() * alpha + background.blueF() * (1 - alpha));
  auto luminance = [](const QColor& color) {
    auto linear = [](double value) { return value <= .04045 ? value / 12.92 : std::pow((value + .055) / 1.055, 2.4); };
    return .2126 * linear(color.redF()) + .7152 * linear(color.greenF()) + .0722 * linear(color.blueF());
  };
  const auto first = luminance(foreground), second = luminance(background);
  return (std::max(first, second) + .05) / (std::min(first, second) + .05);
}
QPalette ReadablePalette(QPalette palette) {
  for (auto group : {QPalette::Active, QPalette::Inactive}) {
    const auto highlight = palette.color(group, QPalette::Highlight);
    if (Contrast(palette.color(group, QPalette::HighlightedText), highlight) < 4.5) {
      palette.setColor(group, QPalette::HighlightedText,
                       Contrast(QColor(Qt::black), highlight) >= 4.5 ? QColor(Qt::black) : QColor(Qt::white));
    }
    const auto base = palette.color(group, QPalette::Base);
    const auto text = palette.color(group, QPalette::Text);
    if (Contrast(palette.color(group, QPalette::PlaceholderText), base) < 4.5) {
      const auto muted = QColor::fromRgbF(.6 * text.redF() + .4 * base.redF(),
          .6 * text.greenF() + .4 * base.greenF(), .6 * text.blueF() + .4 * base.blueF());
      palette.setColor(group, QPalette::PlaceholderText, Contrast(muted, base) >= 4.5 ? muted : text);
    }
  }
  return palette;
}
QFont AdjustFontSize(QFont font, double delta) {
  if (font.pointSizeF() > 0) {
    font.setPointSizeF(font.pointSizeF() + delta);
  } else if (font.pixelSize() > 0) {
    font.setPixelSize(std::max(1, font.pixelSize() + static_cast<int>(std::lround(delta))));
  }
  return font;
}
}

void InitializeUiLanguage() {
  const auto choice = Choice();
  const auto locale = choice == "system" ? QLocale::system() : QLocale(choice);
  QLocale::setDefault(locale.language() == QLocale::Japanese ? QLocale("ja_JP") : QLocale("en_US"));
}

void AddUiLanguageSelector(QDialog& dialog) {
  InitializeAppearanceResources();
  // QSS resolves palette() against the application palette for child widgets.
  QApplication::setPalette(ReadablePalette(QApplication::palette()));
  dialog.setFont(AdjustFontSize(dialog.font(), 1));
  QFile appearance(":/natsc/appearance.qss");
  if (appearance.open(QIODevice::ReadOnly)) {
    dialog.setStyleSheet(QString::fromUtf8(appearance.readAll()));
  }
  auto* layout = qobject_cast<QVBoxLayout*>(dialog.layout());
  if (layout) {
    layout->setContentsMargins(24, 20, 24, 20);
    layout->setSpacing(16);
    auto* title = new QLabel(Text("Natsc 設定", "Natsc Settings"), &dialog);
    title->setObjectName("natscTitle");
    auto title_font = AdjustFontSize(title->font(), 6);
    title_font.setBold(true);
    title->setFont(title_font);
    layout->insertWidget(0, title);
  }
  if (auto* tabs = dialog.findChild<QTabWidget*>("configDialogTabWidget")) {
    auto* foreign = new QWidget;
    foreign->setObjectName("natscForeignTab");
    auto* foreign_layout = new QVBoxLayout(foreign);
    auto* explanation = new QLabel(Text(
        "言語ごとに有効・無効と使用する機能を選べます。各言語は既定で無効です。変更は即時保存され、キャンセルでは戻りません。Natsc Latin の導入が必要です。",
        "Choose each language and its features. Languages are off by default. Changes are saved immediately; Cancel does not undo them. Requires Natsc Latin."));
    explanation->setWordWrap(true);
    foreign_layout->addWidget(explanation);
    auto* features = new QGridLayout;
    const QStringList keys{"Enabled", "Completion", "Spelling", "Prediction", "Learning"};
    const QStringList labels{Text("有効", "Enabled"), Text("単語補完", "Completion"), Text("スペル修正", "Spelling"),
                             Text("次単語予測", "Prediction"), Text("学習", "Learning")};
    for (int column = 0; column < labels.size(); ++column) features->addWidget(new QLabel(labels[column]), 0, column + 1, Qt::AlignCenter);
    const QStringList codes{"en", "fr", "de", "hu"};
    const QStringList names{Text("英語", "English"), Text("フランス語", "French"), Text("ドイツ語", "German"), Text("ハンガリー語", "Hungarian")};
    QSettings settings(SettingsPath(), QSettings::IniFormat);
    for (int row = 0; row < codes.size(); ++row) {
      features->addWidget(new QLabel(names[row]), row + 1, 0);
      for (int column = 0; column < keys.size(); ++column) {
        const auto key = "Latin_" + codes[row] + "/" + keys[column];
        auto* control = new QCheckBox;
        control->setObjectName("natscLatin_" + codes[row] + "_" + keys[column]);
        control->setAccessibleName(names[row] + " " + labels[column]);
        control->setToolTip(names[row] + " · " + labels[column]);
        control->setChecked(settings.value(key, column == 0 ? "false" : "true").toString() == "true");
        features->addWidget(control, row + 1, column + 1, Qt::AlignCenter);
        QObject::connect(control, &QCheckBox::toggled, &dialog, [&, control, key](bool enabled) {
          if (!SaveAddonChoice(dialog, key, enabled, "natsclatin")) {
            const QSignalBlocker blocker(control);
            control->setChecked(!enabled);
          }
        });
      }
    }
    foreign_layout->addLayout(features);
    auto* learning_help = new QLabel(Text("学習を無効にすると履歴の利用・記録を止めます。既存データは削除しません。",
                                         "Turning learning off stops using and recording history. Existing data is kept."));
    learning_help->setWordWrap(true);
    foreign_layout->addWidget(learning_help);
    foreign_layout->addStretch();
    tabs->addTab(foreign, Text("外国語", "Languages"));
    for (int index = 0; index < tabs->count(); ++index) {
      auto* page = tabs->widget(index);
      if (!page || !page->layout()) continue;
      page->layout()->setContentsMargins(16, 12, 16, 12);
      if (!page->findChild<QScrollArea*>()) {
        auto* content = new QWidget;
        content->setLayout(page->layout());
        content->setAutoFillBackground(true);
        content->setBackgroundRole(QPalette::Base);
        auto* scroll = new QScrollArea(page);
        scroll->setWidgetResizable(true);
        scroll->setFrameShape(QFrame::NoFrame);
        scroll->setWidget(content);
        auto* page_layout = new QVBoxLayout(page);
        page_layout->setContentsMargins(0, 0, 0, 0);
        page_layout->addWidget(scroll);
      }
    }
  }
  for (auto* grid : dialog.findChildren<QGridLayout*>()) {
    grid->setHorizontalSpacing(16);
    grid->setVerticalSpacing(8);
  }
  if (auto* grid = dialog.findChild<QGridLayout*>("gridLayout_9")) {
    auto* punctuation = new QVBoxLayout;
    for (const auto& names : {
        QStringList{"useAutoConversion", "kutenCheckBox", "toutenCheckBox", "questionMarkCheckBox", "exclamationMarkCheckBox"},
        QStringList{"useDirectCommit", "directCommitKutenCheckBox", "directCommitToutenCheckBox", "directCommitQuestionMarkCheckBox", "directCommitExclamationMarkCheckBox", "directCommitOpenParenthesisCheckBox", "directCommitCloseParenthesisCheckBox", "directCommitOpenBracketCheckBox", "directCommitCloseBracketCheckBox", "directCommitMiddleDotCheckBox"}}) {
      auto* choices = new QHBoxLayout;
      choices->setContentsMargins(24, 0, 0, 0);
      for (int index = 0; index < names.size(); ++index) {
        auto* control = dialog.findChild<QCheckBox*>(names[index]);
        if (!control) continue;
        grid->removeWidget(control);
        if (index == 0) punctuation->addWidget(control);
        else choices->addWidget(control);
      }
      choices->addStretch();
      punctuation->addLayout(choices);
    }
    if (auto* spacer = grid->itemAtPosition(2, 0); spacer && spacer->spacerItem()) {
      grid->removeItem(spacer);
      delete spacer;
    }
    grid->addLayout(punctuation, 0, 0, 3, 8);
    if (auto* parent = grid->parentWidget()) {
      for (auto* label : parent->findChildren<QLabel*>()) {
        label->setWordWrap(true);
      }
    }
  }
  for (auto* frame : dialog.findChildren<QFrame*>()) {
    if (frame->objectName().endsWith("Header")) {
      for (auto* label : frame->findChildren<QLabel*>()) {
        auto font = label->font();
        font.setBold(true);
        label->setFont(font);
      }
    }
  }
  if (!layout) return;
  auto* design_row = new QHBoxLayout;
  design_row->addWidget(new QLabel(Text("候補ウィンドウ（即時保存）", "Candidate window (saved immediately)")));
  auto* design = new QComboBox(&dialog);
  design->setObjectName("natscCandidateDesign");
  design->setAccessibleName(Text("候補ウィンドウ", "Candidate window"));
  design->addItem("Qt Quick", true);
  design->addItem(Text("Fcitx 標準（Classic UI）", "Fcitx standard (Classic UI)"), false);
  QSettings design_settings(SettingsPath(), QSettings::IniFormat);
  design->setCurrentIndex(design_settings.value("Candidate/QtQuick", "true").toString() == "true" ? 0 : 1);
  design_row->addWidget(design);
  design_row->addStretch();
  layout->insertLayout(std::max(0, layout->count() - 1), design_row);
  QObject::connect(design, &QComboBox::currentIndexChanged, &dialog, [&, design](int index) {
    if (!SaveAddonChoice(dialog, "Candidate/QtQuick", index == 0, "natscquick")) {
      const QSignalBlocker blocker(design);
      design->setCurrentIndex(1 - index);
    }
  });
  auto* row = new QHBoxLayout;
  auto* language = new QComboBox(&dialog);
  language->setObjectName("natscUiLanguage");
  language->setAccessibleName(QString::fromUtf8("表示言語 / Language"));
  row->addWidget(new QLabel(QString::fromUtf8("表示言語 / Language"), &dialog));
  language->addItem(QString::fromUtf8("システムに従う / System default"), "system");
  language->addItem(QString::fromUtf8("日本語"), "ja");
  language->addItem("English", "en");
  const auto previous = Choice();
  language->setCurrentIndex(language->findData(previous));
  row->addWidget(language);
  row->addStretch();
  layout->insertLayout(std::max(0, layout->count() - 1), row);
  QObject::connect(language, &QComboBox::currentIndexChanged, &dialog, [&, language, previous] {
    const QSignalBlocker blocker(language);
    const auto choice = language->currentData().toString();
    auto* buttons = dialog.findChild<QDialogButtonBox*>("configDialogButtonBox");
    auto* apply_button = buttons ? buttons->button(QDialogButtonBox::Apply) : nullptr;
    if (apply_button && apply_button->isEnabled() &&
        QMessageBox::question(&dialog, Text("表示言語", "Display language"),
          Text("表示言語を変更すると画面が開き直されます。未保存の変更を破棄しますか？", "Changing the language reopens this window. Discard unsaved changes?"),
          QMessageBox::Yes | QMessageBox::No, QMessageBox::No) != QMessageBox::Yes) {
      language->setCurrentIndex(language->findData(previous));
      return;
    }
    QSettings settings(SettingsPath(), QSettings::IniFormat);
    settings.setValue("UI/Language", choice);
    settings.sync();
    if (settings.status() != QSettings::NoError) {
      language->setCurrentIndex(language->findData(previous));
      QMessageBox::warning(&dialog, Text("表示言語", "Display language"),
                          Text("表示言語を保存できませんでした。", "Could not save the display language."));
      return;
    }
    QDBusInterface controller("org.fcitx.Fcitx5", "/controller", "org.fcitx.Fcitx.Controller1", QDBusConnection::sessionBus());
    controller.setTimeout(1000);
    controller.call("ReloadAddonConfig", "natsc");
    QApplication::exit(kRestartForUiLanguage);
  });
}
}
