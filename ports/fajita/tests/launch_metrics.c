// SPDX-License-Identifier: GPL-2.0-or-later
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include "../launch_metrics.h"

int main(void) {
    struct launch_metrics m = {0};
    char buf[768];

    /* Empty output */
    int n = lm_format(&m, buf, sizeof buf);
    assert(n > 0 && (size_t)n < sizeof buf);
    assert(strstr(buf, "WM launch n=0 cold=0 resume=0 switch=0 active_p50=0 flip_p50=0 settle_p50=0\n"));
    assert(!strstr(buf, "WM launch_ms "));
    assert(strstr(buf, "WM response n=0 p50=0 p95=0 max=0\n"));

    /* Activation without prior release is skipped, though PID is remembered as seen */
    assert(lm_active_window(&m, 1000, 123) == 1);
    lm_flip(&m, 1005, 1020);
    lm_tick(&m, 1500);
    assert(m.launch_stored == 0);
    assert(lm_active_window(&m, 1600, 123) == 0);
    assert(lm_active_window(&m, 1700, 0) == -1);
    assert(lm_active_window(&m, 1800, 0) == 0);

    /* Touch down: frame whose read started BEFORE touch-down must be ignored */
    lm_touch(&m, 2000, 1);
    lm_touch(&m, 2020, 1); /* duplicate down ignored */
    lm_flip(&m, 1990, 2001); /* stale frame read before touch-down -> ignored */
    assert(m.resp_pending && m.resp_count == 0);
    lm_flip(&m, 2005, 2018); /* valid response = 18 ms */
    assert(!m.resp_pending && m.resp_count == 1 && m.responses[0] == 18);
    lm_touch(&m, 2060, 0);
    lm_touch(&m, 2070, 0); /* duplicate up ignored */

    /* Cold launch of PID 456 */
    assert(lm_active_window(&m, 2200, 456) == 1); /* active = 140 */
    lm_flip(&m, 2190, 2210); /* X read started before activation: ignored for launch */
    assert(m.launch_first_flip_ms == -1);
    lm_flip(&m, 2205, 2250); /* flip = 190 */
    lm_flip(&m, 2260, 2310); /* settle advances to 250 */
    lm_flip(&m, 2320, 2400); /* settle advances to 340 */
    /* Second activation without a new release must NOT create another launch */
    assert(lm_active_window(&m, 2350, 555) == 1);
    assert(m.launch_stored == 1 && m.launches[0].kind == 'c');
    assert(m.launches[0].active_ms == 140);
    assert(m.launches[0].flip_ms == 190);
    assert(m.launches[0].settle_ms == 340);
    assert(!m.launch_active);

    /* Switch from PID 555 -> already-seen PID 456 with a new release */
    lm_touch(&m, 3000, 1);
    lm_flip(&m, 3000, 3015);
    lm_touch(&m, 3050, 0);
    assert(lm_active_window(&m, 3150, 456) == 1); /* switch ('w') */
    lm_flip(&m, 3155, 3200);
    lm_tick(&m, 3450);
    assert(m.launch_stored == 2 && m.launches[1].kind == 'w');

    /* Return to Home, then resume already-seen PID 456 ('r') */
    assert(lm_active_window(&m, 4000, 0) == -1);
    lm_touch(&m, 4100, 1);
    lm_flip(&m, 4100, 4116);
    lm_touch(&m, 4120, 0);
    assert(lm_active_window(&m, 4200, 456) == 1);
    lm_flip(&m, 4210, 4240);
    lm_tick(&m, 4500);
    assert(m.launch_stored == 3 && m.launches[2].kind == 'r');

    /* Release older than 5 s is skipped */
    assert(lm_active_window(&m, 9121, 789) == 1);
    lm_flip(&m, 9130, 9150);
    lm_tick(&m, 9500);
    assert(m.launch_stored == 3);

    /* Response cap at 1000 ms on tick */
    lm_touch(&m, 14000, 1);
    lm_tick(&m, 14999);
    assert(m.resp_count == 3);
    lm_tick(&m, 15000);
    assert(m.resp_count == 4 && m.responses[3] == 1000);
    lm_touch(&m, 15050, 0);

    /* Launch settle cap at 5000 ms */
    assert(lm_active_window(&m, 15200, 999) == 1); /* cold, active = 150 */
    lm_flip(&m, 15200, 15260); /* flip = 210 */
    for (long t = 15400; t <= 20500; t += 150)
        lm_flip(&m, t - 10, t);
    assert(m.launch_stored == 4 && m.launches[3].kind == 'c');
    assert(m.launches[3].active_ms == 150);
    assert(m.launches[3].flip_ms == 210);
    assert(m.launches[3].settle_ms == 5000);

    n = lm_format(&m, buf, sizeof buf);
    assert(n > 0 && (size_t)n < sizeof buf);
    assert(strstr(buf, "WM launch n=4 cold=2 resume=1 switch=1 "));
    assert(strstr(buf, "WM launch_ms k=c,w,r,c a=140,100,80,150 f=190,150,120,210 s=340,150,120,5000\n"));

    /* Stored launches cap at LM_MAX_LAUNCHES (24) and ALL stored samples are printed */
    m = (struct launch_metrics){0};
    for (unsigned i = 0; i < 30; ++i) {
        long base = 1000L + (long)i * 1000L;
        lm_touch(&m, base, 1);
        lm_touch(&m, base + 10, 0);
        lm_active_window(&m, base + 50, 1000 + i);
        lm_flip(&m, base + 55, base + 90);
        lm_tick(&m, base + 500);
    }
    assert(m.launch_stored == LM_MAX_LAUNCHES);
    n = lm_format(&m, buf, sizeof buf);
    assert(n > 0 && (size_t)n < sizeof buf);
    assert(strstr(buf, "WM launch n=24 cold=24 resume=0 switch=0 "));
    const char *k_line = strstr(buf, "WM launch_ms k=");
    assert(k_line != NULL);
    unsigned commas = 0;
    for (const char *p = k_line + strlen("WM launch_ms k="); *p && *p != ' '; ++p)
        commas += (*p == ',');
    assert(commas == LM_MAX_LAUNCHES - 1);

    /* Stationary tap with small jitter (<= LM_TAP_SLOP_PX) still arms launch. */
    m = (struct launch_metrics){0};
    lm_touch_pos(&m, 1000, 1, 1, 200, 400);
    lm_touch_pos(&m, 1020, 1, 1, 230, 440);
    lm_touch_pos(&m, 1050, 0, 0, 0, 0);
    assert(lm_active_window(&m, 1100, 500) == 1);
    lm_flip(&m, 1105, 1130);
    lm_tick(&m, 1500);
    assert(m.launch_stored == 1 && m.launches[0].kind == 'c');

    /* Drag/pan (> LM_TAP_SLOP_PX) must NOT attribute a later PID 1 app spawn. */
    m = (struct launch_metrics){0};
    lm_touch_pos(&m, 1000, 1, 1, 200, 400);
    lm_touch_pos(&m, 1020, 1, 1, 200, 520);
    lm_touch_pos(&m, 1050, 0, 0, 0, 0);
    assert(m.has_release && m.release_consumed);
    assert(lm_active_window(&m, 1100, 501) == 1);
    lm_flip(&m, 1105, 1130);
    lm_tick(&m, 1500);
    assert(m.launch_stored == 0);

    /* Swiping an app away to Home (both during touch and after lift) must NOT
     * attribute a subsequent PID 1 app launch to that gesture. */
    m = (struct launch_metrics){0};
    lm_active_window(&m, 1000, 600);
    lm_touch_pos(&m, 1200, 1, 1, 10, 500);
    assert(lm_active_window(&m, 1250, 0) == -1);
    lm_touch_pos(&m, 1280, 0, 0, 0, 0);
    assert(m.release_consumed);
    assert(lm_active_window(&m, 1500, 601) == 1);
    lm_flip(&m, 1505, 1530);
    lm_tick(&m, 2000);
    assert(m.launch_stored == 0);

    m = (struct launch_metrics){0};
    lm_active_window(&m, 1000, 600);
    lm_touch_pos(&m, 1200, 1, 1, 10, 500);
    lm_touch_pos(&m, 1220, 0, 0, 0, 0);
    assert(lm_active_window(&m, 1250, 0) == -1);
    assert(m.release_consumed);
    assert(lm_active_window(&m, 1500, 602) == 1);
    lm_flip(&m, 1505, 1530);
    lm_tick(&m, 2000);
    assert(m.launch_stored == 0);

    /* Cancelled touch never arms launch attribution. */
    m = (struct launch_metrics){0};
    lm_touch_pos(&m, 1000, 1, 1, 200, 400);
    lm_touch_cancel(&m);
    assert(m.release_consumed && !m.touching && !m.resp_pending);
    assert(lm_active_window(&m, 1100, 603) == 1);
    lm_flip(&m, 1105, 1130);
    lm_tick(&m, 1500);
    assert(m.launch_stored == 0);

    /* Nearest-rank percentile C/Rust ABI parity on an even-count sample set. */
    const int64_t twenty[20] = {
        200, 190, 180, 170, 160, 150, 140, 130, 120, 110,
        100, 90, 80, 70, 60, 50, 40, 30, 20, 10,
    };
    assert(lm_percentile(twenty, 20, 50) == 100);
    assert(lm_percentile(twenty, 20, 95) == 190);
    assert(lm_percentile(twenty, 20, 100) == 200);
    assert(lm_percentile(NULL, 0, 50) == 0);

    puts("launch_metrics ok");
    return 0;
}
