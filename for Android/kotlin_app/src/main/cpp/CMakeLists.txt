cmake_minimum_required(VERSION 3.22)
project(agent_qwen LANGUAGES C CXX)

include(ExternalProject)
include(FetchContent)
# Quantized CPU inference is unusably slow with Android's unoptimized Debug
# flags. Keep debug symbols and diagnostics, while compiling every native
# subdirectory (llama/ggml and this JNI bridge) with the optimized CPU kernels.
# No fast-math or CPU features beyond the portable ABI baseline are enabled.
add_compile_options(-O3)
set(AGENT_LLAMA_REVISION "7fe450e19305b828c199d602c23a8337aaa1f03b")
set(AGENT_LLAMA_ARCHIVE
    "https://codeload.github.com/ggml-org/llama.cpp/tar.gz/${AGENT_LLAMA_REVISION}"
    CACHE STRING "Pinned llama.cpp source archive or local copy of that archive")

set(AGENT_OPENCL_HEADERS_ARCHIVE
    "https://codeload.github.com/KhronosGroup/OpenCL-Headers/tar.gz/refs/tags/v2024.10.24"
    CACHE STRING "Pinned Khronos OpenCL-Headers archive or local copy of that archive")

# CPU libraries plus, on arm64, one library that can also use an Adreno GPU through the
# phone's own OpenCL driver (agent_qwen_opencl below). No server, subprocess, network or
# dynamically loaded backend is built into this APK.
set(CMAKE_POSITION_INDEPENDENT_CODE ON)
set(AGENT_LLAMA_OPTIONS
    BUILD_SHARED_LIBS LLAMA_BUILD_IS_DEV LLAMA_BUILD_COMMON LLAMA_BUILD_TOOLS LLAMA_BUILD_TESTS
    LLAMA_BUILD_EXAMPLES LLAMA_BUILD_SERVER MTMD_VIDEO LLAMA_OPENSSL LLAMA_SUBPROCESS
    GGML_BACKEND_DL GGML_NATIVE GGML_OPENMP GGML_BLAS GGML_LLAMAFILE GGML_CPU_REPACK
    GGML_CPU_KLEIDIAI GGML_VULKAN GGML_CUDA GGML_METAL GGML_SYCL
    GGML_SSE42 GGML_AVX GGML_AVX2 GGML_BMI2 GGML_FMA GGML_F16C GGML_AVX512)
set(AGENT_LLAMA_ARGUMENTS -DLLAMA_BUILD_MTMD=ON -DCMAKE_POSITION_INDEPENDENT_CODE=ON)
foreach(option IN LISTS AGENT_LLAMA_OPTIONS)
    set(${option} OFF CACHE BOOL "" FORCE)
    list(APPEND AGENT_LLAMA_ARGUMENTS "-D${option}=OFF")
endforeach()
set(LLAMA_BUILD_MTMD ON CACHE BOOL "" FORCE)
if(ANDROID_ABI STREQUAL "arm64-v8a")
    set(GGML_CPU_ARM_ARCH "armv8-a" CACHE STRING "" FORCE)
endif()

FetchContent_Declare(llama_cpp
    URL "${AGENT_LLAMA_ARCHIVE}"
    URL_HASH SHA256=a6861d549427f814dc591c439e08206f67ffaba0248344d421589abf18199e67
)
FetchContent_MakeAvailable(llama_cpp)

function(agent_qwen_library name)
    add_library(${name} SHARED local_model_jni.cpp)
    target_compile_features(${name} PRIVATE cxx_std_17)
    target_include_directories(${name} PRIVATE "${llama_cpp_SOURCE_DIR}/vendor")
    target_compile_definitions(${name} PRIVATE AGENT_LLAMA_REVISION="${AGENT_LLAMA_REVISION}")
    target_compile_options(${name} PRIVATE -Wall -Wextra -Werror=return-type)
    target_link_options(${name} PRIVATE "-Wl,-z,max-page-size=16384")
endfunction()

agent_qwen_library(agent_qwen)
target_link_libraries(agent_qwen PRIVATE llama mtmd log android)

# Packaged Rust core (cardinal-core-rust). Built as a static library for each shipped
# Android ABI and linked into libcardinal_core.so, which the Kotlin/Python runtime loads
# and calls at engine startup and for .cardinal-thread verification.
find_program(CARDINAL_CORE_CARGO NAMES cargo
    HINTS "$ENV{CARGO_HOME}/bin" "$ENV{HOME}/.cargo/bin")
if(NOT CARDINAL_CORE_CARGO)
    message(FATAL_ERROR "cargo is required to build the bundled cardinal-core Rust crate")
