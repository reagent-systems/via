#include "radio.h"

#define UNITS(ms) ((int64_t)(ms) * RADIO_SHARE)

void radio_init(radio_t *r)
{
    r->credit = 0;
}

void radio_tick(radio_t *r, uint32_t ms, int connected)
{
    r->credit += ms;
    if (connected)
        r->credit -= UNITS(ms);
    if (r->credit > UNITS(RADIO_FULL_MS))
        r->credit = UNITS(RADIO_FULL_MS);
}

static int64_t least(int alarm)
{
    return alarm ? -UNITS(RADIO_DEBT_MS) : 0;
}

int radio_may_start(const radio_t *r, int alarm)
{
    return r->credit >= least(alarm) + UNITS(RADIO_START_MS);
}

int radio_must_stop(const radio_t *r, int alarm)
{
    return r->credit <= least(alarm);
}
