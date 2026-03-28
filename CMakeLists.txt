cmake_minimum_required(VERSION 3.16)
project(PolymarketDetector)

set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)

if(CMAKE_BUILD_TYPE STREQUAL "Release")
    add_compile_options(-O3 -march=native -flto)
endif()

add_executable(detector 
    cpp/main.cpp
)

target_include_directories(detector PRIVATE ${CMAKE_SOURCE_DIR})