endif()
if(ANDROID_ABI STREQUAL "arm64-v8a")
    set(CARDINAL_CORE_RUST_TARGET "aarch64-linux-android")
elseif(ANDROID_ABI STREQUAL "x86_64")
    set(CARDINAL_CORE_RUST_TARGET "x86_64-linux-android")
else()
    message(FATAL_ERROR "cardinal-core does not support Android ABI ${ANDROID_ABI}")
endif()
set(CARDINAL_CORE_RUST_DIR "${CMAKE_CURRENT_SOURCE_DIR}/../../../../../cardinal-core-rust")
set(CARDINAL_CORE_MANIFEST "${CARDINAL_CORE_RUST_DIR}/Cargo.toml")
if(NOT EXISTS "${CARDINAL_CORE_MANIFEST}")
    message(FATAL_ERROR "cardinal-core Rust crate not found at ${CARDINAL_CORE_MANIFEST}")
endif()
set(CARDINAL_CORE_RUST_TARGET_DIR "${CMAKE_CURRENT_BINARY_DIR}/cardinal-rust-target")
set(CARDINAL_CORE_RUST_LIB
    "${CARDINAL_CORE_RUST_TARGET_DIR}/${CARDINAL_CORE_RUST_TARGET}/release/libcardinal_core.a")
file(GLOB_RECURSE CARDINAL_CORE_RUST_SOURCES CONFIGURE_DEPENDS
    "${CARDINAL_CORE_RUST_DIR}/src/*.rs")
list(APPEND CARDINAL_CORE_RUST_SOURCES
    "${CARDINAL_CORE_RUST_DIR}/Cargo.toml" "${CARDINAL_CORE_RUST_DIR}/Cargo.lock")
add_custom_command(
    OUTPUT "${CARDINAL_CORE_RUST_LIB}"
    COMMAND "${CMAKE_COMMAND}" -E env
        "CARGO_TARGET_DIR=${CARDINAL_CORE_RUST_TARGET_DIR}"
        "${CARDINAL_CORE_CARGO}" build --manifest-path "${CARDINAL_CORE_MANIFEST}"
        --locked --release --lib --target "${CARDINAL_CORE_RUST_TARGET}"
    DEPENDS ${CARDINAL_CORE_RUST_SOURCES}
    WORKING_DIRECTORY "${CARDINAL_CORE_RUST_DIR}"
    COMMENT "Building cardinal-core Rust runtime for ${CARDINAL_CORE_RUST_TARGET}"
    VERBATIM)
add_custom_target(cardinal_core_rust_build DEPENDS "${CARDINAL_CORE_RUST_LIB}")
add_library(cardinal_core_jni SHARED cardinal_core_jni.cpp)
target_compile_features(cardinal_core_jni PRIVATE cxx_std_17)
target_compile_options(cardinal_core_jni PRIVATE -Wall -Wextra -Werror=return-type)
target_link_options(cardinal_core_jni PRIVATE
    "-Wl,--gc-sections"
    "-Wl,--exclude-libs,ALL"
    "-Wl,-z,max-page-size=16384")
add_dependencies(cardinal_core_jni cardinal_core_rust_build)
# Rust's std staticlib uses unwinding for `catch_unwind`; link the NDK's static unwinder
# explicitly so the shared object has no unresolved `_Unwind_*` symbols at runtime.
if(ANDROID_ABI STREQUAL "arm64-v8a")
    set(CARDINAL_CORE_UNWIND_ARCH "aarch64")
else()
    set(CARDINAL_CORE_UNWIND_ARCH "x86_64")
endif()
execute_process(
    COMMAND "${CMAKE_CXX_COMPILER}" --print-resource-dir
    OUTPUT_VARIABLE CARDINAL_CORE_CLANG_RESOURCE_DIR
    OUTPUT_STRIP_TRAILING_WHITESPACE
    RESULT_VARIABLE CARDINAL_CORE_RESOURCE_RESULT)
set(CARDINAL_CORE_UNWIND_LIB
    "${CARDINAL_CORE_CLANG_RESOURCE_DIR}/lib/linux/${CARDINAL_CORE_UNWIND_ARCH}/libunwind.a")
