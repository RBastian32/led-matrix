# Host-gcc unit tests for SDK-free firmware code. Run: make -C led-matrix/firmware/test
CC := gcc
CFLAGS ?= -std=c11 -Wall -Wextra -Werror -O1 -MMD -MP
BUILD := build
TESTS := test_config

.PHONY: all clean
all: $(addprefix $(BUILD)/,$(TESTS))
	@for t in $^; do echo "== $$t"; ./$$t || exit 1; done

$(BUILD)/%: %.c | $(BUILD)
	$(CC) $(CFLAGS) -o $@ $<

-include $(wildcard $(BUILD)/*.d)

$(BUILD):
	mkdir -p $@

clean:
	rm -rf $(BUILD)
