cmake_minimum_required(VERSION 3.20)
# The version names the release that this tree plays as, and goes out as `id name`.
project(chess_engine VERSION 8.1 LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)
set(CMAKE_EXPORT_COMPILE_COMMANDS ON)

if(NOT CMAKE_BUILD_TYPE AND NOT CMAKE_CONFIGURATION_TYPES)
  set(CMAKE_BUILD_TYPE Release CACHE STRING "Build type" FORCE)
endif()

option(CE_BUILD_TESTS "Build the GoogleTest suite" ON)
# x86-64-v3 has POPCNT, BMI2 and AVX2: Intel since 2013 (Haswell), AMD since 2015 (Excavator).
if(CMAKE_SYSTEM_PROCESSOR MATCHES "^(x86_64|AMD64|amd64)$")
  set(CE_DEFAULT_ARCH x86-64-v3)
endif()
set(CE_ARCH "${CE_DEFAULT_ARCH}" CACHE STRING
    "CPU to build for, as in -march (native, x86-64, ...); empty for the compiler's default")
option(CE_SANITIZE "Build with AddressSanitizer and UndefinedBehaviorSanitizer" OFF)
option(CE_TSAN "Build with ThreadSanitizer (cannot be combined with CE_SANITIZE)" OFF)
if(CE_SANITIZE AND CE_TSAN)
  message(FATAL_ERROR "CE_SANITIZE and CE_TSAN are mutually exclusive")
endif()

add_library(ce_warnings INTERFACE)
if(MSVC)
  # The geometry tables are built at compile time; raise MSVC's constexpr step budget.
  target_compile_options(ce_warnings INTERFACE /W4 /permissive- /EHsc /utf-8 /constexpr:steps10000000)
  if(CE_ARCH STREQUAL "x86-64-v3")
    target_compile_options(ce_warnings INTERFACE /arch:AVX2)  # MSVC's name for the same level
  endif()
else()
  target_compile_options(ce_warnings INTERFACE -Wall -Wextra -Wpedantic -Wshadow -Wconversion
                                               -Wno-sign-conversion)
  if(CE_ARCH)
    target_compile_options(ce_warnings INTERFACE -march=${CE_ARCH})
  endif()
  if(CE_SANITIZE)
    target_compile_options(ce_warnings INTERFACE -fsanitize=address,undefined -fno-omit-frame-pointer)
    target_link_options(ce_warnings INTERFACE -fsanitize=address,undefined)
  endif()
  if(CE_TSAN)
    target_compile_options(ce_warnings INTERFACE -fsanitize=thread -fno-omit-frame-pointer)
    target_link_options(ce_warnings INTERFACE -fsanitize=thread)
  endif()
endif()

include(CheckIPOSupported)
check_ipo_supported(RESULT CE_IPO_SUPPORTED OUTPUT CE_IPO_ERROR LANGUAGES CXX)

find_package(Threads REQUIRED)

# The default evaluation: its file as a C++ array, because no standard way to embed one exists yet.
set(CE_NETWORK ${CMAKE_CURRENT_SOURCE_DIR}/networks/first/first.nnue)
set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS ${CE_NETWORK})
file(READ ${CE_NETWORK} CE_NETWORK_BYTES HEX)
string(REPEAT "." 64 CE_LINE)
string(REGEX REPLACE "(${CE_LINE})" "\\1\n" CE_NETWORK_BYTES "${CE_NETWORK_BYTES}")
string(REGEX REPLACE "([0-9a-f][0-9a-f])" "0x\\1," CE_NETWORK_BYTES "${CE_NETWORK_BYTES}")
file(CONFIGURE OUTPUT ${CMAKE_CURRENT_BINARY_DIR}/built_in_network.cpp @ONLY CONTENT [[
#include <cstdint>
#include <span>

namespace ce::nnue
{
static constexpr std::uint8_t BYTES[] = {@CE_NETWORK_BYTES@};
extern const std::span<const std::uint8_t> BUILT_IN_FILE;
constinit const std::span<const std::uint8_t> BUILT_IN_FILE{BYTES};
}  // namespace ce::nnue
]])

