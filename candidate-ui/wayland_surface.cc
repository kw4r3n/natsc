// SPDX-License-Identifier: MIT
#include "wayland_surface.h"
#include "input-method-client.h"
#include <algorithm>
#include <cstring>
#include <sys/mman.h>
#include <unistd.h>
#include <utility>

struct WaylandSurface::State {
    struct Frame {
        int width = 0, height = 0, stride = 0;
        uint32_t revision = 0;
        std::vector<uint8_t> pixels;
    };
    struct Buffer {
        State *owner;
        wl_buffer *proxy = nullptr;
        ~Buffer() {
            if (proxy) wl_buffer_destroy(proxy);
        }
    };
    wl_display *display;
    wl_registry *registry = nullptr;
    wl_compositor *compositor = nullptr;
    wl_shm *shm = nullptr;
    zwp_input_panel_v1 *panel = nullptr;
    wl_surface *surface = nullptr;
    zwp_input_panel_surface_v1 *panelSurface = nullptr;
    wl_seat *seat = nullptr;
    wl_pointer *pointer = nullptr;
    uint32_t compositorName = 0, shmName = 0, panelName = 0, seatName = 0;
    uint32_t revision = 0;
    bool mouseEnabled;
    bool entered = false, shown = false, globalsValid = true, motionPending = false;
    double pointerX = 0, pointerY = 0;
    Pointer onPointer;
    std::vector<std::unique_ptr<Buffer>> buffers;
    Frame pending;

