# Host-gcc unit tests for SDK-free firmware code. Run: make -C led-matrix/firmware/test
CC := gcc
CFLAGS ?= -std=c11 -Wall -Wextra -Werror -O1
LDLIBS := -lm
BUILD := build
OBJ := $(BUILD)/obj
SRC := ../src
TESTS := test_config test_gamma test_brightness test_patterns test_frame
BINS := $(addprefix $(BUILD)/,$(TESTS))

.PHONY: all clean
all: $(BINS)
	@for t in $^; do echo "== $$t"; $$t || exit 1; done

# SDK-free sources each test links against.
$(BUILD)/test_gamma: $(OBJ)/gamma.o
$(BUILD)/test_brightness: $(OBJ)/brightness.o
$(BUILD)/test_patterns: $(OBJ)/patterns.o
$(BUILD)/test_frame: $(OBJ)/frame.o $(OBJ)/gamma.o $(OBJ)/patterns.o

$(BINS): $(BUILD)/%: $(OBJ)/%.o
	$(CC) $(CFLAGS) -o $@ $^ $(LDLIBS)

# One object per translation unit, so each gets its own header dependency file.
# Objects and their dependency files live in $(OBJ), and only those dependency
# files are read: a build folder left by an older Makefile holds .d files whose
# source and header prerequisites would otherwise reach the link.
vpath %.c $(SRC)
$(OBJ)/%.o: %.c | $(OBJ)
	$(CC) $(CFLAGS) -MMD -MP -c -o $@ $<

-include $(wildcard $(OBJ)/*.d)

$(OBJ):
	mkdir -p $@

clean:
	rm -rf $(BUILD)
