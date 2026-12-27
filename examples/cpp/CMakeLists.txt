cmake_minimum_required(VERSION 3.22)
project(basinledger_coupled LANGUAGES CXX)
if(NOT CMAKE_BUILD_TYPE AND NOT CMAKE_CONFIGURATION_TYPES)
  set(CMAKE_BUILD_TYPE Release)
endif()

# swatplus-bmi's C++ library: from a checkout, or an installed copy (cmake --install)
set(SWATPLUS_BMI "" CACHE PATH "a checkout of swatplus-bmi, whose cpp/ is built here")
if(SWATPLUS_BMI)
  add_subdirectory(${SWATPLUS_BMI}/cpp swatplus-bmi)
else()
  find_package(swatplusbmi REQUIRED)
endif()

add_executable(coupled coupled.cxx)
target_compile_features(coupled PRIVATE cxx_std_17)
# a * b + c rounded twice, as Python does it, so that the results can be compared to the bit
target_compile_options(coupled PRIVATE -Wall -Wextra -ffp-contract=off)
target_link_libraries(coupled PRIVATE swatplusbmi::swatplusbmi ${CMAKE_DL_LIBS})
