// SPDX-License-Identifier: MIT
#include <fcitx/instance.h>
#include <fcitx/addonfactory.h>
#include <dlfcn.h>
#include <cstring>
#include <filesystem>

#ifndef NATSC_SYSTEM_CLASSICUI
#error NATSC_SYSTEM_CLASSICUI must name the original system ClassicUI library
#endif

namespace {
void anchor() {}
fcitx::AddonFactory *factory() {
    std::filesystem::path library = NATSC_SYSTEM_CLASSICUI;
    if (std::strcmp(fcitx::Instance::version(), "5.1.23") == 0) {
        Dl_info info{};
        if (dladdr(reinterpret_cast<void *>(&anchor), &info) && info.dli_fname)
            library = std::filesystem::path(info.dli_fname).parent_path() / "libnatsc-classicui.so";
    }
    // Keep the library loaded for the lifetime of its factory and addon instances.
    auto resolve = [](void *handle) -> fcitx::AddonFactory *(*)() {
        return handle ? reinterpret_cast<fcitx::AddonFactory *(*)()>(
            dlsym(handle, "fcitx_addon_factory_instance_classicui")) : nullptr;
    };
    void *handle = dlopen(library.c_str(), RTLD_NOW | RTLD_LOCAL);
    auto getFactory = resolve(handle);
    if (!getFactory && library != NATSC_SYSTEM_CLASSICUI) {
        if (handle) dlclose(handle);
        handle = dlopen(NATSC_SYSTEM_CLASSICUI, RTLD_NOW | RTLD_LOCAL);
        getFactory = resolve(handle);
    }
    if (!getFactory) {
        if (handle) dlclose(handle);
        return nullptr;
    }
    return getFactory();
}
}

extern "C" FCITX_ADDON_EXPORT fcitx::AddonFactory *fcitx_addon_factory_instance_classicui() {
    static auto *result = factory();
    return result;
}
