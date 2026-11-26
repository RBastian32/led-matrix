# Host-gcc unit tests for SDK-free firmware code. Run: make -C led-matrix/firmware/test
CC := gcc
CFLAGS ?= -std=c11 -Wall -Wextra -Werror -O1
LDLIBS := -lm
BUILD := build
SRC := ../src
TESTS := test_config test_gamma test_brightness test_patterns test_frame

.PHONY: all clean
all: $(addprefix $(BUILD)/,$(TESTS))
	@for t in $^; do echo "== $$t"; $$t || exit 1; done

# SDK-free sources each test links against.
$(BUILD)/test_gamma: $(SRC)/gamma.c
$(BUILD)/test_brightness: $(SRC)/brightness.c
$(BUILD)/test_patterns: $(SRC)/patterns.c
$(BUILD)/test_frame: $(SRC)/frame.c $(SRC)/gamma.c $(SRC)/patterns.c

$(BUILD)/%: %.c | $(BUILD)
	$(CC) $(CFLAGS) -MMD -MP -o $@ $(filter %.c,$^) $(LDLIBS)

-include $(wildcard $(BUILD)/*.d)

$(BUILD):
	mkdir -p $@

clean:
	rm -rf $(BUILD)
