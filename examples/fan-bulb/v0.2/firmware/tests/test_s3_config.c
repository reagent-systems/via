/* Host test for the S3's PSRAM configuration: make -C firmware test
 *
 * The Makefile writes build/s3/sdkconfig.h from s3/sdkconfig.defaults, each `CONFIG_X=y` as
 * `#define CONFIG_X 1`, as ESP-IDF writes it, and compiles this file against it: lark_s3_psram.h
 * stops the compile unless the octal PSRAM and its ECC are on. It then writes the same header from
 * the defaults without the ECC line and checks that the compile stops (test-s3-noecc). */
#include <stdio.h>

#include "lark_s3_psram.h"

static int failures;

#define CHECK(cond)                                                    \
    do {                                                               \
        if (!(cond)) {                                                 \
            printf("FAIL %s:%d: %s\n", __FILE__, __LINE__, #cond);     \
            failures++;                                                \
        }                                                              \
    } while (0)

int main(void)
{
    CHECK(CONFIG_SPIRAM == 1);
    CHECK(CONFIG_SPIRAM_MODE_OCT == 1);
    CHECK(CONFIG_SPIRAM_ECC_ENABLE == 1);
    /* 8 MB less 1/16: 7.5 MB, 7864320 bytes. */
    CHECK(lark_s3_psram_usable(LARK_S3_PSRAM_BYTES) == 7864320ul);
    if (failures) {
        printf("test_s3_config: %d failed\n", failures);
        return 1;
    }
    printf("test_s3_config: all passed\n");
    return 0;
}
