// SPDX-License-Identifier: MIT
#include <fcitx/instance.h>
#include <dlfcn.h>
#include <cstdio>
#include <cstdlib>
#include <fstream>
#include <iterator>
#include <string>

namespace {
void Check(bool ok, const char *expr, int line) {
    if (!ok) {
        std::fprintf(stderr, "Check failed at %s:%d: %s\n", __FILE__, line, expr);
        std::abort();
    }
}
#define CHECK(expr) Check(static_cast<bool>(expr), #expr, __LINE__)
}

const char *fcitx::Instance::version() { return std::getenv("NATSC_TEST_CORE_VERSION"); }

int main(int argc, char **argv) {
    CHECK(argc == 3);
    void *loader = dlopen(argv[1], RTLD_NOW | RTLD_LOCAL);
    CHECK(loader);
    auto factory = reinterpret_cast<void *(*)()>(dlsym(loader, "fcitx_addon_factory_instance_classicui"));
    CHECK(factory);
    auto *instance = factory();
    CHECK(instance);
    Dl_info info{};
    CHECK(dladdr(instance, &info) && info.dli_fname);
    CHECK(std::string(info.dli_fname) == argv[2]);
    if (std::string(std::getenv("NATSC_TEST_CORE_VERSION")) != "5.1.23") {
        std::ifstream maps("/proc/self/maps");
        std::string contents((std::istreambuf_iterator<char>(maps)), {});
        CHECK(contents.find("/libnatsc-classicui.so") == std::string::npos);
    }
}
