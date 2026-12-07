// SPDX-License-Identifier: MIT
// Exercise the real Wayland wire protocol without the user's compositor.
#include "wayland_surface.h"
#include "input-method-server.h"
#include <wayland-server.h>
#include <wayland-server-protocol.h>
#include <atomic>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fcntl.h>
#include <sys/socket.h>
#include <thread>
#include <tuple>
#include <unistd.h>
#include <vector>

namespace {
void Check(bool ok, const char *expr, int line) {
    if (!ok) {
        std::fprintf(stderr, "Check failed at %s:%d: %s\n", __FILE__, line, expr);
        std::abort();
    }
}
#define CHECK(expr) Check(static_cast<bool>(expr), #expr, __LINE__)

std::vector<uint8_t> solidPixels(uint32_t color) {
    std::vector<uint8_t> pixels(80 * 40 * 4);
    for (size_t i = 0; i < pixels.size(); i += 4) std::memcpy(pixels.data() + i, &color, 4);
    return pixels;
}
}

struct Server {
    wl_display *display = wl_display_create();
    wl_global *panelGlobal = nullptr;
    wl_global *seatGlobal = nullptr;
    wl_resource *surface = nullptr, *buffer = nullptr, *pointer = nullptr;
    bool overlay = false, inputEmpty = false;
    std::atomic<int> frames{0}, hidden{0}, surfaces{0}, roles{0}, overlays{0};
    std::atomic<int> pointerReleases{0}, seatReleases{0}, seatBinds{0}, pointerBinds{0};
    std::atomic<bool> pixelsCorrect{false}, deferReleases{false};
    std::atomic<uint32_t> lastColor{0};
    std::vector<wl_resource *> heldBuffers;
    int wakeFds[2]{-1, -1}, ackFds[2]{-1, -1};
    wl_event_source *wakeSource = nullptr;
    struct Cleanup { wl_listener listener{}; Server *server; } cleanup{{}, this};

