// SPDX-License-Identifier: GPL-2.0-only
/* Exercise the driver's arming, output and idle checks without a motor. */
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <string.h>

typedef uint8_t u8;
typedef uint16_t u16;
enum {
    HAP_STATUS_1_REG = 0x0a, HAP_BUSY_BIT = 2, SC_FLAG_BIT = 8, AUTO_RES_ERROR_BIT = 16,
    HAP_EN_CTL_REG = 0x46, HAP_EN_BIT = 128, HAP_SEL_REG = 0x4e, HAP_WF_SOURCE_MASK = 0x30,
    HAP_PLAY_BUFFER = 1, HAP_VMAX_CFG_REG = 0x51, HAP_VMAX_MASK = 0x3e,
    HAP_ILIM_CFG_REG = 0x52, HAP_ILIM_SEL_MASK = 1, HAP_ILIM_400_MA = 0,
    HAP_SC_DEB_REG = 0x53, HAP_SC_DEB_MASK = 7, HAP_PLAY_REG = 0x70, HAP_PLAY_BIT = 128,
    HAP_STOP = 0
};
#define __ffs(mask) __builtin_ctz(mask)
#define guard(type) (void)
#define atomic_read(ptr) (*(ptr))
#define atomic_cmpxchg(ptr, old, value) do { if (*(ptr) == (old)) *(ptr) = (value); } while (0)

struct spmi_haptics {
    u8 reg[256], on_enable;
    int base, sc_fault, play_lock, fail_read, stop_error;
};

static int spmi_haptics_read(struct spmi_haptics *hw, u16 addr, u8 *val, int len) {
    assert(len == 1 && addr < sizeof hw->reg);
    if (addr == hw->fail_read)
        return -ETIMEDOUT;
    *val = hw->reg[addr];
    return 0;
}

static int spmi_haptics_module_enable(struct spmi_haptics *hw, bool enable) {
    hw->reg[HAP_EN_CTL_REG] = enable ? HAP_EN_BIT : 0;
    if (enable)
        hw->reg[HAP_STATUS_1_REG] = hw->on_enable;
    return 0;
}

static int spmi_haptics_set_auto_res(struct spmi_haptics *hw, bool enable) {
    assert(hw && !enable);
    return 0;
}

static int spmi_haptics_write_play_control(struct spmi_haptics *hw, int command) {
    assert(command == HAP_STOP);
    return hw->stop_error;
}

#include "../vibra_pmic.h"

int main(void) {
    const struct spmi_haptics idle = {.reg = {[0x4e] = 0x10, [0x51] = 36, [0x53] = 1}};
    const struct {u8 addr, value; const char *step;} invalid[] = {
        {0x0a, 8, "pre-status"}, {0x0a, 2, "pre-status"}, {0x46, 128, "pre-enable"},
        {0x70, 128, "pre-play"}, {0x4e, 0, "read-mode"}, {0x53, 0, "read-debounce"},
        {0x53, 3, "read-debounce"}, {0x52, 1, "read-limit"}, {0x51, 38, "read-vmax"}
    };
    struct vibra_fault f = {.requested = 18};
    for (unsigned i = 0; i < sizeof invalid / sizeof *invalid; ++i) {
        struct spmi_haptics hw = idle;
        hw.reg[invalid[i].addr] = invalid[i].value;
        assert(vibra_prepare(&hw, &f) == -EIO);
        assert(!strcmp(f.step, invalid[i].step));
        assert(hw.reg[HAP_EN_CTL_REG] == (invalid[i].addr == HAP_EN_CTL_REG ? HAP_EN_BIT : 0));
    }
    struct spmi_haptics hw = idle;
    hw.on_enable = SC_FLAG_BIT;
    assert(vibra_prepare(&hw, &f) == -EIO && f.status == 8 && !strcmp(f.step, "armed-status"));
    hw.stop_error = -EIO;
    assert(vibra_disable(&hw) == -EIO && !hw.reg[HAP_EN_CTL_REG]);

    hw = idle;
    hw.fail_read = HAP_STATUS_1_REG;
    assert(vibra_prepare(&hw, &f) == -ETIMEDOUT && f.status == -1);
    hw = idle;
    assert(!vibra_prepare(&hw, &f) && hw.reg[HAP_EN_CTL_REG]);
    /* Neither a successful write nor PLAY high can replace a BUSY edge. */
    assert(vibra_output(&hw, &f, true) == -EIO && f.status == 0);
    hw.reg[HAP_PLAY_REG] = HAP_PLAY_BIT;
    assert(vibra_output(&hw, &f, true) == -EIO && !strcmp(f.step, "read-status"));
    hw.reg[HAP_STATUS_1_REG] = HAP_BUSY_BIT;
    assert(!vibra_output(&hw, &f, true) && !f.play_clear);
    hw.reg[HAP_PLAY_REG] = 0;
    assert(!vibra_output(&hw, &f, true) && f.play_clear && f.status == 2);
    hw.fail_read = HAP_PLAY_REG;
    assert(vibra_output(&hw, &f, true) == -ETIMEDOUT && !strcmp(f.step, "read-play"));
    hw.fail_read = 0;
    assert(vibra_output(&hw, &f, false) == -EIO && !strcmp(f.step, "idle-status"));
    hw.reg[HAP_STATUS_1_REG] = 0;
    hw.reg[HAP_PLAY_REG] = HAP_PLAY_BIT;
    assert(vibra_output(&hw, &f, false) == -EIO && !strcmp(f.step, "read-play"));
    hw.reg[HAP_PLAY_REG] = 0;
    assert(!vibra_output(&hw, &f, false));
    hw.reg[HAP_STATUS_1_REG] = HAP_BUSY_BIT | AUTO_RES_ERROR_BIT;
    assert(vibra_output(&hw, &f, true) == -EIO && f.status == 18);
    hw.reg[HAP_STATUS_1_REG] = HAP_BUSY_BIT;
    hw.reg[HAP_STATUS_1_REG] |= SC_FLAG_BIT;
    assert(vibra_output(&hw, &f, true) == -EIO && f.status == 10);
    vibra_trip(&hw, SC_FLAG_BIT);
    assert(!hw.reg[HAP_EN_CTL_REG]);
    hw.reg[HAP_STATUS_1_REG] = 0;
    vibra_trip(&hw, -ETIMEDOUT);
    assert(vibra_prepare(&hw, &f) == -EIO && f.status == 8 && !strcmp(f.step, "irq-status"));
    assert(!hw.reg[HAP_EN_CTL_REG]);
    hw = idle;
    vibra_trip(&hw, -ETIMEDOUT);
    assert(vibra_prepare(&hw, &f) == -ETIMEDOUT && f.status == -1);
}
