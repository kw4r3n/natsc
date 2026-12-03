ROOT := $(abspath ..)
OUT := $(ROOT)/build/lexical
CXXFLAGS += -std=c++20 -O2 -Wall -Wextra -fPIC -fvisibility=hidden
PACKAGES = Fcitx5Core Fcitx5Module sqlite3 libutf8proc hunspell

.PHONY: all check smoke
all:
	mkdir -p $(OUT)/addon $(OUT)/share/fcitx5/addon $(OUT)/share/fcitx5/inputmethod
	$(CXX) $(CXXFLAGS) -shared addon.cc lexical.cc history.cc -Wl,--version-script=natsclatin.exports -o $(OUT)/addon/natsclatin.so $$(pkg-config --cflags --libs $(PACKAGES))
	cp data/natsclatin.conf $(OUT)/share/fcitx5/addon/
	cp data/natsc-latin-*.conf $(OUT)/share/fcitx5/inputmethod/

check:
	mkdir -p $(OUT)
	$(CXX) -std=c++20 -O2 -Wall -Wextra -I. $(ROOT)/tests/test_lexical_model.cc lexical.cc -o $(OUT)/test_lexical_model $$(pkg-config --cflags --libs sqlite3 libutf8proc hunspell)
	$(OUT)/test_lexical_model $(OUT)
	$(CXX) -std=c++20 -O2 -Wall -Wextra -I. $(ROOT)/tests/test_lexical_history.cc lexical.cc history.cc -o $(OUT)/test_lexical_history $$(pkg-config --cflags --libs sqlite3 libutf8proc hunspell)
	$(OUT)/test_lexical_history $(OUT)

smoke: all
	$(CXX) -std=c++20 -O2 -Wall -Wextra -DNATSC_SYSTEM_FCITX5_LIBDIR=\"$$(pkg-config --variable=libdir Fcitx5Core)/fcitx5\" $(ROOT)/tests/smoke_lexical.cc -o $(OUT)/smoke_lexical $$(pkg-config --cflags --libs Fcitx5Core Fcitx5Module sqlite3 libutf8proc)
	$(OUT)/smoke_lexical $(OUT)