if(NOT CARDINAL_CORE_RESOURCE_RESULT EQUAL 0 OR NOT EXISTS "${CARDINAL_CORE_UNWIND_LIB}")
    file(GLOB CARDINAL_CORE_UNWIND_CANDIDATES
        "${CMAKE_ANDROID_NDK}/toolchains/llvm/prebuilt/*/lib/clang/*/lib/linux/${CARDINAL_CORE_UNWIND_ARCH}/libunwind.a")
    list(SORT CARDINAL_CORE_UNWIND_CANDIDATES)
    list(LENGTH CARDINAL_CORE_UNWIND_CANDIDATES CARDINAL_CORE_UNWIND_COUNT)
    if(CARDINAL_CORE_UNWIND_COUNT GREATER 0)
        math(EXPR CARDINAL_CORE_UNWIND_LAST "${CARDINAL_CORE_UNWIND_COUNT} - 1")
        list(GET CARDINAL_CORE_UNWIND_CANDIDATES ${CARDINAL_CORE_UNWIND_LAST} CARDINAL_CORE_UNWIND_LIB)
    endif()
endif()
if(NOT EXISTS "${CARDINAL_CORE_UNWIND_LIB}")
    message(FATAL_ERROR "cardinal-core: NDK libunwind.a not found for ${ANDROID_ABI}")
endif()
target_link_libraries(cardinal_core_jni PRIVATE
    "${CARDINAL_CORE_RUST_LIB}" "${CARDINAL_CORE_UNWIND_LIB}" log)
target_link_options(cardinal_core_jni PRIVATE "-Wl,--no-undefined")
set_target_properties(cardinal_core_jni PROPERTIES OUTPUT_NAME cardinal_core)

