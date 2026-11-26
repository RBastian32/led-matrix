# Host-gcc unit tests for SDK-free firmware code. Run: make -C led-matrix/firmware/test
CC := gcc
CFLAGS ?= -std=c11 -Wall -Wextra -Werror -O1
LDLIBS := -lm
BUILD := build
SRC := ../src
TESTS := test_config test_gamma test_brightness test_patterns test_frame
BINS := $(addprefix $(BUILD)/,$(TESTS))

.PHONY: all clean
all: $(BINS)
	@for t in $^; do echo "== $$t"; $$t || exit 1; done

# SDK-free sources each test links against.
$(BUILD)/test_gamma: $(BUILD)/gamma.o
$(BUILD)/test_brightness: $(BUILD)/brightness.o
$(BUILD)/test_patterns: $(BUILD)/patterns.o
$(BUILD)/test_frame: $(BUILD)/frame.o $(BUILD)/gamma.o $(BUILD)/patterns.o

$(BINS): $(BUILD)/%: $(BUILD)/%.o
	$(CC) $(CFLAGS) -o $@ $^ $(LDLIBS)

# One object per translation unit, so each gets its own header dependency file.
$(BUILD)/%.o: %.c | $(BUILD)
	$(CC) $(CFLAGS) -MMD -MP -c -o $@ $<

$(BUILD)/%.o: $(SRC)/%.c | $(BUILD)
	$(CC) $(CFLAGS) -MMD -MP -c -o $@ $<

-include $(wildcard $(BUILD)/*.d)

$(BUILD):
	mkdir -p $@

clean:
	rm -rf $(BUILD)
