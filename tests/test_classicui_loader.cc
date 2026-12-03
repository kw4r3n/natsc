// SPDX-License-Identifier: MIT
#include <fcitx/instance.h>
#include <dlfcn.h>
#include <cassert>
#include <cstdlib>
#include <fstream>
#include <iterator>
#include <string>

const char *fcitx::Instance::version() { return std::getenv("NATSC_TEST_CORE_VERSION"); }

int main(int argc, char **argv) {
    assert(argc == 3);
    void *loader = dlopen(argv[1], RTLD_NOW | RTLD_LOCAL);
    assert(loader);
    auto factory = reinterpret_cast<void *(*)()>(dlsym(loader, "fcitx_addon_factory_instance_classicui"));
    assert(factory);
    auto *instance = factory();
    assert(instance);
    Dl_info info{};
    assert(dladdr(instance, &info) && info.dli_fname);
    assert(std::string(info.dli_fname) == argv[2]);
    if (std::string(std::getenv("NATSC_TEST_CORE_VERSION")) != "5.1.23") {
        std::ifstream maps("/proc/self/maps");
        std::string contents((std::istreambuf_iterator<char>(maps)), {});
        assert(contents.find("/libnatsc-classicui.so") == std::string::npos);
    }
}
