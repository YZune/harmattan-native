/* SPDX-License-Identifier: GPL-2.0-only */
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>

#define BQ27411 1
#define U16_MAX UINT16_MAX

typedef uint8_t u8;
struct bq27xxx_device_info;
typedef int read_fn(struct bq27xxx_device_info *, u8, bool);

struct bq27xxx_device_info {
    void *dev;
    int chip, lock;
    bool removed;
    struct { read_fn *read; } bus;
};
struct i2c_client {
    int dev;
    struct bq27xxx_device_info *data;
};

static struct bq27xxx_device_info *i2c_get_clientdata(struct i2c_client *client) {
    return client->data;
}

static int reader_lock, sample, errors, calls;
static const int active_id = 1;
static void mutex_lock(int *lock) { assert(!*lock); *lock = 1; }
static void mutex_unlock(int *lock) { assert(*lock); *lock = 0; }
static void reader_done(int failed) { errors += failed; mutex_unlock(&reader_lock); }

static int original_read(struct bq27xxx_device_info *di, u8 reg, bool single) {
    assert(!reader_lock && (di->chip != BQ27411 || single || reg != 0x0e));
    return 42;
}

static int changed_read(struct bq27xxx_device_info *di, u8 reg, bool single) {
    assert(reader_lock && di->chip == BQ27411 && !single && reg == 0x0e);
    ++calls;
    return sample;
}

static const struct reader { read_fn *read; } changed = {changed_read};
static const struct reader *readers[] = {0, &changed};
#include "../transport_gauge.h"

int main(void) {
    struct i2c_client client = {0};
    struct bq27xxx_device_info di = {.dev = &client.dev, .bus.read = bq27xxx_battery_i2c_read};
    client.data = &di;
    sample = 3200;
    for (int chip = 0; chip < 2; ++chip) {
        di.chip = chip;
        for (int size = 0; size < 2; ++size)
            for (int reg = 0; reg < 256; ++reg) {
                bool expected = chip == BQ27411 && !size && reg == 0x0e;
                assert(di.bus.read(&di, reg, size) == (expected ? sample : 42));
            }
    }
    assert(calls == 1 && !errors && check_device(&client));
    int invalid[] = {-EIO, 0, U16_MAX, U16_MAX + 1};
    for (unsigned i = 0; i < sizeof invalid / sizeof *invalid; ++i) {
        sample = invalid[i];
        assert(!check_device(&client));
    }
    di.removed = true;
    assert(!check_device(&client));
    di.removed = false;
    di.bus.read = original_read;
    assert(!check_device(&client));
    assert(calls == 6 && errors == 4 && !di.lock && !reader_lock);
    return 0;
}
