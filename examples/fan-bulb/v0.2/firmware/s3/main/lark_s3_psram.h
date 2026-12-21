/* Lark v0.2: what the brain's ESP32-S3R8 (U2) asks of its PSRAM's configuration.
 *
 * Espressif rates the ESP32-S3R8 to a 65 C ambient, and to 85 C when the PSRAM ECC function is
 * enabled, with the PSRAM's usable size reduced by 1/16 (ESP32-S3 datasheet v2.2, Table 1-1, note
 * 3, page 13). The bulb's boards are held to 85 C (brain/ratings.json, `ambient`), and the brain's
 * facts take note 3's 85 C (library/facts/espressif-esp32-s3r8.json). ESP-IDF turns the ECC on
 * with CONFIG_SPIRAM_ECC_ENABLE, which it offers only with CONFIG_SPIRAM and
 * CONFIG_SPIRAM_MODE_OCT and leaves disabled by default (ESP-IDF v6.1.1, Configuration Options
 * Reference). A build of the S3's firmware without the 3 stops here.
 *
 * The host test (tests/test_s3_config.c) includes this header with a sdkconfig.h made from
 * s3/sdkconfig.defaults, and checks that one made without the ECC line does not compile.
 */
#ifndef LARK_S3_PSRAM_H
#define LARK_S3_PSRAM_H

#include "sdkconfig.h"

#if !defined(CONFIG_SPIRAM) || !defined(CONFIG_SPIRAM_MODE_OCT)
#error "Lark: U2's octal PSRAM is not configured (CONFIG_SPIRAM, CONFIG_SPIRAM_MODE_OCT)"
#endif
#if !defined(CONFIG_SPIRAM_ECC_ENABLE)
#error "Lark: CONFIG_SPIRAM_ECC_ENABLE is off: the ESP32-S3R8 then holds a 65 C ambient, not the bulb's 85 C (datasheet v2.2, Table 1-1, note 3)"
#endif

/* The S3R8's in-package PSRAM, 8 MB of octal SPI (datasheet v2.2, Table 1-1). */
#define LARK_S3_PSRAM_BYTES (8ul * 1024ul * 1024ul)

/* The PSRAM left to the firmware with the ECC on: 1/16 of the whole is kept for the code
 * (datasheet v2.2, Table 1-1, note 3; ESP-IDF's CONFIG_SPIRAM_ECC_ENABLE). */
static inline unsigned long lark_s3_psram_usable(unsigned long total)
{
    return total - total / 16ul;
}

#endif
