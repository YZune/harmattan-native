/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Exercise the real service drain and Rust state without an X server. */
#define _GNU_SOURCE
#define PR13_OVERLAY 1
#define PR13_OFFLINE_DESKTOP 1
#define UI_CHECK 1
#include <assert.h>
#include <errno.h>
#include <poll.h>
#include <stdio.h>
#include <sys/socket.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>
#include "../lock_state.h"
#include "../forward_input.h"

static long ready;
static struct lock_state guard = {.delay = 30, .first = 1};
#include "../lock_session.h"

static int channel_type(int type) {
    int fds[2];
    assert(!socketpair(AF_UNIX, type, 0, fds));
    assert(dup2(fds[0], 0) == 0);
    if (fds[0] != 0)
        close(fds[0]);
    return fds[1];
}

static int channel(void) { return channel_type(SOCK_STREAM); }

static long now(void) {
    struct timespec ts;
    assert(!clock_gettime(CLOCK_MONOTONIC, &ts));
    return ts.tv_sec * 1000 + ts.tv_nsec / 1000000;
}

static void finish(void) {
#ifdef __linux__
    const int type = SOCK_SEQPACKET;
    /* The original close with an unread dim packet resets the service. */
    int stale = channel_type(type);
    unsigned char dim = SCREEN_LOW;
    assert(send(stale, &dim, 1, 0) == 1);
    close(0);
    assert(recv(stale, &dim, 1, MSG_DONTWAIT) < 0 && errno == ECONNRESET);
    close(stale);
#else
    /* Darwin local sockets have no SOCK_SEQPACKET. Use one write per case. */
    const int type = SOCK_STREAM;
#endif
    const unsigned char late[] = {SCREEN_LOW, SCREEN_BRIGHT};
    for (int kind = 0; kind < 4; ++kind) {
        int peer = channel_type(type);
        if (kind == 0 || kind == 2)
            assert(send(peer, late, kind == 0 ? 1 : 2, 0) == (kind == 0 ? 1 : 2));
        pid_t child = fork();
        assert(child >= 0);
        if (!child) {
            close(0);
            unsigned char event;
            assert(recv(peer, &event, 1, 0) == 0);
            if (kind == 1 || kind == 3) {
                event = kind == 1 ? SCREEN_LOW : SCREEN_DESKTOP;
                assert(send(peer, &event, 1, 0) == 1);
            }
            close(peer);
            _exit(0);
        }
        close(peer);
        assert(lock_finish(now) == (kind <= 1));
        int code;
        assert(waitpid(child, &code, 0) == child && WIFEXITED(code) && !WEXITSTATUS(code));
        close(0);
    }
    assert(!lock_finish(now));
}

static void service(void) {
    int peer = channel(), wake;
    unsigned char event = SCREEN_READY;
    assert(send(peer, &event, 1, 0) == 1);
    assert(lock_tick(100, &wake) && !wake && guard.service && guard.first);
    ready = 1;
    assert(lock_tick(110, &wake) && !guard.first);
    assert(recv(peer, &event, 1, MSG_DONTWAIT) == 1 && event == SCREEN_DESKTOP);

    /* Only sixteen service bytes per tick. The later AWAKE cannot
     * overtake the queued DIMMED or the first surface confirmation. */
    unsigned char batch[17] = {SCREEN_READY, 60, SCREEN_LOW, SCREEN_ON, 15, SCREEN_DIMMED};
    batch[16] = SCREEN_AWAKE;
    guard.callback = 1;
    assert(send(peer, batch, sizeof batch, 0) == (ssize_t)sizeof batch);
    assert(lock_tick(200, &wake) && !wake && guard.phase == OPENING);
    assert(guard.delay == 15 && guard.dim && !guard.callback && guard.changed == 200);
    assert(guard.switching == SCREEN_DIMMED && !lock_ready(&guard));
    guard.window = 0x100000001UL;
    assert(lock_tick(240, &wake) && wake && guard.opens == 1 && guard.phase == LOCKED);
    assert(guard.switching == SCREEN_AWAKE && !lock_ready(&guard));
    assert(lock_tick(250, &wake) && wake && !guard.standby && lock_ready(&guard));
    assert(lock_tick(260, &wake) && !wake);
    assert(recv(peer, &event, 1, MSG_DONTWAIT) == -1 && errno == EAGAIN);
    assert(!close(peer));
    assert(!lock_tick(270, &wake));
    close(0);

    /* The display is ready but the desktop signal cannot be sent. */
    peer = channel();
    guard = (struct lock_state){.first = 1, .service = 1};
    assert(!shutdown(0, SHUT_WR));
    assert(!lock_tick(280, &wake) && guard.first);
    close(peer);
    close(0);
}

static void contacts(void) {
    struct contacts c;
    struct touch t = {0};
    guard = (struct lock_state){.window = 0x100000001UL, .phase = LOCKED};
    struct forward_state swipe = {.origin = guard.window, .released = 100};
    assert(!swipe_restored(&swipe, &guard, 499));
    guard.callback = 1;
    assert(!swipe_restored(&swipe, &guard, 500));
    guard.callback = 0;
    assert(swipe_restored(&swipe, &guard, 500));
    assert(!swipe.origin && !swipe.released && !swipe_restored(&swipe, &guard, 501));
    assert(init_contacts(&c, 2, 0));
    c.slot[0].x = 320;
    c.slot[0].y = TOP + 300;
    tracking_id(&c, 1);
    assert(sync_desktop(&guard, &c, &t, true, false).kind == DOWN);
    /* A normal app must not receive a lock press, even if its low
     * 32 window bits match the sysuid surface. */
    assert(!lock_press(&guard, &t, 1, false) && t.state == IGNORED);
    tracking_id(&c, -1);
    assert(sync_desktop(&guard, &c, &t, true, false).kind == NONE && t.state == IDLE);
    int wake = 0;
    lock_notify(&guard, SCREEN_DIMMED, 300, &wake);
    assert(lock_poll(&guard, 300, true, &wake) == LOCK_STANDBY && guard.standby);
    for (int i = 0; i < 3; ++i) {
        tracking_id(&c, 2 + i);
        struct action a = sync_desktop(&guard, &c, &t, true, false);
        assert(a.kind == DOWN && !c.live && !standby_contact(&guard, a, &t, 400 + i * 100));
        tracking_id(&c, -1);
        a = sync_desktop(&guard, &c, &t, true, false);
        assert(a.kind == UP && standby_contact(&guard, a, &t, 440 + i * 100) == (i == 1));
    }
    assert(guard.taps.last == 640);
    assert(cancel_desktop(&guard, &t).kind == NONE && !guard.taps.last && t.state == IGNORED);
    guard.window = 0;
    assert(lock_poll(&guard, 700, true, &wake) == LOCK_WAIT && guard.unmapped == 700);
    assert(lock_poll(&guard, 2201, true, &wake) == LOCK_UNMAPPED_TIMEOUT);
    lock_notify(&guard, SCREEN_OFF, 2300, &wake);
    assert(lock_poll(&guard, 2300, true, &wake) == LOCK_VISIBLE && guard.closes == 1);
    lock_notify(&guard, SCREEN_ON, 2400, &wake);
    assert(lock_poll(&guard, 6401, true, &wake) == LOCK_SURFACE_TIMEOUT);
}

int main(void) {
    service();
    finish();
    contacts();
    puts("PASS lock observer, service ordering, standby reports and input isolation");
}