add_library(chess_core STATIC
  ${CMAKE_CURRENT_BINARY_DIR}/built_in_network.cpp
  src/types.cpp
  src/text.cpp
  src/magic.cpp
  src/move.cpp
  src/position.cpp
  src/movegen.cpp
  src/perft.cpp
  src/eval/classical.cpp
  src/eval/nnue_network.cpp
  src/eval/nnue.cpp
  src/search/common.cpp
  src/search/time_manager.cpp
  src/search/tt.cpp
  src/search/ordering.cpp
  src/search/searcher.cpp
  src/uci/engine.cpp
  src/datagen/selfplay.cpp
)
target_include_directories(chess_core PUBLIC ${CMAKE_CURRENT_SOURCE_DIR}/src)
target_compile_definitions(chess_core PRIVATE CE_VERSION="${PROJECT_VERSION}")
target_link_libraries(chess_core PUBLIC ce_warnings Threads::Threads)
if(CE_IPO_SUPPORTED AND NOT CE_SANITIZE AND NOT CE_TSAN)
  set_property(TARGET chess_core PROPERTY INTERPROCEDURAL_OPTIMIZATION_RELEASE ON)
endif()

add_executable(chess-engine src/main.cpp)
target_link_libraries(chess-engine PRIVATE chess_core)
if(CE_IPO_SUPPORTED AND NOT CE_SANITIZE AND NOT CE_TSAN)
  set_property(TARGET chess-engine PROPERTY INTERPROCEDURAL_OPTIMIZATION_RELEASE ON)
endif()
# The same place whatever the generator, so scripts can find it.
set_target_properties(chess-engine PROPERTIES
  RUNTIME_OUTPUT_DIRECTORY ${CMAKE_BINARY_DIR}/bin
  RUNTIME_OUTPUT_DIRECTORY_RELEASE ${CMAKE_BINARY_DIR}/bin
  RUNTIME_OUTPUT_DIRECTORY_DEBUG ${CMAKE_BINARY_DIR}/bin
  RUNTIME_OUTPUT_DIRECTORY_RELWITHDEBINFO ${CMAKE_BINARY_DIR}/bin)

# Self-play training data. Its name must not start with chess-engine: tools/engines.py collects those.
add_executable(datagen src/datagen/main.cpp)
target_link_libraries(datagen PRIVATE chess_core)
if(CE_IPO_SUPPORTED AND NOT CE_SANITIZE AND NOT CE_TSAN)
  set_property(TARGET datagen PROPERTY INTERPROCEDURAL_OPTIMIZATION_RELEASE ON)
endif()
get_target_property(CE_BIN_DIR chess-engine RUNTIME_OUTPUT_DIRECTORY)
set_target_properties(datagen PROPERTIES
  RUNTIME_OUTPUT_DIRECTORY ${CE_BIN_DIR}
  RUNTIME_OUTPUT_DIRECTORY_RELEASE ${CE_BIN_DIR}
  RUNTIME_OUTPUT_DIRECTORY_DEBUG ${CE_BIN_DIR}
  RUNTIME_OUTPUT_DIRECTORY_RELWITHDEBINFO ${CE_BIN_DIR})

if(CE_BUILD_TESTS)
  include(FetchContent)
  FetchContent_Declare(
    googletest
    URL https://github.com/google/googletest/archive/refs/tags/v1.17.0.tar.gz
    DOWNLOAD_EXTRACT_TIMESTAMP TRUE
  )
  # Keep MSVC's runtime library consistent with the rest of the build.
  set(gtest_force_shared_crt ON CACHE BOOL "" FORCE)
  set(INSTALL_GTEST OFF CACHE BOOL "" FORCE)
  FetchContent_MakeAvailable(googletest)

  enable_testing()
  add_executable(chess_core_tests
    tests/test_bitboard.cpp
    tests/test_position.cpp
    tests/test_perft.cpp
    tests/test_eval.cpp
    tests/test_nnue.cpp
    tests/test_search.cpp
    tests/test_uci.cpp
    tests/test_datagen.cpp
  )
  target_link_libraries(chess_core_tests PRIVATE chess_core GTest::gtest_main)
  target_compile_definitions(chess_core_tests PRIVATE
    CE_DATA_DIR="${CMAKE_CURRENT_SOURCE_DIR}/data")
  # Clang can only link the core's LTO objects into a target that uses LTO itself.
  if(CE_IPO_SUPPORTED AND NOT CE_SANITIZE AND NOT CE_TSAN)
    set_property(TARGET chess_core_tests PROPERTY INTERPROCEDURAL_OPTIMIZATION_RELEASE ON)
  endif()
  include(GoogleTest)
  gtest_discover_tests(chess_core_tests DISCOVERY_TIMEOUT 60)
endif()