if(ANDROID_ABI STREQUAL "arm64-v8a")
    # The same pinned source compiled for ARMv8.2 dot products and FP16 arithmetic
    # (ggml's android_armv8.2_2 feature set). Without them the 2B model evaluated
    # about 20 prompt tokens a second on a Snapdragon 888. LocalModelBridge loads
    # this library only when every CPU core reports asimddp and asimdhp.
    set(dotprod_dir "${CMAKE_CURRENT_BINARY_DIR}/llama-dotprod")
    set(dotprod_libraries
        "${dotprod_dir}/tools/mtmd/libmtmd.a"
        "${dotprod_dir}/src/libllama.a"
        "${dotprod_dir}/ggml/src/libggml.a"
        "${dotprod_dir}/ggml/src/libggml-cpu.a"
        "${dotprod_dir}/ggml/src/libggml-base.a"
        "${dotprod_dir}/vendor/hash/libvendor-hash.a")
    ExternalProject_Add(llama_dotprod
        SOURCE_DIR "${llama_cpp_SOURCE_DIR}"
        BINARY_DIR "${dotprod_dir}"
        CMAKE_ARGS
            "-DCMAKE_TOOLCHAIN_FILE=${CMAKE_TOOLCHAIN_FILE}"
            "-DANDROID_ABI=${ANDROID_ABI}"
            "-DANDROID_PLATFORM=${ANDROID_PLATFORM}"
            "-DCMAKE_BUILD_TYPE=${CMAKE_BUILD_TYPE}"
            "-DCMAKE_MAKE_PROGRAM=${CMAKE_MAKE_PROGRAM}"
            "-DCMAKE_PROJECT_INCLUDE=${CMAKE_CURRENT_SOURCE_DIR}/optimize.cmake"
            ${AGENT_LLAMA_ARGUMENTS}
            "-DGGML_CPU_ARM_ARCH=armv8.2-a+dotprod+fp16"
        BUILD_COMMAND "${CMAKE_COMMAND}" --build "${dotprod_dir}" --target mtmd
        INSTALL_COMMAND ""
        BUILD_BYPRODUCTS ${dotprod_libraries})

    agent_qwen_library(agent_qwen_dotprod)
    add_dependencies(agent_qwen_dotprod llama_dotprod)
    target_include_directories(agent_qwen_dotprod PRIVATE
        "${llama_cpp_SOURCE_DIR}/include" "${llama_cpp_SOURCE_DIR}/ggml/include"
        "${llama_cpp_SOURCE_DIR}/tools/mtmd")
    target_link_libraries(agent_qwen_dotprod PRIVATE
        -Wl,--start-group ${dotprod_libraries} -Wl,--end-group log android m)

    # The dot-product build plus ggml's OpenCL backend for Adreno GPUs. It links against
    # opencl_stub.c, so Android resolves libOpenCL.so to the phone's GPU driver when the
    # library loads; LocalModelBridge falls back to the CPU libraries when it cannot.
    # OpenCL 2.0 is the newest API that Adreno 6xx drivers export (no
    # clCreateBufferWithProperties or clGetKernelSubGroupInfo there).
    FetchContent_Declare(opencl_headers
        URL "${AGENT_OPENCL_HEADERS_ARCHIVE}"
        URL_HASH SHA256=159f2a550592bae49859fee83d372acd152328fdf95c0dcd8b9409f8fad5db93
    )
    FetchContent_GetProperties(opencl_headers)
    if(NOT opencl_headers_POPULATED)
        FetchContent_Populate(opencl_headers)  # headers only; its own CMake project is not needed
    endif()
    find_package(Python3 REQUIRED COMPONENTS Interpreter)  # ggml embeds its OpenCL kernels with Python

    set(opencl_stub_dir "${CMAKE_CURRENT_BINARY_DIR}/opencl-stub")
    add_library(OpenCL SHARED opencl_stub.c)
    # Outside the library directory Gradle packages; the phone supplies the real library.
    set_target_properties(OpenCL PROPERTIES LIBRARY_OUTPUT_DIRECTORY "${opencl_stub_dir}")

    set(opencl_dir "${CMAKE_CURRENT_BINARY_DIR}/llama-opencl")
    set(opencl_libraries
        "${opencl_dir}/tools/mtmd/libmtmd.a"
        "${opencl_dir}/src/libllama.a"
        "${opencl_dir}/ggml/src/libggml.a"
        "${opencl_dir}/ggml/src/libggml-cpu.a"
        "${opencl_dir}/ggml/src/ggml-opencl/libggml-opencl.a"
        "${opencl_dir}/ggml/src/libggml-base.a"
        "${opencl_dir}/vendor/hash/libvendor-hash.a")
    ExternalProject_Add(llama_opencl
        SOURCE_DIR "${llama_cpp_SOURCE_DIR}"
        BINARY_DIR "${opencl_dir}"
        DEPENDS OpenCL
        CMAKE_ARGS
            "-DCMAKE_TOOLCHAIN_FILE=${CMAKE_TOOLCHAIN_FILE}"
            "-DANDROID_ABI=${ANDROID_ABI}"
            "-DANDROID_PLATFORM=${ANDROID_PLATFORM}"
            "-DCMAKE_BUILD_TYPE=${CMAKE_BUILD_TYPE}"
            "-DCMAKE_MAKE_PROGRAM=${CMAKE_MAKE_PROGRAM}"
            "-DCMAKE_PROJECT_INCLUDE=${CMAKE_CURRENT_SOURCE_DIR}/optimize.cmake"
            ${AGENT_LLAMA_ARGUMENTS}
            "-DGGML_CPU_ARM_ARCH=armv8.2-a+dotprod+fp16"
            "-DGGML_OPENCL=ON"
            "-DGGML_OPENCL_EMBED_KERNELS=ON"
            "-DGGML_OPENCL_USE_ADRENO_KERNELS=ON"
            "-DGGML_OPENCL_TARGET_VERSION=200"
            "-DOpenCL_INCLUDE_DIR=${opencl_headers_SOURCE_DIR}"
            "-DOpenCL_LIBRARY=${opencl_stub_dir}/libOpenCL.so"
            "-DPython3_EXECUTABLE=${Python3_EXECUTABLE}"
        # The kernel sources are UTF-8; Python on a Chinese Windows would read them as GBK.
        BUILD_COMMAND "${CMAKE_COMMAND}" -E env PYTHONUTF8=1
            "${CMAKE_COMMAND}" --build "${opencl_dir}" --target mtmd
        INSTALL_COMMAND ""
        BUILD_BYPRODUCTS ${opencl_libraries})

    agent_qwen_library(agent_qwen_opencl)
    add_dependencies(agent_qwen_opencl llama_opencl)
    target_compile_definitions(agent_qwen_opencl PRIVATE AGENT_GPU_BACKEND=1)
    target_include_directories(agent_qwen_opencl PRIVATE
        "${llama_cpp_SOURCE_DIR}/include" "${llama_cpp_SOURCE_DIR}/ggml/include"
        "${llama_cpp_SOURCE_DIR}/tools/mtmd" "${opencl_headers_SOURCE_DIR}")
    target_link_libraries(agent_qwen_opencl PRIVATE
        -Wl,--start-group ${opencl_libraries} -Wl,--end-group OpenCL log android m)
else()
    # Gradle builds the same target list for every ABI; the APK excludes these copies.
    agent_qwen_library(agent_qwen_dotprod)
    target_link_libraries(agent_qwen_dotprod PRIVATE llama mtmd log android)
    agent_qwen_library(agent_qwen_opencl)
    target_link_libraries(agent_qwen_opencl PRIVATE llama mtmd log android)
endif()