    static void releasePointer(wl_pointer *pointer) {
        if (wl_pointer_get_version(pointer) >= WL_POINTER_RELEASE_SINCE_VERSION)
            wl_pointer_release(pointer);
        else
            wl_pointer_destroy(pointer);
    }
    static void releaseSeat(wl_seat *seat) {
        if (wl_seat_get_version(seat) >= WL_SEAT_RELEASE_SINCE_VERSION)
            wl_seat_release(seat);
        else
            wl_seat_destroy(seat);
    }
    State(wl_display *display, Pointer callback, bool mouse) : display(display), mouseEnabled(mouse), onPointer(std::move(callback)) {
        registry = wl_display_get_registry(display);
        static const wl_registry_listener listener = {global, removed};
        wl_registry_add_listener(registry, &listener, this);
        wl_display_flush(display);
    }
    ~State() {
        pending = {};
        if (panelSurface) zwp_input_panel_surface_v1_destroy(panelSurface);
        if (surface) wl_surface_destroy(surface);
        buffers.clear();
        if (pointer) releasePointer(pointer);
        if (seat) releaseSeat(seat);
        if (panel) zwp_input_panel_v1_destroy(panel);
        if (shm) wl_shm_destroy(shm);
        if (compositor) wl_compositor_destroy(compositor);
        if (registry) wl_registry_destroy(registry);
        wl_display_flush(display);
    }
    static void global(void *data, wl_registry *registry, uint32_t name, const char *interface, uint32_t version) {
        auto &s = *static_cast<State *>(data);
        if (!std::strcmp(interface, "wl_compositor") && !s.compositor) {
            s.compositorName = name;
            s.compositor = static_cast<wl_compositor *>(wl_registry_bind(registry, name, &wl_compositor_interface, std::min(version, 4u)));
        } else if (!std::strcmp(interface, "wl_shm") && !s.shm) {
            s.shmName = name;
            s.shm = static_cast<wl_shm *>(wl_registry_bind(registry, name, &wl_shm_interface, 1));
            static const wl_shm_listener listener = {shmFormat};
            wl_shm_add_listener(s.shm, &listener, &s);
        } else if (!std::strcmp(interface, "zwp_input_panel_v1") && !s.panel) {
            s.panelName = name;
            s.panel = static_cast<zwp_input_panel_v1 *>(wl_registry_bind(registry, name, &zwp_input_panel_v1_interface, 1));
        } else if (!std::strcmp(interface, "wl_seat") && !s.seat) {
            s.seatName = name;
            s.seat = static_cast<wl_seat *>(wl_registry_bind(registry, name, &wl_seat_interface, std::min(version, 5u)));
            static const wl_seat_listener listener = {capabilities, onSeatName};
            wl_seat_add_listener(s.seat, &listener, &s);
        }
    }
    static void shmFormat(void *, wl_shm *, uint32_t) {}
    static void removed(void *data, wl_registry *, uint32_t name) {
        auto &s = *static_cast<State *>(data);
        if (name == s.compositorName || name == s.shmName || name == s.panelName) {
            s.globalsValid = false;
            s.hide();
        } else if (s.seat && name == s.seatName) {
            if (s.pointer) {
                if (s.entered && s.shown) s.onPointer(3, 0, 0, s.revision);
                releasePointer(s.pointer);
                s.pointer = nullptr;
            }
            releaseSeat(s.seat);
            s.seat = nullptr;
            s.seatName = 0;
            s.entered = false;
            s.motionPending = false;
        }
    }
    static void onSeatName(void *, wl_seat *, const char *) {}
    static void capabilities(void *data, wl_seat *seat, uint32_t capabilities) {
        auto &s = *static_cast<State *>(data);
        if ((capabilities & WL_SEAT_CAPABILITY_POINTER) && !s.pointer) {
            s.pointer = wl_seat_get_pointer(seat);
            static const auto listener = [] {
                wl_pointer_listener result{};
                result.enter = enter; result.leave = leave; result.motion = motion; result.button = button;
                result.axis = axis; result.frame = frame; result.axis_source = axisSource;
                result.axis_stop = axisStop; result.axis_discrete = axisDiscrete;
                return result;
            }();
            wl_pointer_add_listener(s.pointer, &listener, &s);
        } else if (!(capabilities & WL_SEAT_CAPABILITY_POINTER) && s.pointer) {
            if (s.entered && s.shown) s.onPointer(3, 0, 0, s.revision);
            releasePointer(s.pointer); s.pointer = nullptr; s.entered = false; s.motionPending = false;
        }
    }
    static void enter(void *data, wl_pointer *, uint32_t, wl_surface *surface, wl_fixed_t x, wl_fixed_t y) {
        auto &s = *static_cast<State *>(data);
        s.entered = s.mouseEnabled && surface && surface == s.surface;
        s.motionPending = false;
        if (s.entered) s.move(x, y);
    }
    static void leave(void *data, wl_pointer *, uint32_t, wl_surface *) {
        auto &s = *static_cast<State *>(data);
        s.motionPending = false;
        if (s.entered && s.shown) s.onPointer(3, 0, 0, s.revision);
        s.entered = false;
    }
    static void motion(void *data, wl_pointer *pointer, uint32_t, wl_fixed_t x, wl_fixed_t y) {
        auto &s = *static_cast<State *>(data);
        if (!s.entered) return;
        s.pointerX = wl_fixed_to_double(x);
        s.pointerY = wl_fixed_to_double(y);
        if (wl_pointer_get_version(pointer) >= WL_POINTER_FRAME_SINCE_VERSION)
            s.motionPending = true;
        else if (s.shown)
            s.onPointer(0, s.pointerX, s.pointerY, s.revision);
    }
    void move(wl_fixed_t x, wl_fixed_t y) {
        pointerX = wl_fixed_to_double(x); pointerY = wl_fixed_to_double(y);
        if (shown) onPointer(0, pointerX, pointerY, revision);
    }
    void flushMotion() {
        if (motionPending) {
            motionPending = false;
            if (entered && shown) onPointer(0, pointerX, pointerY, revision);
        }
    }
    static void button(void *data, wl_pointer *, uint32_t, uint32_t, uint32_t button, uint32_t state) {
        auto &s = *static_cast<State *>(data);
        s.flushMotion();
        if (s.entered && s.shown && button == 0x110)
            s.onPointer(state == WL_POINTER_BUTTON_STATE_PRESSED ? 1 : 2, s.pointerX, s.pointerY, s.revision);
    }
    static void axis(void *data, wl_pointer *, uint32_t, uint32_t axis, wl_fixed_t value) {
        auto &s = *static_cast<State *>(data);
        s.flushMotion();
        if (s.entered && s.shown)
            s.onPointer(4, axis == WL_POINTER_AXIS_HORIZONTAL_SCROLL ? wl_fixed_to_double(value) : 0,
                        axis == WL_POINTER_AXIS_VERTICAL_SCROLL ? wl_fixed_to_double(value) : 0, s.revision);
    }
    static void frame(void *data, wl_pointer *) {
        static_cast<State *>(data)->flushMotion();
    }
    static void axisSource(void *, wl_pointer *, uint32_t) {}
    static void axisStop(void *, wl_pointer *, uint32_t, uint32_t) {}
    static void axisDiscrete(void *, wl_pointer *, uint32_t, int32_t) {}
    bool ready() const { return globalsValid && compositor && shm && panel; }
    void present(Frame image) {
        if (!ready()) return;
        // Keep at most three compositor-owned frames and one newest pending frame.
        if (buffers.size() >= 3) { pending = std::move(image); return; }
        const size_t size = image.pixels.size();
        int fd = memfd_create("natsc-candidate-frame", MFD_CLOEXEC);
        if (fd < 0) return;
        if (ftruncate(fd, static_cast<off_t>(size)) < 0) {
            close(fd);
            return;
        }
        void *data = mmap(nullptr, size, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
        if (data == MAP_FAILED) {
            close(fd);
            return;
        }
        std::memcpy(data, image.pixels.data(), size);
        auto *pool = wl_shm_create_pool(shm, fd, static_cast<int32_t>(size));
        munmap(data, size);
        close(fd);
        if (!pool) return;
        auto buffer = std::make_unique<Buffer>();
        buffer->owner = this;
        buffer->proxy = wl_shm_pool_create_buffer(pool, 0, image.width, image.height, image.stride, WL_SHM_FORMAT_ARGB8888);
        wl_shm_pool_destroy(pool);
        if (!buffer->proxy) return;
        if (!surface) {
            surface = wl_compositor_create_surface(compositor);
            if (!surface) return;
            // Stock ClassicUI cannot handle foreign surfaces on its connection.
            if (!mouseEnabled) {
                if (auto *inputRegion = wl_compositor_create_region(compositor)) {
                    wl_surface_set_input_region(surface, inputRegion);
                    wl_region_destroy(inputRegion);
                }
            }
            panelSurface = zwp_input_panel_v1_get_input_panel_surface(panel, surface);
            if (!panelSurface) {
                wl_surface_destroy(surface);
                surface = nullptr;
                return;
            }
            zwp_input_panel_surface_v1_set_overlay_panel(panelSurface);
        }
        static const wl_buffer_listener listener = {released};
        wl_buffer_add_listener(buffer->proxy, &listener, buffer.get());
        revision = image.revision;
        shown = true;
        wl_surface_attach(surface, buffer->proxy, 0, 0);
        wl_surface_damage(surface, 0, 0, image.width, image.height);
        wl_surface_commit(surface);
        buffers.push_back(std::move(buffer));
        wl_display_flush(display);
    }
    static void released(void *data, wl_buffer *) {
        auto *buffer = static_cast<Buffer *>(data);
        auto *owner = buffer->owner;
        std::erase_if(owner->buffers, [buffer](const auto &item) { return item.get() == buffer; });
        if (!owner->pending.pixels.empty()) {
            auto pending = std::exchange(owner->pending, {});
            owner->present(std::move(pending));
        }
    }
    void hide() {
        shown = false;
        motionPending = false;
        pending = {};
        if (surface) {
            wl_surface_attach(surface, nullptr, 0, 0);
            wl_surface_commit(surface);
            // KWin keeps one input-panel window. Recreate the role after a hide
            // so a ClassicUI panel cannot leave this surface's role obsolete.
            if (panelSurface) zwp_input_panel_surface_v1_destroy(panelSurface);
            panelSurface = nullptr;
            wl_surface_destroy(surface);
            surface = nullptr;
            entered = false;
            wl_display_flush(display);
        }
    }
};

WaylandSurface::WaylandSurface(wl_display *display, Pointer pointer, bool mouseEnabled) : state_(std::make_unique<State>(display, std::move(pointer), mouseEnabled)) {}
WaylandSurface::~WaylandSurface() = default;
bool WaylandSurface::ready() const { return state_->ready(); }
bool WaylandSurface::visible() const { return state_->shown; }
void WaylandSurface::present(int width, int height, int stride, uint32_t revision, std::vector<uint8_t> pixels) {
    if (width < 1 || height < 1 || width > 2048 || height > 2048 || stride != width * 4
        || pixels.size() != static_cast<size_t>(stride) * height) return;
    state_->present({width, height, stride, revision, std::move(pixels)});
}
void WaylandSurface::hide() { state_->hide(); }

void WaylandSurface::setMouseEnabled(bool enabled) {
    if (state_->mouseEnabled != enabled) { state_->hide(); state_->mouseEnabled = enabled; }
}