    std::atomic<bool> mouseEnabled;
    explicit Server(bool mouse) : mouseEnabled(mouse) {
        wl_display_init_shm(display);
        wl_global_create(display, &wl_compositor_interface, 4, this, bindCompositor);
        panelGlobal = wl_global_create(display, &zwp_input_panel_v1_interface, 1, this, bindPanel);
        seatGlobal = wl_global_create(display, &wl_seat_interface, 5, this, bindSeat);
        CHECK(pipe2(wakeFds, O_CLOEXEC) == 0 && pipe2(ackFds, O_CLOEXEC) == 0);
        wakeSource = wl_event_loop_add_fd(wl_display_get_event_loop(display), wakeFds[0], WL_EVENT_READABLE, onWake, this);
        CHECK(wakeSource);
        cleanup.listener.notify = [](wl_listener *listener, void *) {
            auto *cleanup = reinterpret_cast<Cleanup *>(listener);
            wl_display_terminate(cleanup->server->display);
        };
    }
    ~Server() {
        if (wakeSource) wl_event_source_remove(wakeSource);
        for (int fd : {wakeFds[0], wakeFds[1], ackFds[0], ackFds[1]}) {
            if (fd >= 0) close(fd);
        }
        wl_display_destroy(display);
    }
    static int onWake(int fd, uint32_t, void *data) {
        char cmd = 0;
        if (read(fd, &cmd, 1) != 1) return 0;
        auto *s = static_cast<Server *>(data);
        if (cmd == 'R' && !s->heldBuffers.empty()) {
            wl_buffer_send_release(s->heldBuffers.front());
            s->heldBuffers.erase(s->heldBuffers.begin());
        } else if (cmd == 'A') {
            for (auto *buf : s->heldBuffers) wl_buffer_send_release(buf);
            s->heldBuffers.clear();
        } else if (cmd == 'G' && s->panelGlobal) {
            wl_global_destroy(s->panelGlobal);
            s->panelGlobal = nullptr;
        } else if (cmd == 'S' && s->seatGlobal) {
            wl_global_destroy(s->seatGlobal);
            s->pointer = nullptr;
            s->seatGlobal = wl_global_create(s->display, &wl_seat_interface, 5, s, bindSeat);
        } else if (cmd == 'M' && s->pointer && s->surface) {
            wl_pointer_send_enter(s->pointer, 10, s->surface, wl_fixed_from_int(15), wl_fixed_from_int(20));
            wl_pointer_send_motion(s->pointer, 11, wl_fixed_from_int(10), wl_fixed_from_int(12));
            wl_pointer_send_motion(s->pointer, 12, wl_fixed_from_int(20), wl_fixed_from_int(24));
            wl_pointer_send_motion(s->pointer, 13, wl_fixed_from_int(30), wl_fixed_from_int(36));
            wl_pointer_send_frame(s->pointer);
        }
        wl_display_flush_clients(s->display);
        char ack = cmd;
        CHECK(write(s->ackFds[1], &ack, 1) == 1);
        return 0;
    }
    void command(char cmd) {
        CHECK(write(wakeFds[1], &cmd, 1) == 1);
        char ack = 0;
        CHECK(read(ackFds[0], &ack, 1) == 1);
    }
    static void destroy(wl_client *, wl_resource *resource) { wl_resource_destroy(resource); }
    static void attach(wl_client *, wl_resource *resource, wl_resource *buffer, int32_t, int32_t) {
        static_cast<Server *>(wl_resource_get_user_data(resource))->buffer = buffer;
    }
    static void damage(wl_client *, wl_resource *, int32_t, int32_t, int32_t, int32_t) {}
    static void region(wl_client *, wl_resource *, wl_resource *) {}
    static void inputRegion(wl_client *, wl_resource *resource, wl_resource *region) {
        auto &s = *static_cast<Server *>(wl_resource_get_user_data(resource));
        s.inputEmpty = region != nullptr;
    }
    static void integer(wl_client *, wl_resource *, int32_t) {}
    static void commit(wl_client *, wl_resource *resource) {
        auto &s = *static_cast<Server *>(wl_resource_get_user_data(resource));
        if (!s.buffer) {
            ++s.hidden;
            if (s.pointer) {
                // Client already destroyed this wl_surface proxy before roundtrip,
                // so libwayland-client delivers surface == nullptr to enter().
                wl_pointer_send_enter(s.pointer, 4, resource, wl_fixed_from_int(5), wl_fixed_from_int(6));
            }
            return;
        }
        CHECK(s.overlay);
        // ClassicUI shares this client and cannot wrap our raw wl_surface.
        // Every recreated surface must exclude input unless compatibility is confirmed.
        CHECK(s.inputEmpty == !s.mouseEnabled);
        auto *buffer = wl_shm_buffer_get(s.buffer);
        CHECK(buffer && wl_shm_buffer_get_width(buffer) == 80 && wl_shm_buffer_get_height(buffer) == 40);
        wl_shm_buffer_begin_access(buffer);
        const uint32_t color = *static_cast<uint32_t *>(wl_shm_buffer_get_data(buffer));
        s.lastColor = color;
        s.pixelsCorrect = color == 0xff1c2530;
        wl_shm_buffer_end_access(buffer);
        const int frame = ++s.frames;
        if (s.pointer && !s.inputEmpty) {
            if (frame == 1) {
                wl_pointer_send_enter(s.pointer, 1, resource, wl_fixed_from_int(15), wl_fixed_from_int(20));
                wl_pointer_send_button(s.pointer, 2, 1, 0x110, WL_POINTER_BUTTON_STATE_PRESSED);
                wl_pointer_send_button(s.pointer, 3, 2, 0x110, WL_POINTER_BUTTON_STATE_RELEASED);
                wl_pointer_send_axis(s.pointer, 3, WL_POINTER_AXIS_VERTICAL_SCROLL, wl_fixed_from_int(15));
            } else {
                // Without a fresh surface enter, prior enter(nullptr) must not leave entered=true.
                wl_pointer_send_motion(s.pointer, 5, wl_fixed_from_int(15), wl_fixed_from_int(20));
                wl_pointer_send_button(s.pointer, 6, 4, 0x110, WL_POINTER_BUTTON_STATE_PRESSED);
            }
        }
        if (s.deferReleases) {
            s.heldBuffers.push_back(s.buffer);
        } else {
            wl_buffer_send_release(s.buffer);
        }
    }
    static void createSurface(wl_client *client, wl_resource *compositor, uint32_t id) {
        auto *s = static_cast<Server *>(wl_resource_get_user_data(compositor));
        ++s->surfaces;
        s->overlay = false;
        s->inputEmpty = false;
        s->surface = wl_resource_create(client, &wl_surface_interface, wl_resource_get_version(compositor), id);
        static const auto implementation = [] {
            struct wl_surface_interface result{};
            result.destroy=destroy;result.attach=attach;result.damage=damage;result.set_opaque_region=region;
            result.set_input_region=inputRegion;result.commit=commit;result.set_buffer_transform=integer;result.set_buffer_scale=integer;
            return result;
        }();
        wl_resource_set_implementation(s->surface, &implementation, s, nullptr);
    }
    static void changeRegion(wl_client *, wl_resource *, int32_t, int32_t, int32_t, int32_t) { CHECK(false); }
    static void createRegion(wl_client *client, wl_resource *, uint32_t id) {
        auto *resource = wl_resource_create(client, &wl_region_interface, 1, id);
        static const struct wl_region_interface implementation = {destroy, changeRegion, changeRegion};
        wl_resource_set_implementation(resource, &implementation, nullptr, nullptr);
    }
    static void bindCompositor(wl_client *client, void *data, uint32_t version, uint32_t id) {
        auto *resource=wl_resource_create(client,&wl_compositor_interface,version,id);
        static const auto implementation=[] { struct wl_compositor_interface result{};result.create_surface=createSurface;result.create_region=createRegion;return result; }();
        wl_resource_set_implementation(resource,&implementation,data,nullptr);
    }
    static void setToplevel(wl_client *, wl_resource *, wl_resource *, uint32_t) { CHECK(false); }
    static void setOverlay(wl_client *, wl_resource *resource) {
        auto *server=static_cast<Server *>(wl_resource_get_user_data(resource));server->overlay=true;++server->overlays;
    }
    static void getPanelSurface(wl_client *client, wl_resource *panel, uint32_t id, wl_resource *) {
        ++static_cast<Server *>(wl_resource_get_user_data(panel))->roles;
        auto *resource=wl_resource_create(client,&zwp_input_panel_surface_v1_interface,1,id);
        static const struct zwp_input_panel_surface_v1_interface implementation={setToplevel,setOverlay};
        wl_resource_set_implementation(resource,&implementation,wl_resource_get_user_data(panel),nullptr);
    }
    static void bindPanel(wl_client *client, void *data, uint32_t, uint32_t id) {
        auto *resource=wl_resource_create(client,&zwp_input_panel_v1_interface,1,id);
        static const struct zwp_input_panel_v1_interface implementation={getPanelSurface};
        wl_resource_set_implementation(resource,&implementation,data,nullptr);
    }
    static void setCursor(wl_client *, wl_resource *, uint32_t, wl_resource *, int32_t, int32_t) {}
    static void releasePointer(wl_client *, wl_resource *resource) {
        ++static_cast<Server *>(wl_resource_get_user_data(resource))->pointerReleases;
        wl_resource_destroy(resource);
    }
    static void releaseSeat(wl_client *, wl_resource *resource) {
        ++static_cast<Server *>(wl_resource_get_user_data(resource))->seatReleases;
        wl_resource_destroy(resource);
    }
    static void getPointer(wl_client *client, wl_resource *seat, uint32_t id) {
        auto *s=static_cast<Server *>(wl_resource_get_user_data(seat));
        ++s->pointerBinds;
        s->pointer=wl_resource_create(client,&wl_pointer_interface,5,id);
        static const struct wl_pointer_interface implementation={setCursor,releasePointer};
        wl_resource_set_implementation(s->pointer,&implementation,s,nullptr);
    }
    static void unused(wl_client *,wl_resource *,uint32_t) { CHECK(false); }
    static void bindSeat(wl_client *client, void *data, uint32_t version, uint32_t id) {
        auto *s = static_cast<Server *>(data);
        ++s->seatBinds;
        auto *resource=wl_resource_create(client,&wl_seat_interface,version,id);
        static const struct wl_seat_interface implementation={getPointer,unused,unused,releaseSeat};
        wl_resource_set_implementation(resource,&implementation,data,nullptr);
        wl_seat_send_capabilities(resource,WL_SEAT_CAPABILITY_POINTER);
        wl_seat_send_name(resource,"private-test-seat");
    }
};

