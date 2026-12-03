#ifndef NATSC_SETTINGS_UI_LANGUAGE_H_
#define NATSC_SETTINGS_UI_LANGUAGE_H_

class QDialog;
namespace natsc {
inline constexpr int kRestartForUiLanguage = 100;
void InitializeUiLanguage();
void AddUiLanguageSelector(QDialog& dialog);
}
#endif
