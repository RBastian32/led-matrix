cmake_minimum_required(VERSION 3.13)

set(PICO_PLATFORM rp2350)
# Add the bundled boards to any caller-supplied PICO_BOARD_HEADER_DIRS. The SDK
# reads the environment variable over the CMake one, so extend both.
set(MATRIX_FW_BOARDS_DIR ${CMAKE_CURRENT_LIST_DIR}/boards)
if (DEFINED ENV{PICO_BOARD_HEADER_DIRS})
    set(ENV{PICO_BOARD_HEADER_DIRS} "$ENV{PICO_BOARD_HEADER_DIRS};${MATRIX_FW_BOARDS_DIR}")
endif()
list(APPEND PICO_BOARD_HEADER_DIRS ${MATRIX_FW_BOARDS_DIR})
list(REMOVE_DUPLICATES PICO_BOARD_HEADER_DIRS)
set(PICO_BOARD school_rp2350b CACHE STRING "Board type")

include(pico_sdk_import.cmake)

project(matrix_fw C CXX ASM)
set(CMAKE_C_STANDARD 11)

pico_sdk_init()

set(MATRIX_FW_SOURCES
    src/main.c
    src/hub75.c
    src/brightness.c
    src/frame.c
    src/gamma.c
    src/patterns.c
    src/crc16.c
    src/protocol.c
    src/hostlink.c
    src/fallback.c
    src/font5x7.c)
add_executable(matrix_fw ${MATRIX_FW_SOURCES})
pico_generate_pio_header(matrix_fw ${CMAKE_CURRENT_LIST_DIR}/src/hub75.pio)
# SDK sources compile into this target too, so set the strict warnings on our
# source files only.
set_source_files_properties(${MATRIX_FW_SOURCES} PROPERTIES
    COMPILE_OPTIONS "-Wall;-Wextra;-Werror")
target_link_libraries(matrix_fw pico_stdlib pico_multicore hardware_pio
    hardware_adc hardware_watchdog)

pico_enable_stdio_usb(matrix_fw 1)
# Never block on USB output, instead of up to the SDK default of 500 ms: a
# blocked write would hold the core0 loop, which reads USB, shows FRAMEs and
# feeds the 1 s watchdog. This covers SDK stdio output only: main.c writes its
# replies and debug text straight to the USB FIFO, and keeps the rest queued.
target_compile_definitions(matrix_fw PRIVATE PICO_STDIO_USB_STDOUT_TIMEOUT_US=0)
# Our own USB product name, so matrixd can tell the board from the Debug Probe,
# which shares the Raspberry Pi VID 0x2E8A.
target_compile_definitions(matrix_fw PRIVATE USBD_PRODUCT="matrix_fw")
pico_enable_stdio_uart(matrix_fw 0)

pico_add_extra_outputs(matrix_fw)