void run(bool mouseEnabled) {
    int sockets[2];CHECK(socketpair(AF_UNIX,SOCK_STREAM|SOCK_CLOEXEC,0,sockets)==0);
    Server server(mouseEnabled);
    auto *client=wl_client_create(server.display,sockets[0]);CHECK(client);
    wl_client_add_destroy_listener(client,&server.cleanup.listener);
    std::thread thread([&]{wl_display_run(server.display);});
    auto *display=wl_display_connect_to_fd(sockets[1]);CHECK(display);
    std::vector<int> events;
    std::vector<std::tuple<int, double, double>> pointerEvents;
    bool strictInitialCoords = true;
    {
        WaylandSurface surface(display,[&](int kind,double x,double y,uint32_t revision){
            CHECK(revision==9);
            if (strictInitialCoords) {
                if (kind==4) { CHECK(x==0 && y==15); } else { CHECK(x==15 && y==20); }
            }
            pointerEvents.emplace_back(kind, x, y);
            events.push_back(kind);
        }, mouseEnabled);
        CHECK(!surface.ready());
        CHECK(wl_display_roundtrip(display)>=0);
        CHECK(wl_display_roundtrip(display)>=0);
        CHECK(surface.ready());
        std::vector<uint8_t> pixels = solidPixels(0xff1c2530);
        surface.present(2049,40,80*4,9,pixels); // Invalid dimensions cannot reach wl_shm.
        CHECK(wl_display_roundtrip(display)>=0);CHECK(server.frames==0);
        surface.present(80,40,80*4,9,pixels);
        CHECK(wl_display_roundtrip(display)>=0);
        CHECK(server.frames==1 && server.pixelsCorrect);
        CHECK(events == (mouseEnabled ? std::vector<int>{0,1,2,4} : std::vector<int>{}));
        surface.hide();CHECK(wl_display_roundtrip(display)>=0);CHECK(server.hidden==1);
        surface.present(80,40,80*4,9,pixels);
        CHECK(wl_display_roundtrip(display)>=0);CHECK(server.frames==2);CHECK(server.surfaces==2);CHECK(server.roles==2 && server.overlays==2);
        CHECK(events == (mouseEnabled ? std::vector<int>{0,1,2,4} : std::vector<int>{}));

        // Toggling setMouseEnabled hides when changed and recreates with the updated input region.
        surface.setMouseEnabled(mouseEnabled);
        CHECK(surface.visible());
        surface.setMouseEnabled(!mouseEnabled);
        CHECK(!surface.visible());
        server.mouseEnabled = !mouseEnabled;
        CHECK(wl_display_roundtrip(display) >= 0 && server.hidden == 2);
        surface.present(80, 40, 80 * 4, 9, pixels);
        CHECK(wl_display_roundtrip(display) >= 0 && surface.visible() && server.frames == 3 && server.surfaces == 3);
        surface.setMouseEnabled(mouseEnabled);
        server.mouseEnabled = mouseEnabled;
        CHECK(wl_display_roundtrip(display) >= 0 && server.hidden == 3);
        surface.present(80, 40, 80 * 4, 9, pixels);
        CHECK(wl_display_roundtrip(display) >= 0 && surface.visible() && server.frames == 4 && server.surfaces == 4);

        // Buffer backpressure: 3 unreleased buffers queue/coalesce pending, replay on release, hide() clears pending.
        server.deferReleases = true;
        surface.present(80, 40, 80 * 4, 9, solidPixels(0xff111111));
        surface.present(80, 40, 80 * 4, 9, solidPixels(0xff222222));
        surface.present(80, 40, 80 * 4, 9, solidPixels(0xff333333));
        CHECK(wl_display_roundtrip(display) >= 0 && server.frames == 7 && server.lastColor == 0xff333333);
        surface.present(80, 40, 80 * 4, 9, solidPixels(0xff444444));
        surface.present(80, 40, 80 * 4, 9, solidPixels(0xff555555));
        CHECK(wl_display_roundtrip(display) >= 0 && server.frames == 7);
        server.command('R');
        CHECK(wl_display_roundtrip(display) >= 0 && wl_display_roundtrip(display) >= 0);
        CHECK(server.frames == 8 && server.lastColor == 0xff555555);
        surface.present(80, 40, 80 * 4, 9, solidPixels(0xff666666));
        CHECK(wl_display_roundtrip(display) >= 0 && server.frames == 8);
        surface.hide();
        CHECK(wl_display_roundtrip(display) >= 0 && !surface.visible() && server.hidden == 4);
        server.command('R');
        CHECK(wl_display_roundtrip(display) >= 0 && wl_display_roundtrip(display) >= 0 && server.frames == 8);
        server.command('A');
        CHECK(wl_display_roundtrip(display) >= 0 && wl_display_roundtrip(display) >= 0);
        server.deferReleases = false;

        // Removing and re-advertising wl_seat releases the old seat/pointer and rebinds cleanly.
        surface.present(80, 40, 80 * 4, 9, pixels);
        CHECK(wl_display_roundtrip(display) >= 0 && surface.ready() && surface.visible() && server.frames == 9);
        strictInitialCoords = false;
        server.command('S');
        CHECK(wl_display_roundtrip(display) >= 0 && wl_display_roundtrip(display) >= 0 && wl_display_roundtrip(display) >= 0);
        CHECK(server.seatReleases == 1 && server.pointerReleases == 1);
        CHECK(server.seatBinds == 2 && server.pointerBinds == 2);
        pointerEvents.clear();
        server.command('M');
        CHECK(wl_display_roundtrip(display) >= 0);
        if (mouseEnabled) {
            CHECK(pointerEvents.size() == 2);
            CHECK(pointerEvents[0] == std::make_tuple(0, 15.0, 20.0));
            CHECK(pointerEvents[1] == std::make_tuple(0, 30.0, 36.0));
        } else {
            CHECK(pointerEvents.empty());
        }

        // Removing a required global marks the surface unready and hides it.
        server.command('G');
        CHECK(wl_display_roundtrip(display) >= 0 && wl_display_roundtrip(display) >= 0);
        CHECK(!surface.ready() && !surface.visible() && server.hidden == 5);
        surface.present(80, 40, 80 * 4, 9, std::move(pixels));
        CHECK(wl_display_roundtrip(display) >= 0 && server.frames == 9);
    }
    CHECK(wl_display_roundtrip(display) >= 0);
    CHECK(server.pointerReleases == 2);
    CHECK(server.seatReleases == 2);
    wl_display_disconnect(display);
    thread.join();
}

int main() { run(false); run(true); }
