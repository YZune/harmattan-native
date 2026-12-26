// SPDX-License-Identifier: GPL-2.0-or-later
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include "../contacts.h"
#include "../launch_metrics.h"

#include "../forward_input.h"
#include "../lock_state.h"

/* Simulate only the external calls. Exercise the same contact selection,
 * forwarding and attribution path as the display thread. */
static int reject_send;
static long event_ms;
static long clock_ms(void) { return event_ms; }
static void flush(void) {}
static int send_contact(const struct contacts *c, struct action a) {
    (void)c;
    (void)a;
    return !reject_send;
}
static int hit_edge(int x, int y, uint64_t *child) {
    (void)x;
    (void)y;
    *child = 1;
    return 1;
}

static void feed_forwarded(struct launch_metrics *m, struct contacts *c, struct touch *t,
                           int enabled, int use_panel, int fail_send, int64_t now_ms) {
    static struct forward_state state;
    static struct lock_state guard;
    const struct forward_ops ops = {
        .send = send_contact, .now = clock_ms, .flush = flush, .target = hit_edge,
    };
    event_ms = now_ms;
    reject_send = fail_send;
    forward_input(&state, c, t, enabled, use_panel ? &guard : NULL, true, 42, m, &ops);
}

int main(void) {
    struct launch_metrics m = {0};
    char buf[768] = {0};

    /* Empty output */
    int n = lm_format(&m, buf, sizeof buf);
    assert(n > 0 && (size_t)n < sizeof buf);
    assert(strstr(buf, "WM launch n=0 cold=0 resume=0 switch=0 active_p50=0 flip_p50=0 settle_p50=0 incomplete=0\n"));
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

    /* Black-margin tap never forwards and must record 0 responses & 0 launches. */
    struct contacts c = {0};
    struct touch t = {0};
    assert(init_contacts(&c, 2, 0));
    m = (struct launch_metrics){0};
    c.slot[0].x = 400;
    c.slot[0].y = 50; /* inside top black margin (< TOP) */
    tracking_id(&c, 1);
    feed_forwarded(&m, &c, &t, 1, 1, 0, 1000);
    lm_flip(&m, 1005, 1020);
    tracking_id(&c, -1);
    feed_forwarded(&m, &c, &t, 1, 1, 0, 1050);
    assert(lm_active_window(&m, 1100, 700) == 1);
    lm_flip(&m, 1105, 1130);
    lm_tick(&m, 1500);
    assert(m.resp_count == 0 && !m.has_release && m.launch_stored == 0);

    /* Disabled input inside viewport never forwards (0 responses, 0 launches). */
    m = (struct launch_metrics){0};
    c.slot[0].x = 400;
    c.slot[0].y = TOP + 300;
    tracking_id(&c, 2);
    feed_forwarded(&m, &c, &t, 0, 0, 0, 2000);
    lm_flip(&m, 2005, 2020);
    tracking_id(&c, -1);
    feed_forwarded(&m, &c, &t, 0, 0, 0, 2050);
    assert(lm_active_window(&m, 2100, 701) == 1);
    lm_flip(&m, 2105, 2130);
    lm_tick(&m, 2500);
    assert(m.resp_count == 0 && !m.has_release && m.launch_stored == 0);

    /* Normal forwarded tap with a stationary duplicate report records 1 response + 1 launch. */
    m = (struct launch_metrics){0};
    c.slot[0].x = 400;
    c.slot[0].y = TOP + 300;
    tracking_id(&c, 3);
    feed_forwarded(&m, &c, &t, 1, 0, 0, 3000);
    feed_forwarded(&m, &c, &t, 1, 0, 0, 3010); /* NONE while pressed: no (0,0) jump */
    lm_flip(&m, 3005, 3020);
    tracking_id(&c, -1);
    feed_forwarded(&m, &c, &t, 1, 0, 0, 3050);
    assert(lm_active_window(&m, 3100, 702) == 1);
    lm_flip(&m, 3105, 3130);
    lm_tick(&m, 3500);
    assert(m.resp_count == 1 && m.launch_stored == 1 && m.launches[0].kind == 'c');

    /* Margin crossing swipe reports both edge and actual point -> marked moved, no launch. */
    m = (struct launch_metrics){0};
    c.slot[0].x = 400;
    c.slot[0].y = 50;
    tracking_id(&c, 4);
    feed_forwarded(&m, &c, &t, 1, 1, 0, 4000);
    c.slot[0].y = TOP + 120;
    feed_forwarded(&m, &c, &t, 1, 1, 0, 4010);
    tracking_id(&c, -1);
    feed_forwarded(&m, &c, &t, 1, 1, 0, 4050);
    assert(lm_active_window(&m, 4100, 703) == 1);
    lm_flip(&m, 4105, 4130);
    lm_tick(&m, 4500);
    assert(m.launch_stored == 0);

    /* Press inside viewport, then slide out into margin -> cancelled, 0 launches. */
    c = (struct contacts){0};
    t = (struct touch){0};
    assert(init_contacts(&c, 2, 0));
    m = (struct launch_metrics){0};
    c.slot[0].x = 400;
    c.slot[0].y = TOP + 300;
    tracking_id(&c, 5);
    feed_forwarded(&m, &c, &t, 1, 0, 0, 5000);
    c.slot[0].y = 50; /* exits viewport -> Touch::cancel() */
    feed_forwarded(&m, &c, &t, 1, 0, 0, 5010);
    tracking_id(&c, -1);
    feed_forwarded(&m, &c, &t, 1, 0, 0, 5020);
    assert(lm_active_window(&m, 5100, 704) == 1);
    lm_flip(&m, 5105, 5130);
    lm_tick(&m, 5500);
    assert(m.launch_stored == 0);

    /* Press inside viewport, then disable input mid-press -> cancelled, 0 launches. */
    c = (struct contacts){0};
    t = (struct touch){0};
    assert(init_contacts(&c, 2, 0));
    m = (struct launch_metrics){0};
    c.slot[0].x = 400;
    c.slot[0].y = TOP + 300;
    tracking_id(&c, 6);
    feed_forwarded(&m, &c, &t, 1, 0, 0, 6000);
    feed_forwarded(&m, &c, &t, 0, 0, 0, 6010);
    tracking_id(&c, -1);
    feed_forwarded(&m, &c, &t, 0, 0, 0, 6020);
    assert(lm_active_window(&m, 6100, 705) == 1);
    lm_flip(&m, 6105, 6130);
    lm_tick(&m, 6500);
    assert(m.launch_stored == 0);

    /* Touch slot replaced mid-stroke (both sync_contacts and sync_panel) -> 0 launches. */
    for (int use_panel = 0; use_panel <= 1; ++use_panel) {
        c = (struct contacts){0};
        t = (struct touch){0};
        assert(init_contacts(&c, 2, 0));
        m = (struct launch_metrics){0};
        select_slot(&c, 0);
        c.slot[0].x = 400;
        c.slot[0].y = TOP + 300;
        tracking_id(&c, 7 + use_panel * 2);
        feed_forwarded(&m, &c, &t, 1, use_panel, 0, 7000);
        tracking_id(&c, -1);
        select_slot(&c, 1);
        c.slot[1].x = 400;
        c.slot[1].y = TOP + 300;
        tracking_id(&c, 8 + use_panel * 2);
        feed_forwarded(&m, &c, &t, 1, use_panel, 0, 7010);
        tracking_id(&c, -1);
        feed_forwarded(&m, &c, &t, 1, use_panel, 0, 7020);
        assert(lm_active_window(&m, 7100, 706 + (uint64_t)use_panel) == 1);
        lm_flip(&m, 7105, 7130);
        lm_tick(&m, 7500);
        assert(m.launch_stored == 0);
    }

    /* Simulated forwarding failure (both on DOWN and on UP) -> cancelled, 0 launches. */
    for (int fail_on_up = 0; fail_on_up <= 1; ++fail_on_up) {
        c = (struct contacts){0};
        t = (struct touch){0};
        assert(init_contacts(&c, 2, 0));
        m = (struct launch_metrics){0};
        c.slot[0].x = 400;
        c.slot[0].y = TOP + 300;
        tracking_id(&c, 11 + fail_on_up);
        feed_forwarded(&m, &c, &t, 1, 0, !fail_on_up, 8000);
        tracking_id(&c, -1);
        feed_forwarded(&m, &c, &t, 1, 0, fail_on_up, 8020);
        assert(lm_active_window(&m, 8100, 708 + (uint64_t)fail_on_up) == 1);
        lm_flip(&m, 8105, 8130);
        lm_tick(&m, 8500);
        assert(m.launch_stored == 0);
    }

    /* Valid tap followed by a black-margin touch (even margin-to-margin IGNORED)
     * must preserve the prior valid tap's response and launch attribution. */
    c = (struct contacts){0};
    t = (struct touch){0};
    assert(init_contacts(&c, 2, 0));
    m = (struct launch_metrics){0};
    c.slot[0].x = 400;
    c.slot[0].y = TOP + 300;
    tracking_id(&c, 20);
    feed_forwarded(&m, &c, &t, 1, 0, 0, 9000);
    tracking_id(&c, -1);
    feed_forwarded(&m, &c, &t, 1, 0, 0, 9020);
    c.slot[0].y = 50;
    tracking_id(&c, 21);
    feed_forwarded(&m, &c, &t, 1, 1, 0, 9030);
    tracking_id(&c, -1);
    feed_forwarded(&m, &c, &t, 1, 1, 0, 9040);
    assert(lm_active_window(&m, 9100, 720) == 1);
    lm_flip(&m, 9105, 9130);
    lm_tick(&m, 9500);
    assert(m.resp_count == 1 && m.launch_stored == 1 && m.launch_incomplete == 0);

    /* Valid tap followed by a disabled-input touch must preserve prior tap stats. */
    c = (struct contacts){0};
    t = (struct touch){0};
    assert(init_contacts(&c, 2, 0));
    m = (struct launch_metrics){0};
    c.slot[0].x = 400;
    c.slot[0].y = TOP + 300;
    tracking_id(&c, 22);
    feed_forwarded(&m, &c, &t, 1, 0, 0, 10000);
    tracking_id(&c, -1);
    feed_forwarded(&m, &c, &t, 1, 0, 0, 10020);
    tracking_id(&c, 23);
    feed_forwarded(&m, &c, &t, 0, 0, 0, 10030);
    tracking_id(&c, -1);
    feed_forwarded(&m, &c, &t, 0, 0, 0, 10040);
    assert(lm_active_window(&m, 10100, 721) == 1);
    lm_flip(&m, 10105, 10130);
    lm_tick(&m, 10500);
    assert(m.resp_count == 1 && m.launch_stored == 1 && m.launch_incomplete == 0);

    /* Duplicate tracking IDs followed by both lifts before SYN_REPORT.
     * Contacts clears ignore and returns IDLE with a synthetic UP. */
    for (int use_panel = 0; use_panel <= 1; ++use_panel) {
        assert(init_contacts(&c, 2, 0));
        t = (struct touch){0};
        m = (struct launch_metrics){0};
        c.slot[0].x = 200;
        c.slot[0].y = TOP + 250;
        tracking_id(&c, 42);
        feed_forwarded(&m, &c, &t, 1, use_panel, 0, 10500);
        assert(m.touching && m.resp_pending);
        assert(select_slot(&c, 1));
        tracking_id(&c, 42);
        tracking_id(&c, -1);
        assert(select_slot(&c, 0));
        tracking_id(&c, -1);
        assert(c.ignore);
        feed_forwarded(&m, &c, &t, 1, use_panel, 0, 10510);
        assert(!c.ignore && t.state == IDLE);
        assert(!m.touching && !m.resp_pending && !m.has_release);
    }

    /* Brief foreground visit returning Home before any flip reports incomplete=1. */
    m = (struct launch_metrics){0};
    lm_touch_pos(&m, 11000, 1, 1, 200, 400);
    lm_touch_pos(&m, 11020, 0, 0, 0, 0);
    assert(lm_active_window(&m, 11080, 722) == 1);
    assert(lm_active_window(&m, 11118, 0) == -1);
    assert(m.launch_stored == 0 && m.launch_incomplete == 1);
    assert(lm_format(&m, buf, sizeof buf) > 0);
    assert(strstr(buf, "incomplete=1\n"));

    puts("launch_metrics ok");
    return 0;
}
