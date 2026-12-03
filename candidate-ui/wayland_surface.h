// SPDX-License-Identifier: MIT
#pragma once
#include <wayland-client.h>
#include <cstdint>
#include <functional>
#include <memory>
#include <vector>

// Borrows Fcitx's input-method connection. KWin owns the caret placement.
class WaylandSurface {
public:
    using Pointer = std::function<void(int, double, double, uint32_t)>;
    WaylandSurface(wl_display *display, Pointer pointer, bool mouseEnabled = false);
    ~WaylandSurface();
    WaylandSurface(const WaylandSurface &) = delete;
    WaylandSurface &operator=(const WaylandSurface &) = delete;
    bool ready() const;
    bool visible() const;
    void present(int width, int height, int stride, uint32_t revision, std::vector<uint8_t> pixels);
    void hide();
    void setMouseEnabled(bool enabled);
private:
    struct State;
    std::unique_ptr<State> state_;
};
