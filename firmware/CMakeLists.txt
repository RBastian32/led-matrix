cmake_minimum_required(VERSION 3.13)

set(PICO_PLATFORM rp2350)
# Add the bundled boards to any caller-supplied -DPICO_BOARD_HEADER_DIRS.
list(APPEND PICO_BOARD_HEADER_DIRS ${CMAKE_CURRENT_LIST_DIR}/boards)
list(REMOVE_DUPLICATES PICO_BOARD_HEADER_DIRS)
set(PICO_BOARD school_rp2350b CACHE STRING "Board type")

include(pico_sdk_import.cmake)

project(matrix_fw C CXX ASM)
set(CMAKE_C_STANDARD 11)

pico_sdk_init()

set(MATRIX_FW_SOURCES src/main.c)
add_executable(matrix_fw ${MATRIX_FW_SOURCES})
# SDK sources compile into this target too, so set the strict warnings on our
# source files only.
set_source_files_properties(${MATRIX_FW_SOURCES} PROPERTIES
    COMPILE_OPTIONS "-Wall;-Wextra;-Werror")
target_link_libraries(matrix_fw pico_stdlib)

pico_enable_stdio_usb(matrix_fw 1)
pico_enable_stdio_uart(matrix_fw 0)

pico_add_extra_outputs(matrix_fw)
