cmake_minimum_required(VERSION 3.21)
project(LumenGPU LANGUAGES CXX)
if(NOT WIN32)
  message(FATAL_ERROR "Native DXR renderer requires Windows SDK and Windows build tools.")
endif()
set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
find_program(DXC_EXECUTABLE NAMES dxc REQUIRED)
include(FetchContent)
FetchContent_Declare(imgui GIT_REPOSITORY https://github.com/ocornut/imgui.git GIT_TAG v1.90.9 GIT_SHALLOW TRUE)
FetchContent_MakeAvailable(imgui)
add_executable(LumenGPU native/main.cpp native/protocol.hpp
  ${imgui_SOURCE_DIR}/imgui.cpp ${imgui_SOURCE_DIR}/imgui_draw.cpp ${imgui_SOURCE_DIR}/imgui_tables.cpp ${imgui_SOURCE_DIR}/imgui_widgets.cpp
  ${imgui_SOURCE_DIR}/backends/imgui_impl_win32.cpp ${imgui_SOURCE_DIR}/backends/imgui_impl_dx12.cpp)
target_include_directories(LumenGPU PRIVATE ${imgui_SOURCE_DIR})
target_compile_definitions(LumenGPU PRIVATE UNICODE _UNICODE)
target_link_libraries(LumenGPU PRIVATE d3d12 dxgi winhttp user32 d3dcompiler dwmapi windowscodecs ole32)
if(MSVC)
  target_compile_options(LumenGPU PRIVATE /W4 /EHsc)
  set_property(TARGET LumenGPU PROPERTY MSVC_RUNTIME_LIBRARY "MultiThreaded$<$<CONFIG:Debug>:Debug>")
endif()
add_custom_command(OUTPUT "${CMAKE_CURRENT_BINARY_DIR}/trace.cso"
  COMMAND "${DXC_EXECUTABLE}" -T cs_6_5 -E main -O3 -Fo "${CMAKE_CURRENT_BINARY_DIR}/trace.cso" "${CMAKE_CURRENT_SOURCE_DIR}/native/trace.hlsl"
  DEPENDS native/trace.hlsl VERBATIM)
add_custom_command(OUTPUT "${CMAKE_CURRENT_BINARY_DIR}/resolve.cso"
 COMMAND "${DXC_EXECUTABLE}" -T cs_6_5 -E resolve -O3 -Fo "${CMAKE_CURRENT_BINARY_DIR}/resolve.cso" "${CMAKE_CURRENT_SOURCE_DIR}/native/trace.hlsl"
 DEPENDS native/trace.hlsl VERBATIM)
add_custom_command(OUTPUT "${CMAKE_CURRENT_BINARY_DIR}/wavelet.cso"
 COMMAND "${DXC_EXECUTABLE}" -T cs_6_5 -E wavelet -O3 -Fo "${CMAKE_CURRENT_BINARY_DIR}/wavelet.cso" "${CMAKE_CURRENT_SOURCE_DIR}/native/trace.hlsl"
 DEPENDS native/trace.hlsl VERBATIM)
add_custom_target(LumenShader ALL DEPENDS "${CMAKE_CURRENT_BINARY_DIR}/trace.cso" "${CMAKE_CURRENT_BINARY_DIR}/resolve.cso" "${CMAKE_CURRENT_BINARY_DIR}/wavelet.cso")
foreach(shader_entry estimateMotion interpolateFrame)
 add_custom_command(OUTPUT "${CMAKE_CURRENT_BINARY_DIR}/${shader_entry}.cso"
  COMMAND "${DXC_EXECUTABLE}" -T cs_6_5 -E "${shader_entry}" -O3 -Fo "${CMAKE_CURRENT_BINARY_DIR}/${shader_entry}.cso" "${CMAKE_CURRENT_SOURCE_DIR}/native/framegen.hlsl"
  DEPENDS native/framegen.hlsl VERBATIM)
endforeach()
add_custom_target(LumenFrameGen ALL DEPENDS "${CMAKE_CURRENT_BINARY_DIR}/estimateMotion.cso" "${CMAKE_CURRENT_BINARY_DIR}/interpolateFrame.cso")
add_dependencies(LumenGPU LumenShader LumenFrameGen)
add_custom_command(TARGET LumenGPU POST_BUILD
 COMMAND ${CMAKE_COMMAND} -E copy_if_different "${CMAKE_CURRENT_BINARY_DIR}/estimateMotion.cso" "$<TARGET_FILE_DIR:LumenGPU>/estimateMotion.cso"
 COMMAND ${CMAKE_COMMAND} -E copy_if_different "${CMAKE_CURRENT_BINARY_DIR}/interpolateFrame.cso" "$<TARGET_FILE_DIR:LumenGPU>/interpolateFrame.cso")
add_custom_command(TARGET LumenGPU POST_BUILD COMMAND ${CMAKE_COMMAND} -E copy_if_different "${CMAKE_CURRENT_BINARY_DIR}/trace.cso" "$<TARGET_FILE_DIR:LumenGPU>/trace.cso" COMMAND ${CMAKE_COMMAND} -E copy_if_different "${CMAKE_CURRENT_BINARY_DIR}/resolve.cso" "$<TARGET_FILE_DIR:LumenGPU>/resolve.cso" COMMAND ${CMAKE_COMMAND} -E copy_if_different "${CMAKE_CURRENT_BINARY_DIR}/wavelet.cso" "$<TARGET_FILE_DIR:LumenGPU>/wavelet.cso")

add_executable(LumenProtocolTest tests/protocol_test.cpp)
if(MSVC)
 target_compile_options(LumenProtocolTest PRIVATE /UNDEBUG)
endif()
add_custom_command(TARGET LumenProtocolTest POST_BUILD COMMAND "$<TARGET_FILE:LumenProtocolTest>" "${CMAKE_CURRENT_SOURCE_DIR}/tests/protocol_fixture.bin" VERBATIM)

# Static Google Draco dependency for the isolated mesh decoder (no Python).
set(BUILD_SHARED_LIBS OFF CACHE BOOL "" FORCE)
set(DRACO_TESTS OFF CACHE BOOL "" FORCE)
set(DRACO_INSTALL OFF CACHE BOOL "" FORCE)
set(DRACO_TRANSCODER_SUPPORTED OFF CACHE BOOL "" FORCE)
FetchContent_Declare(draco GIT_REPOSITORY https://github.com/google/draco.git GIT_TAG 1.5.7 GIT_SHALLOW TRUE GIT_SUBMODULES "")
FetchContent_MakeAvailable(draco)
add_executable(LumenDraco native/draco_decode.cpp)
target_include_directories(LumenDraco PRIVATE "${draco_SOURCE_DIR}/src" "${CMAKE_BINARY_DIR}")
target_link_libraries(LumenDraco PRIVATE draco::draco)
add_custom_command(TARGET LumenDraco POST_BUILD COMMAND "$<TARGET_FILE:LumenDraco>" --self-test VERBATIM)

# Cooperative graphics capture experiment, no injection or game attachment.
add_executable(LumenCaptureLab native/capture_lab_demo.cpp)
target_link_libraries(LumenCaptureLab PRIVATE d3d11 dxgi d3dcompiler user32)
add_executable(LumenCaptureLabTest tests/capture_lab_test.cpp)
if(MSVC)
 target_compile_options(LumenCaptureLabTest PRIVATE /UNDEBUG)
endif()
add_custom_command(TARGET LumenCaptureLabTest POST_BUILD COMMAND "$<TARGET_FILE:LumenCaptureLabTest>" VERBATIM)

add_executable(LumenUniversal native/universal_launcher.cpp)
target_link_libraries(LumenUniversal PRIVATE user32 gdi32)
FetchContent_Declare(vulkan_headers GIT_REPOSITORY https://github.com/KhronosGroup/Vulkan-Headers.git GIT_TAG v1.3.290 GIT_SHALLOW TRUE)
FetchContent_MakeAvailable(vulkan_headers)
add_executable(LumenVulkanLab native/vulkan_lab.cpp)
target_include_directories(LumenVulkanLab PRIVATE "${vulkan_headers_SOURCE_DIR}/include")
target_link_libraries(LumenVulkanLab PRIVATE user32)
