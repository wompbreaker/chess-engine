cmake_minimum_required(VERSION 3.20)
project(chess_engine_cpp LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)
set(CMAKE_EXPORT_COMPILE_COMMANDS ON)

if(NOT CMAKE_BUILD_TYPE AND NOT CMAKE_CONFIGURATION_TYPES)
  set(CMAKE_BUILD_TYPE Release CACHE STRING "Build type" FORCE)
endif()

option(CE_BUILD_TESTS "Build the GoogleTest suite" ON)
option(CE_NATIVE "Optimise for the build machine's CPU (-march=native)" OFF)
option(CE_SANITIZE "Build with AddressSanitizer and UndefinedBehaviorSanitizer" OFF)
option(CE_TSAN "Build with ThreadSanitizer (cannot be combined with CE_SANITIZE)" OFF)
if(CE_SANITIZE AND CE_TSAN)
  message(FATAL_ERROR "CE_SANITIZE and CE_TSAN are mutually exclusive")
endif()

# Every engine version is built from the same sources; only the traits differ.
set(CE_VERSIONS v3.5 v4 v5 v6 v7 v8 v8.1)

add_library(ce_warnings INTERFACE)
if(MSVC)
  # The geometry tables are built at compile time; raise MSVC's constexpr step budget.
  target_compile_options(ce_warnings INTERFACE /W4 /permissive- /EHsc /utf-8 /constexpr:steps10000000)
else()
  target_compile_options(ce_warnings INTERFACE -Wall -Wextra -Wpedantic -Wshadow -Wconversion
                                               -Wno-sign-conversion)
  if(CE_NATIVE)
    target_compile_options(ce_warnings INTERFACE -march=native)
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

add_library(chess_core STATIC
  core/pyutil.cpp
  core/position.cpp
  core/movegen.cpp
  core/perft.cpp
  core/eval/classical.cpp
  core/search/time_manager.cpp
  core/search/tt.cpp
  core/search/ordering.cpp
  core/search/searcher.cpp
  core/uci/engine.cpp
)
target_include_directories(chess_core PUBLIC ${CMAKE_CURRENT_SOURCE_DIR})
target_link_libraries(chess_core PUBLIC ce_warnings Threads::Threads)
if(CE_IPO_SUPPORTED AND NOT CE_SANITIZE AND NOT CE_TSAN)
  set_property(TARGET chess_core PROPERTY INTERPROCEDURAL_OPTIMIZATION_RELEASE ON)
endif()

foreach(version IN LISTS CE_VERSIONS)
  set(target chess-engine-${version})
  add_executable(${target} app/main.cpp)
  target_compile_definitions(${target} PRIVATE CE_VERSION_TAG="${version}")
  target_link_libraries(${target} PRIVATE chess_core)
  if(CE_IPO_SUPPORTED AND NOT CE_SANITIZE AND NOT CE_TSAN)
    set_property(TARGET ${target} PROPERTY INTERPROCEDURAL_OPTIMIZATION_RELEASE ON)
  endif()
  # Put every binary in one directory, whatever the generator, so scripts can find them.
  set_target_properties(${target} PROPERTIES
    RUNTIME_OUTPUT_DIRECTORY ${CMAKE_BINARY_DIR}/bin
    RUNTIME_OUTPUT_DIRECTORY_RELEASE ${CMAKE_BINARY_DIR}/bin
    RUNTIME_OUTPUT_DIRECTORY_DEBUG ${CMAKE_BINARY_DIR}/bin
    RUNTIME_OUTPUT_DIRECTORY_RELWITHDEBINFO ${CMAKE_BINARY_DIR}/bin)
endforeach()

add_custom_target(engines)
foreach(version IN LISTS CE_VERSIONS)
  add_dependencies(engines chess-engine-${version})
endforeach()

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
    tests/test_search.cpp
    tests/test_uci.cpp
  )
  target_link_libraries(chess_core_tests PRIVATE chess_core GTest::gtest_main)
  target_compile_definitions(chess_core_tests PRIVATE
    CE_DATA_DIR="${CMAKE_CURRENT_SOURCE_DIR}/../data")
  include(GoogleTest)
  gtest_discover_tests(chess_core_tests DISCOVERY_TIMEOUT 60)
endif()
