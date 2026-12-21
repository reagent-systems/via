/* Lark v0.2: the brain's ESP32-S3R8 (U2). The voice front end (ESP-SR) is not written yet; this is
 * the configuration every later firmware of the S3 starts from: its PSRAM with the ECC on, which
 * lark_s3_psram.h holds a build to. */
#include "esp_log.h"
#include "esp_psram.h"

#include "lark_s3_psram.h"

static const char *TAG = "lark_s3";

void app_main(void)
{
    if (!esp_psram_is_initialized()) {
        ESP_LOGE(TAG, "PSRAM not initialised");
        return;
    }
    ESP_LOGI(TAG, "PSRAM %u bytes with ECC (8 MB less 1/16 is %lu)", (unsigned)esp_psram_get_size(),
             lark_s3_psram_usable(LARK_S3_PSRAM_BYTES));
}
