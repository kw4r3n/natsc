BAZELISK ?=
CMAKE ?= cmake
GGML_NATIVE ?= ON
BUILD_JOBS ?= $(shell nproc 2>/dev/null || echo 4)
MOZC = $(CURDIR)/build/mozkey/src
FLAGS = -c opt --//unix/fcitx5:use_server=False --dynamic_mode=off --copt=-fvisibility=hidden --linkopt=-Wl,--exclude-libs,ALL --linkopt=-Wl,--undefined-version
RUNTIME_FLAGS = -DCMAKE_BUILD_TYPE=Release -DBUILD_SHARED_LIBS=OFF -DGGML_NATIVE=$(GGML_NATIVE) -DGGML_CUDA=OFF -DLLAMA_BUILD_TESTS=OFF -DLLAMA_BUILD_EXAMPLES=OFF -DLLAMA_BUILD_SERVER=ON -DLLAMA_BUILD_UI=OFF -DLLAMA_USE_PREBUILT_UI=OFF -DLLAMA_OPENSSL=OFF

.PHONY: doctor install update uninstall install-icons install-themes prepare build scorer test smoke runtime runtime-vulkan model lexical test-lexical dictionary test-dictionary test-japanese-learning install-runtime test-gui settings test-full-settings
doctor:
	python3 scripts/doctor.py

install:
	python3 scripts/install.py

update:
	python3 scripts/install.py update

uninstall:
	python3 scripts/install.py uninstall

prepare:
	python3 scripts/prepare.py

build: prepare
	cd "$(MOZC)" && bin="$$(BAZELISK="$(BAZELISK)" python3 "$(CURDIR)/scripts/ensure_bazelisk.py")" && "$$bin" build //unix/fcitx5:natsc.so //zenz_scorer:natsc_scorer //natsc_dictionary:natsc_dictionary //natsc_settings:natsc_settings $(FLAGS)

scorer: prepare
	cd "$(MOZC)" && bin="$$(BAZELISK="$(BAZELISK)" python3 "$(CURDIR)/scripts/ensure_bazelisk.py")" && "$$bin" build //zenz_scorer:natsc_scorer $(FLAGS)

settings: prepare
	cd "$(MOZC)" && bin="$$(BAZELISK="$(BAZELISK)" python3 "$(CURDIR)/scripts/ensure_bazelisk.py")" && "$$bin" build //natsc_settings:natsc_settings $(FLAGS)

dictionary: prepare
	cd "$(MOZC)" && bin="$$(BAZELISK="$(BAZELISK)" python3 "$(CURDIR)/scripts/ensure_bazelisk.py")" && "$$bin" build //natsc_dictionary:natsc_dictionary $(FLAGS)

test-dictionary: dictionary
	python3 -m unittest discover -s tests -p 'test_dictionary_cli.py' -v

test-full-settings: smoke
	cd "$(MOZC)" && bin="$$(BAZELISK="$(BAZELISK)" python3 "$(CURDIR)/scripts/ensure_bazelisk.py")" && "$$bin" build //natsc_settings:settings_gui_test $(FLAGS)
	python3 tests/verify_full_settings.py
	cd "$(MOZC)" && bin="$$(BAZELISK="$(BAZELISK)" python3 "$(CURDIR)/scripts/ensure_bazelisk.py")" && "$$bin" test //config:config_handler_test //unix/fcitx5:natsc_settings_client_test $(FLAGS) --test_output=errors

test-gui: test-full-settings
	python3 -m unittest discover -s tests -p 'test_dictionary_gui.py' -v

test-japanese-learning: smoke
	mkdir -p build/benchmark
	set -e; libdir="$$(pkg-config --variable=libdir Fcitx5Core)"; flags="$$(pkg-config --cflags --libs Fcitx5Core Fcitx5Module)"; $(CXX) -std=c++20 -O2 -Wall -Wextra -Werror -DNATSC_SYSTEM_FCITX5_LIBDIR="\"$$libdir/fcitx5\"" tests/probe_japanese_learning.cc -o build/benchmark/probe_japanese_learning $$flags
	python3 tests/verify_japanese_learning.py --dictionary-command "$(MOZC)/bazel-bin/natsc_dictionary/natsc_dictionary"

runtime: prepare
	$(CMAKE) -S build/llama.cpp -B build/runtime -G Ninja $(RUNTIME_FLAGS) -DGGML_VULKAN=OFF
	$(CMAKE) --build build/runtime --target llama-server -j $(BUILD_JOBS)

runtime-vulkan: prepare
	$(CMAKE) -S build/llama.cpp -B build/runtime-vulkan -G Ninja $(RUNTIME_FLAGS) -DGGML_VULKAN=ON
	$(CMAKE) --build build/runtime-vulkan --target llama-server -j $(BUILD_JOBS)

model:
	python3 scripts/download_model.py

