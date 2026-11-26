# Host-gcc unit tests for SDK-free firmware code. Run: make -C led-matrix/firmware/test
CC := gcc
CFLAGS ?= -std=c11 -Wall -Wextra -Werror -O1
LDLIBS := -lm
BUILD := build
SRC := ../src
TESTS := test_config test_gamma test_brightness test_patterns test_frame \
	test_protocol test_font test_fallback test_hostlink
BINS := $(addprefix $(BUILD)/,$(TESTS))

.PHONY: all clean
all: $(BINS)
	@for t in $^; do echo "== $$t"; $$t || exit 1; done

# SDK-free sources each test links against.
$(BUILD)/test_gamma: $(BUILD)/gamma.o
$(BUILD)/test_brightness: $(BUILD)/brightness.o
$(BUILD)/test_patterns: $(BUILD)/patterns.o
$(BUILD)/test_frame: $(BUILD)/frame.o $(BUILD)/gamma.o
$(BUILD)/test_protocol: $(BUILD)/protocol.o $(BUILD)/crc16.o
$(BUILD)/test_font: $(BUILD)/font5x7.o
$(BUILD)/test_fallback: $(BUILD)/fallback.o $(BUILD)/font5x7.o
$(BUILD)/test_hostlink: $(BUILD)/hostlink.o $(BUILD)/protocol.o $(BUILD)/crc16.o

# Links only objects: a .d file may add sources and headers as prerequisites.
$(BINS): $(BUILD)/%: $(BUILD)/%.o
	$(CC) $(CFLAGS) -o $@ $(filter %.o,$^) $(LDLIBS)

# One object per translation unit, so each gets its own header dependency file.
vpath %.c $(SRC)
$(BUILD)/%.o: %.c | $(BUILD)
	$(CC) $(CFLAGS) -MMD -MP -c -o $@ $<

-include $(wildcard $(BUILD)/*.d)

$(BUILD):
	mkdir -p $@

clean:
	rm -rf $(BUILD)
