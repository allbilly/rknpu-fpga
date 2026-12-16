cmake_minimum_required(VERSION 3.16)
project(freerknpu VERSION 0.2.1 LANGUAGES C)
include(GNUInstallDirs)
include(CMakePackageConfigHelpers)

# The ABI header is owned by the FreeRKNPU checkout so the ABI cannot drift.
set(FREERKNPU_HEADER "${CMAKE_CURRENT_SOURCE_DIR}/../../../freerknpu/include/freerknpu.h"
    CACHE FILEPATH "freerknpu.h used to build and install the package")
if(NOT EXISTS "${FREERKNPU_HEADER}")
    message(FATAL_ERROR "Set -DFREERKNPU_HEADER=<freerknpu/include/freerknpu.h>")
endif()

get_filename_component(FREERKNPU_HEADER_DIR "${FREERKNPU_HEADER}" DIRECTORY)
add_library(freerknpu SHARED provider.c)
add_library(freerknpu::freerknpu ALIAS freerknpu)
set_target_properties(freerknpu PROPERTIES
    POSITION_INDEPENDENT_CODE ON
    VERSION ${PROJECT_VERSION}
    SOVERSION 0)
target_include_directories(freerknpu
    PUBLIC $<BUILD_INTERFACE:${CMAKE_CURRENT_SOURCE_DIR}>
           $<BUILD_INTERFACE:${FREERKNPU_HEADER_DIR}>
           $<INSTALL_INTERFACE:${CMAKE_INSTALL_INCLUDEDIR}>)
target_link_libraries(freerknpu PRIVATE pthread)

add_executable(test-matmul test_client.c)
target_link_libraries(test-matmul PRIVATE freerknpu)

set(pkg ${CMAKE_INSTALL_LIBDIR}/cmake/freerknpu)
install(TARGETS freerknpu test-matmul EXPORT freerknpuTargets
        RUNTIME DESTINATION ${CMAKE_INSTALL_BINDIR}
        LIBRARY DESTINATION ${CMAKE_INSTALL_LIBDIR}
        ARCHIVE DESTINATION ${CMAKE_INSTALL_LIBDIR})
install(FILES "${FREERKNPU_HEADER}" DESTINATION ${CMAKE_INSTALL_INCLUDEDIR})
install(EXPORT freerknpuTargets NAMESPACE freerknpu:: DESTINATION ${pkg})
configure_package_config_file(cmake/freerknpuConfig.cmake.in
    freerknpuConfig.cmake INSTALL_DESTINATION ${pkg})
write_basic_package_version_file(
    ${CMAKE_CURRENT_BINARY_DIR}/freerknpuConfigVersion.cmake
    VERSION ${PROJECT_VERSION}
    COMPATIBILITY ExactVersion)
install(FILES
    ${CMAKE_CURRENT_BINARY_DIR}/freerknpuConfig.cmake
    ${CMAKE_CURRENT_BINARY_DIR}/freerknpuConfigVersion.cmake
    DESTINATION ${pkg})