install-runtime:
	python3 scripts/install_runtime.py

install-icons:
	set -e; for n in natsc natsc-latin; do for s in 16 32 48 128 256; do install -Dm644 data/icons/$$n-$$s.png "$${XDG_DATA_HOME:-$$HOME/.local/share}/icons/hicolor/$${s}x$${s}/apps/$$n.png"; done; install -Dm644 data/icons/$$n.svg "$${XDG_DATA_HOME:-$$HOME/.local/share}/icons/hicolor/scalable/apps/$$n.svg"; done
	gtk-update-icon-cache -q -t "$${XDG_DATA_HOME:-$$HOME/.local/share}/icons/hicolor" 2>/dev/null || true

install-themes:
	set -e; for f in data/themes/natsc-*/*; do install -Dm644 "$$f" "$${XDG_DATA_HOME:-$$HOME/.local/share}/fcitx5/themes/$${f#data/themes/}"; done

lexical:
	python3 scripts/prepare_lexical.py
	$(MAKE) -C latin all

test-lexical: lexical
	$(MAKE) -C latin check smoke

test: prepare dictionary scorer
	QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests -p 'test_*.py' -v
	cd "$(MOZC)" && bin="$$(BAZELISK="$(BAZELISK)" python3 "$(CURDIR)/scripts/ensure_bazelisk.py")" && "$$bin" test //natsc_mixed:mixed_test //session:zenz_client_factory_test //session:zenz_unix_socket_client_test //session:zenz_adoption_policy_test //session:session_test //dictionary/system:system_dictionary_test //zenz:zenz_unix_socket_path_test //zenz_scorer:posix_server_test //zenz_scorer:llama_http_client_test //zenz_scorer:llama_backend_integration_test //zenz_scorer:jinen_prompt_test $(FLAGS) --test_output=errors

smoke: build
	mkdir -p build/smoke/addon build/smoke/share/fcitx5/addon build/smoke/share/fcitx5/inputmethod
	cp data/natsc-addon.conf build/smoke/share/fcitx5/addon/natsc.conf
	cp data/natsc-inputmethod.conf build/smoke/share/fcitx5/inputmethod/natsc.conf
	ln -sf "$(MOZC)/bazel-bin/unix/fcitx5/natsc.so" build/smoke/addon/natsc.so
	set -e; libdir="$$(pkg-config --variable=libdir Fcitx5Core)"; flags="$$(pkg-config --cflags --libs Fcitx5Core Fcitx5Module)"; $(CXX) -std=c++20 -Wall -Wextra -DNATSC_SYSTEM_FCITX5_LIBDIR="\"$$libdir/fcitx5\"" tests/smoke_fcitx.cc -o build/smoke_fcitx $$flags
	build/smoke_fcitx build/smoke

.PHONY: candidate-ui test-candidate-ui install-candidate-ui
candidate-ui:
	mkdir -p build/candidate-ui
	wayland-scanner client-header candidate-ui/protocol/input-method-unstable-v1.xml build/candidate-ui/input-method-client.h
	wayland-scanner private-code candidate-ui/protocol/input-method-unstable-v1.xml build/candidate-ui/input-method-protocol.c
	set -e; cflags="$$(pkg-config --cflags wayland-client)"; $(CC) -fPIC -c build/candidate-ui/input-method-protocol.c -o build/candidate-ui/input-method-protocol.o $$cflags
	set -e; flags="$$(pkg-config --cflags --libs Fcitx5Core Fcitx5Module wayland-client)"; $(CXX) -std=c++20 -O2 -g -fPIC -shared -Wall -Wextra -Werror candidate-ui/addon.cc candidate-ui/wayland_surface.cc build/candidate-ui/input-method-protocol.o -Ibuild/candidate-ui -o build/candidate-ui/libnatscquick.so $$flags

test-candidate-ui: candidate-ui lexical smoke
	wayland-scanner server-header candidate-ui/protocol/input-method-unstable-v1.xml build/candidate-ui/input-method-server.h
	set -e; flags="$$(pkg-config --cflags --libs wayland-client wayland-server)"; $(CXX) -std=c++20 -O1 -g -Wall -Wextra -Werror -Icandidate-ui -Ibuild/candidate-ui tests/test_wayland_surface.cc candidate-ui/wayland_surface.cc build/candidate-ui/input-method-protocol.o -o build/candidate-ui/test-wayland-surface $$flags -pthread
	build/candidate-ui/test-wayland-surface
	QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests -p 'test_candidate_ui.py' -v
	QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests -p 'test_candidate_placement.py' -v
	node tests/test_candidate_anchor.js
	python3 tests/verify_quick_panel.py
	python3 tests/verify_candidate_shortcuts.py
	python3 tests/verify_classicui_metadata.py

install-candidate-ui: candidate-ui
	python3 scripts/install_candidate_ui.py
