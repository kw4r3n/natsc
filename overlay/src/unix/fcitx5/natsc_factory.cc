#include <fcitx/addonfactory.h>
#include <fcitx/addonmanager.h>

#include "natsc_profile/profile.h"
#include "unix/fcitx5/mozc_engine.h"
#include "unix/fcitx5/natsc_ui_language.h"

namespace fcitx::natsc {

class NatscFactory final : public AddonFactory {
 public:
  AddonInstance* create(AddonManager* manager) override {
    if (!::natsc::EnsureUserProfileDirectory()) {
      return nullptr;
    }
    ReloadNatscUiLanguage();
    return new MozcEngine(manager->instance());
  }
};

}  // namespace fcitx::natsc

#ifdef FCITX_ADDON_FACTORY_V2
FCITX_ADDON_FACTORY_V2(natsc, fcitx::natsc::NatscFactory)
#else
FCITX_ADDON_FACTORY(fcitx::natsc::NatscFactory)
#endif
