# For more information about build system see
# https://docs.espressif.com/projects/esp-idf/en/latest/api-guides/build-system.html
# The following five lines of boilerplate have to be in your project's
# CMakeLists in this exact order for cmake to work correctly
cmake_minimum_required(VERSION 3.5)

include($ENV{IDF_PATH}/tools/cmake/project.cmake)
# set(PROJECT_VER "0.0.0")
project(ayab-esp32)

# Fetch external webapp and RA4M1 firmware release assets into a cached
# top-level directory (like managed_components/), then assemble the LittleFS
# image input fresh inside the build directory on every build.
set(EXTERNAL_ARTIFACTS_CONFIG "${PROJECT_DIR}/external-artifacts.json")
set(EXTERNAL_ARTIFACTS_DIR "${PROJECT_DIR}/external_artifacts")
set(EXTERNAL_ARTIFACTS_DATA_DIR "${EXTERNAL_ARTIFACTS_DIR}/data")
set(EXTERNAL_ARTIFACTS_STAMP "${EXTERNAL_ARTIFACTS_DIR}/stamp.json")
set(LOCAL_DATA_DIR "${PROJECT_DIR}/data")
set(LITTLEFS_DATA_DIR "${CMAKE_BINARY_DIR}/littlefs_data")
add_custom_target(
    fetch_release_assets
    ALL
    COMMAND
        "${PYTHON}" "${PROJECT_DIR}/scripts/fetch_releases.py"
        --config "${EXTERNAL_ARTIFACTS_CONFIG}"
        --data-dir "${EXTERNAL_ARTIFACTS_DATA_DIR}"
        --stamp "${EXTERNAL_ARTIFACTS_STAMP}"
    COMMAND
        "${CMAKE_COMMAND}" -E rm -rf "${LITTLEFS_DATA_DIR}"
    COMMAND
        "${CMAKE_COMMAND}" -E copy_directory
        "${EXTERNAL_ARTIFACTS_DATA_DIR}"
        "${LITTLEFS_DATA_DIR}"
    COMMAND
        "${CMAKE_COMMAND}" -E copy_directory
        "${LOCAL_DATA_DIR}"
        "${LITTLEFS_DATA_DIR}"
    COMMENT "Fetching release assets and assembling LittleFS data"
    VERBATIM
)

# Create littlefs partition image
set(LITTLEFS_PARTITION_NAME "littlefs")
littlefs_create_partition_image(
    "${LITTLEFS_PARTITION_NAME}"
    "${LITTLEFS_DATA_DIR}"
    FLASH_IN_PROJECT
)
add_dependencies(littlefs_${LITTLEFS_PARTITION_NAME}_bin fetch_release_assets)

# Build the complete flash image
set(FLASH_BIN "${CMAKE_BINARY_DIR}/${PROJECT_NAME}_flash.bin")
add_custom_target(
    create_flash_image
    ALL
    COMMAND
        cd "${CMAKE_BINARY_DIR}" && esptool.py --chip "${CONFIG_IDF_TARGET}" merge_bin --output "${FLASH_BIN}" @flash_args
    COMMENT "Generating flash binary (${FLASH_BIN})"
    VERBATIM
)
# Add target dependencies for create_flash_image
add_dependencies(create_flash_image app)
add_dependencies(create_flash_image bootloader)
add_dependencies(create_flash_image partition-table)
add_dependencies(create_flash_image blank_ota_data)
add_dependencies(create_flash_image littlefs_${LITTLEFS_PARTITION_NAME}_bin)