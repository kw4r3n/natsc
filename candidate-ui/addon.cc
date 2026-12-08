// SPDX-License-Identifier: MIT
#include <fcitx-module/dbus/dbus_public.h>
#include <fcitx-module/wayland/wayland_public.h>
#include <fcitx-config/iniparser.h>
#include <fcitx-config/rawconfig.h>
#include "wayland_surface.h"
#include <fcitx-module/notificationitem/notificationitem_public.h>
#include <fcitx-utils/capabilityflags.h>
#include <fcitx-utils/dbus/matchrule.h>
#include <fcitx-utils/dbus/servicewatcher.h>
#include <fcitx/addonfactory.h>
#include <fcitx/addonmanager.h>
#include <fcitx/candidatelist.h>
#include <fcitx/inputcontext.h>
#include <fcitx/inputpanel.h>
#include <fcitx/instance.h>
#include <fcitx/userinterface.h>
#include <fcitx/userinterfacemanager.h>
#include <cerrno>
#include <cstdint>
#include <cstdlib>
#include <filesystem>
#include <memory>
#include <map>
#include <optional>
#include <string>
#include <stdexcept>
#include <sys/stat.h>
#include <unistd.h>
#include <vector>
#include <fcitx-utils/unixfd.h>

namespace {
constexpr auto service = "org.natsc.CandidatePanel";
constexpr auto path = "/org/natsc/CandidatePanel";
constexpr auto interface = "org.natsc.CandidatePanel";

bool usesQuickPanel(const std::string &name) {
    return name == "natsc" || name.starts_with("natsc-latin-");
}

bool suppressed(const fcitx::InputContext *ic) {
    return ic->capabilityFlags().testAny(fcitx::CapabilityFlags{
        fcitx::CapabilityFlag::ClientSideInputPanel,
        fcitx::CapabilityFlag::PasswordOrSensitive});
}

template <typename Word>
std::string candidateComment(fcitx::Instance *instance, fcitx::InputContext *ic, const Word &word) {
    if constexpr (requires(const Word &w) { w.comment(); }) {
        return instance->outputFilter(ic, word.comment()).toString();
    } else {
        (void)instance;
        (void)ic;
        (void)word;
        return {};
    }
}

struct Snapshot {
    std::vector<std::string> words, labels, comments;
    int32_t cursor;
    bool previous, next;
    std::string header, footer, page;
    bool operator==(const Snapshot &) const = default;
};

class QuickUI final : public fcitx::UserInterface {
    FCITX_ADDON_DEPENDENCY_LOADER(dbus, instance_->addonManager());
    FCITX_ADDON_DEPENDENCY_LOADER(classicui, instance_->addonManager());
    FCITX_ADDON_DEPENDENCY_LOADER(notificationitem, instance_->addonManager());
    FCITX_ADDON_DEPENDENCY_LOADER(wayland, instance_->addonManager());
public:
    explicit QuickUI(fcitx::Instance *instance)
        : instance_(instance), bus_(dbus()->call<fcitx::IDBusModule::bus>()), watcher_(*bus_) {
        readConfig();
        if (auto *module = wayland()) {
            connectionCreated_ = module->call<fcitx::IWaylandModule::addConnectionCreatedCallback>(
                [this](const std::string &name, wl_display *display, fcitx::FocusGroup *) {
                    native_["wayland:" + name] = std::make_unique<WaylandSurface>(display,
                        [this](int kind, double x, double y, uint32_t revision) {
                            if (revision != revision_) return;
                            auto msg = bus_->createMethodCall(service, path, interface, "Pointer");
                            msg << int32_t(kind) << x << y << revision;
                            msg.send();
                        }, mouseEnabled_);
                });
            connectionClosed_ = module->call<fcitx::IWaylandModule::addConnectionClosedCallback>(
                [this](const std::string &name, wl_display *) { native_.erase("wayland:" + name); });
        }
        ownerWatch_ = watcher_.watchService(service, [this](const auto &, const auto &, const auto &owner) {
            available_ = !owner.empty();
            descriptionScrollable_ = false;
            instance_->userInterfaceManager().updateAvailability();
        });
    }
    bool mouseEnabled_ = false;
    bool anchorReleased_ = false;
    bool available() override { return enabled_ && available_; }
    void reloadConfig() override {
        readConfig();
        instance_->userInterfaceManager().updateAvailability();
    }
    void resume() override {
        mouseEnabled_ = false;
        if (auto *fallback = classicui()) {
            static_cast<fcitx::UserInterface *>(fallback)->suspend();
            fallbackUsed_ = false;
            fallbackContext_ = {};
            try {
                mouseEnabled_ = fallback->callWithSignature<bool()>("ClassicUI::natscForeignSurfaceSafe");
            } catch (const std::runtime_error &) {
                // Missing capability keeps unpatched ClassicUI keyboard-only.
            }
        }
        for (auto &[name, surface] : native_) surface->setMouseEnabled(mouseEnabled_);
        if (auto *tray = notificationitem()) tray->call<fcitx::INotificationItem::enable>();
        action_ = bus_->addMatch(fcitx::dbus::MatchRule(service, path, interface), [this](auto &msg) {
            auto *ic = context_.get();
            if (msg.member() == "Frame" && msg.signature() == "iiiuh") {
                int32_t width = 0, height = 0, stride = 0;
                uint32_t revision = 0;
                msg >> width >> height >> stride >> revision;
                std::string status;
                if (!msg) {
                    status = "invalid-frame-header";
                } else if (!ic || !ic->hasFocus() || suppressed(ic) || !usesQuickPanel(instance_->inputMethod(ic))) {
                    status = "no-focused-context";
                } else if (revision != revision_) {
                    status = "stale-frame:" + std::to_string(revision) + "/" + std::to_string(revision_);
                } else if (ic->frontendName() != "wayland") {
                    status = "non-wayland-frontend";
                } else if (width < 1 || height < 1 || width > 2048 || height > 2048 || stride != width * 4) {
                    status = "invalid-frame-geometry";
                } else if (auto found = native_.find(ic->display()); found == native_.end()) {
                    status = "unknown-wayland-display";
                } else {
                    fcitx::UnixFD fd;
                    msg >> fd;
                    struct stat st{};
                    const off_t expectedSize = static_cast<off_t>(stride) * height;
                    if (!msg || fd.fd() < 0 || fstat(fd.fd(), &st) != 0 || !S_ISREG(st.st_mode) || st.st_size != expectedSize) {
                        status = "invalid-frame-fd";
                    } else {
                        std::vector<uint8_t> pixels(static_cast<size_t>(expectedSize));
                        size_t offset = 0;
                        bool ok = true;
                        while (offset < pixels.size()) {
                            const ssize_t n = pread(fd.fd(), pixels.data() + offset, pixels.size() - offset, static_cast<off_t>(offset));
                            if (n > 0) {
                                offset += static_cast<size_t>(n);
                            } else if (n < 0 && errno == EINTR) {
                                continue;
                            } else {
                                ok = false;
                                break;
                            }
                        }
                        if (!ok) {
                            status = "invalid-frame-read";
                        } else {
                            found->second->present(width, height, stride, revision, std::move(pixels));
                            status = found->second->visible() ? "surface-committed" : "surface-not-mapped";
                        }
                    }
                }
                auto reply = bus_->createMethodCall(service, path, interface, "NativeStatus");
                reply << status;
                reply.send();
                return true;
            }
            if (!ic || !ic->hasFocus() || suppressed(ic) || !usesQuickPanel(instance_->inputMethod(ic))) return true;
            if (msg.member() == "DescriptionState" && msg.signature() == "bu") {
                bool scrollable = false;
                uint32_t revision = 0;
                msg >> scrollable >> revision;
                if (revision == revision_) descriptionScrollable_ = scrollable;
                return true;
            }
            auto list = ic->inputPanel().candidateList();
            if (!list) return true;
            int32_t value = 0;
            uint32_t revision = 0;
            if (msg.signature() != "iu") return true;
            msg >> value >> revision;
            if (revision != revision_) return true;
            if (msg.member() == "Choose" && value >= 0 && static_cast<size_t>(value) < indices_.size()) {
                const int index = indices_[value];
                if (index < list->size()) list->candidate(index).select(ic);
            } else if (msg.member() == "Page") {
                if (auto *page = list->toPageable()) {
                    if (value == -1 && page->hasPrev()) page->prev();
                    else if (value == 1 && page->hasNext()) page->next();
                    else return true;
                    ic->updateUserInterface(fcitx::UserInterfaceComponent::InputPanel);
                }
            }
            return true;
        });
        auto resetAnchor = [this](fcitx::Event &event) {
            if (static_cast<fcitx::InputContextEvent &>(event).inputContext() != context_.get()) return;
            anchorReleased_ = false;
            auto msg = bus_->createMethodCall(service, path, interface, "ResetAnchor");
            msg.send();
            bus_->flush();
        };
        handlers_.emplace_back(instance_->watchEvent(fcitx::EventType::InputContextCommitString,
            fcitx::EventWatcherPhase::Default, resetAnchor));
        handlers_.emplace_back(instance_->watchEvent(fcitx::EventType::InputContextCommitStringWithCursor,
            fcitx::EventWatcherPhase::Default, resetAnchor));
        handlers_.emplace_back(instance_->watchEvent(fcitx::EventType::InputContextKeyEvent,
            fcitx::EventWatcherPhase::PreInputMethod, [this, resetAnchor](fcitx::Event &event) {
                auto &key = static_cast<fcitx::KeyEvent &>(event);
                if (key.inputContext() != context_.get()) return;
                const auto sym = key.key().sym();
                if (key.isRelease()) {
                    const auto held = descriptionKeys_.find(sym);
                    if (held != descriptionKeys_.end()) {
                        if (held->second) key.filterAndAccept();
                        descriptionKeys_.erase(held);
                    }
                    return;
                }
                const auto modifiers = fcitx::KeyStates(fcitx::KeyState::Ctrl) | fcitx::KeyState::Alt;
                const int direction = key.key().check(FcitxKey_Page_Up, modifiers) ? -1
                                    : key.key().check(FcitxKey_Page_Down, modifiers) ? 1 : 0;
                const bool canScroll = direction && available_ && descriptionScrollable_ && key.inputContext()->hasFocus()
                    && !suppressed(key.inputContext()) && usesQuickPanel(instance_->inputMethod(key.inputContext()));
                if (sym == FcitxKey_Page_Up || sym == FcitxKey_Page_Down) {
                    // Keep the first press's owner until release, even when capability changes.
                    const auto held = descriptionKeys_.try_emplace(sym,
                        canScroll && !key.rawKey().states().test(fcitx::KeyState::Repeat)).first;
                    if (!held->second) return;
                    key.filterAndAccept();
                    if (!canScroll) return;
                    auto msg = bus_->createMethodCall(service, path, interface, "ScrollDescription");
                    msg << int32_t(direction) << revision_;
                    msg.send();
                    bus_->flush();
                    return;
                }
                switch (key.key().sym()) {
                case FcitxKey_Left: case FcitxKey_Right: case FcitxKey_Home: case FcitxKey_End:
                case FcitxKey_KP_Left: case FcitxKey_KP_Right: case FcitxKey_KP_Home: case FcitxKey_KP_End:
                    resetAnchor(event);
                    anchorReleased_ = !key.inputContext()->inputPanel().clientPreedit().empty()
                                   || !key.inputContext()->inputPanel().preedit().empty();
                    break;
                default: break;
                }
            }));
        auto refresh = [](fcitx::Event &event) {
            auto *ic = static_cast<fcitx::InputContextEvent &>(event).inputContext();
            if (ic->hasFocus()) ic->updateUserInterface(fcitx::UserInterfaceComponent::InputPanel);
        };
        handlers_.emplace_back(instance_->watchEvent(fcitx::EventType::InputContextCursorRectChanged,
            fcitx::EventWatcherPhase::Default, refresh));
        handlers_.emplace_back(instance_->watchEvent(fcitx::EventType::InputContextCapabilityChanged,
            fcitx::EventWatcherPhase::Default, [this](fcitx::Event &event) {
                auto *ic = static_cast<fcitx::InputContextEvent &>(event).inputContext();
                if ((ic == context_.get() || ic == fallbackContext_.get()) && suppressed(ic)) {
                    hideFallback(); hide(); context_ = {}; descriptionKeys_.clear();
                }
            }));
        handlers_.emplace_back(instance_->watchEvent(fcitx::EventType::InputContextFocusOut,
            fcitx::EventWatcherPhase::Default, [this](fcitx::Event &event) {
                auto *ic = static_cast<fcitx::InputContextEvent &>(event).inputContext();
                if (ic == fallbackContext_.get()) hideFallback();
                if (ic == context_.get()) { hide(); context_ = {}; descriptionKeys_.clear(); }
            }));
    }
    void suspend() override {
        hideFallback();
        if (auto *tray = notificationitem()) tray->call<fcitx::INotificationItem::disable>();
        hide();
        action_.reset();
        handlers_.clear();
        context_ = {};
        descriptionKeys_.clear();
    }
    void update(fcitx::UserInterfaceComponent component, fcitx::InputContext *ic) override {
        if (!ic) return;
        if (!ic->hasFocus()) {
            if (ic == fallbackContext_.get()) hideFallback();
            if (ic == context_.get()) { hide(); context_ = {}; descriptionKeys_.clear(); }
            return;
        }
        if (component == fcitx::UserInterfaceComponent::InputPanel && suppressed(ic)) {
            hideFallback(); hide(); context_ = {}; descriptionKeys_.clear();
            return;
        }
        if (component != fcitx::UserInterfaceComponent::InputPanel || !usesQuickPanel(instance_->inputMethod(ic))) {
            if (component == fcitx::UserInterfaceComponent::InputPanel) {
                hide();
                context_ = {};
                descriptionKeys_.clear();
            }
            updateFallback(component, ic);
            return;
        }
        // Native text-input clients do not expose a global cursor rect in the
        // InputContext. Their popup must use the compositor's input-panel role.
        const bool nativePopup = ic->frontendName() == "wayland";
        auto host = native_.find(ic->display());
        if (ic->frontendName().starts_with("wayland") &&
            (!nativePopup || host == native_.end() || !host->second->ready())) {
            hide();
            context_ = {};
            descriptionKeys_.clear();
            updateFallback(component, ic);
            return;
        }
        hideFallback();
        if (!nativePopup) for (auto &[name, surface] : native_) surface->hide();
        if (context_.get() != ic) { snapshot_.reset(); anchorReleased_ = false; descriptionKeys_.clear(); }
        context_ = ic->watch();
        auto &panel = ic->inputPanel();
        auto composition = bus_->createMethodCall(service, path, interface, "Composition");
        const bool hasPreedit = !panel.clientPreedit().empty() || !panel.preedit().empty();
        if (!hasPreedit) anchorReleased_ = false;
        composition << (instance_->inputMethod(ic) == "natsc" && hasPreedit && !anchorReleased_);
        composition.send();
        auto mode = bus_->createMethodCall(service, path, interface, "Native");
        mode << nativePopup;
        mode.send();
        if (!nativePopup) {
            const auto rect = ic->cursorRect();
            auto spot = bus_->createMethodCall(service, path, interface, "Spot");
            spot << int32_t(rect.left()) << int32_t(rect.top()) << int32_t(rect.width()) << int32_t(rect.height())
                 << ic->capabilityFlags().test(fcitx::CapabilityFlag::RelativeRect) << ic->scaleFactor();
            spot.send();
        }
        const auto list = panel.candidateList();
        std::vector<std::string> words, labels, comments;
        indices_.clear();
        int32_t cursor = -1;
        bool previous = false, next = false;
        std::string pageText;
        if (list) {
            for (int i = 0; i < list->size(); ++i) {
                const auto &candidate = list->candidate(i);
                if (candidate.isPlaceHolder()) continue;
                if (i == list->cursorIndex()) cursor = static_cast<int32_t>(words.size());
                indices_.push_back(i);
                words.push_back(instance_->outputFilter(ic, candidate.text()).toString());
                labels.push_back((candidate.hasCustomLabel() ? candidate.customLabel() : list->label(i)).toString());
                comments.push_back(candidateComment(instance_, ic, candidate));
            }
            if (const auto *page = list->toPageable()) {
                previous = page->hasPrev(); next = page->hasNext();
                if (page->currentPage() >= 0) {
                    pageText = std::to_string(page->currentPage() + 1);
                    if (page->totalPages() > 0) pageText += " / " + std::to_string(page->totalPages());
                }
            }
        }
        auto header = instance_->outputFilter(ic, panel.auxUp()).toString()
                    + instance_->outputFilter(ic, panel.preedit()).toString();
        auto footer = instance_->outputFilter(ic, panel.auxDown()).toString();
        if (nativePopup && words.empty() && header.empty() && footer.empty()) host->second->hide();
        Snapshot snapshot{words, labels, comments, cursor, previous, next, header, footer, pageText};
        // Cursor and background refreshes must not invalidate an unchanged frame.
        if (snapshot_ && *snapshot_ == snapshot) { bus_->flush(); return; }
        snapshot_ = std::move(snapshot);
        descriptionScrollable_ = false;
        auto msg = bus_->createMethodCall(service, path, interface, "Update");
        msg << words << labels << comments << cursor << previous << next << header << footer << pageText << ++revision_;
        msg.send();
        bus_->flush();
    }
private:
    void hideFallback() {
        if (!fallbackUsed_) return;
        // A directly updated fallback remains visible until explicitly suspended.
        if (auto *fallback = classicui()) static_cast<fcitx::UserInterface *>(fallback)->suspend();
        fallbackUsed_ = false;
        fallbackContext_ = {};
        if (auto *tray = notificationitem()) tray->call<fcitx::INotificationItem::enable>();
    }
    static bool hasVisiblePanel(const fcitx::InputPanel &panel) {
        const auto list = panel.candidateList();
        return (list && !list->empty()) || !panel.preedit().empty() || !panel.auxUp().empty() || !panel.auxDown().empty();
    }
    void updateFallback(fcitx::UserInterfaceComponent component, fcitx::InputContext *ic) {
        if (auto *fallback = classicui()) {
            auto *ui = static_cast<fcitx::UserInterface *>(fallback);
            if (component == fcitx::UserInterfaceComponent::InputPanel) {
                if (!fallbackUsed_) {
                    if (!hasVisiblePanel(ic->inputPanel())) return;
                    ui->resume();
                    fallbackUsed_ = true;
                }
                fallbackContext_ = ic->watch();
            }
            ui->update(component, ic);
        }
    }
    void readConfig() {
        const char *xdg = std::getenv("XDG_CONFIG_HOME"), *home = std::getenv("HOME");
        std::filesystem::path root;
        if (xdg && std::filesystem::path(xdg).is_absolute()) root = xdg;
        else if (home && std::filesystem::path(home).is_absolute()) root = std::filesystem::path(home) / ".config";
        fcitx::RawConfig config;
        if (!root.empty()) fcitx::readAsIni(config, (root / "natsc/ui.ini").string());
        const auto quick = config.get("Candidate/QtQuick");
        enabled_ = !quick || quick->value() == "true";
    }
    void hide() {
        descriptionScrollable_ = false;
        descriptionKeys_.clear();
        for (auto &[name, surface] : native_) surface->hide();
        indices_.clear();
        snapshot_.reset();
        ++revision_;
        auto msg = bus_->createMethodCall(service, path, interface, "Hide");
        msg.send();
        bus_->flush();
    }
    fcitx::Instance *instance_;
    fcitx::dbus::Bus *bus_;
    fcitx::dbus::ServiceWatcher watcher_;
    std::map<std::string, std::unique_ptr<WaylandSurface>> native_;
    std::unique_ptr<fcitx::HandlerTableEntry<fcitx::WaylandConnectionCreated>> connectionCreated_;
    std::unique_ptr<fcitx::HandlerTableEntry<fcitx::WaylandConnectionClosed>> connectionClosed_;
    std::unique_ptr<fcitx::dbus::ServiceWatcherEntry> ownerWatch_;
    std::unique_ptr<fcitx::dbus::Slot> action_;
    std::vector<std::unique_ptr<fcitx::HandlerTableEntry<fcitx::EventHandler>>> handlers_;
    fcitx::TrackableObjectReference<fcitx::InputContext> context_;
    fcitx::TrackableObjectReference<fcitx::InputContext> fallbackContext_;
    std::vector<int> indices_;
    std::optional<Snapshot> snapshot_;
    uint32_t revision_ = 0;
    std::map<fcitx::KeySym, bool> descriptionKeys_;
    bool descriptionScrollable_ = false;
    bool available_ = false;
    bool enabled_ = true;
    bool fallbackUsed_ = false;
};

class Factory final : public fcitx::AddonFactory {
public:
    fcitx::AddonInstance *create(fcitx::AddonManager *manager) override { return new QuickUI(manager->instance()); }
};
}
#ifdef FCITX_ADDON_FACTORY_V2
FCITX_ADDON_FACTORY_V2(natscquick, Factory);
#else
FCITX_ADDON_FACTORY(Factory);
#endif
