/* The modem's radio time: what keeps the nRF9151 (U3) cool.
 *
 * Nordic gives the module 85 C at its hottest component and 25.5 C/W to the air (nRF9151 Hardware
 * Design Guidelines, table 6, page 38). Transmitting without a pause at a hot, mismatched antenna it
 * takes 435 mA (table 12, page 73), more than it may turn to heat at 50 C for good. So the ESP32
 * counts the time the modem holds a radio connection (its +CSCON line says when) and lets it have 1 ms
 * in RADIO_SHARE over the long run. sim/mdm_heat.cir works the module's heat from the same share.
 *
 * The count is a credit: it grows 1 ms each RADIO_SHARE ms, up to RADIO_FULL_MS, and a connection
 * spends it 1 ms a ms. A report starts with RADIO_START_MS in hand and is cut at 0. A fire alarm does
 * not wait for it: it may start and run on into a debt of RADIO_DEBT_MS, which later reports pay back.
 * What finds no credit goes over Wi-Fi, the second path, or waits.
 */
#ifndef HERALD_RADIO_H
#define HERALD_RADIO_H

#include <stdint.h>

#define RADIO_SHARE 10u       /* sim/mdm_heat.cir: 1 ms connected in 10 */
#define RADIO_FULL_MS 27000u  /* 30 s in 1 connection after a quiet 270 s */
#define RADIO_START_MS 3000u  /* a report over LTE-M takes about 1 s (Product Specification v1.1, page 65) */
#define RADIO_DEBT_MS 60000u  /* an alarm's: 97 s in 1 connection from a full credit */
#define RADIO_CHECKIN_MS 300000u /* the station hears from Herald at least each 5 minutes (README) */

typedef struct {
    int64_t credit; /* in ms / RADIO_SHARE */
} radio_t;

/* Starts with no credit, so a restart gives no radio time away. */
void radio_init(radio_t *r);
/* `ms` went by; `connected` is 1 when the modem held a radio connection for them. */
void radio_tick(radio_t *r, uint32_t ms, int connected);
/* 1 when a report may open a connection now. */
int radio_may_start(const radio_t *r, int alarm);
/* 1 when the connection must be let go now. */
int radio_must_stop(const radio_t *r, int alarm);

#endif
