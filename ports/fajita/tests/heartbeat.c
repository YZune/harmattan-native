#include "../heartbeat.h"
#include "../mode_heartbeat.h"
#include <assert.h>
#include <unistd.h>

static void check_device_pulse(void) {
    struct pulse_source p = {.last = 470};
    int pair[2];
    assert(!socketpair(AF_UNIX, SOCK_STREAM, 0, pair));
    assert(pulse_step(&p, pair[0], 12469, 0) && p.sent == 0);
    assert(pulse_step(&p, pair[0], 12470, 0) && p.sent == 1);
    char byte = 0;
    assert(recv(pair[1], &byte, 1, MSG_DONTWAIT) == 1 && byte == '*');
    assert(!pulse_step(&p, pair[0], 24470, 0));
    assert(write(pair[1], "*", 1) == 1);
    assert(pulse_step(&p, pair[0], 24470, 0) && p.replies == 1 && p.sent == 2);
    assert(recv(pair[1], &byte, 1, MSG_DONTWAIT) == 1 && byte == '*');
    assert(write(pair[1], "?", 1) == 1 && !pulse_step(&p, pair[0], 24471, 0));
    assert(write(pair[1], "*", 1) == 1);
    assert(pulse_step(&p, pair[0], 36470, 1) && p.sent == 2 && p.replies == 2);
    assert(write(pair[1], "*", 1) == 1 && !pulse_step(&p, pair[0], 36470, 1));
    close(pair[1]);
    assert(!pulse_step(&p, pair[0], 36470, 1));
    close(pair[0]);
}

int main(void) {
    check_device_pulse();
    struct wait_window w;
    assert(schedule(&w, 2, 7, 1200, 98963));
    assert(!ready_to_wake(&w, 3199, 1));
    assert(!ready_to_wake(&w, 3200, 0));
    assert(ready_to_wake(&w, 3200, 1));
    assert(!ready_to_wake(&w, 8199, 0));
    assert(ready_to_wake(&w, 8200, 0));
    assert(schedule(&w, 0, 8, 500, 0));
    assert(ready_to_wake(&w, 500, 1) && !ready_to_wake(&w, 500, 0));
    assert(schedule(&w, 60, 60, 500, 119050));
    assert(!ready_to_wake(&w, 1449, 1) && ready_to_wake(&w, 1450, 0));
    assert(schedule(&w, 30, 30, 500, 120000));
    assert(w.deadline == 30500);
    assert(schedule(&w, 0, 0, 128, 126000));
    assert(!ready_to_wake(&w, 9999999, 1));
    assert(!schedule(&w, 6, 5, 0, 0));
    assert(!schedule(&w, 1, 65536, 0, 0));
    assert(!schedule(&w, 1, 2, -1, 0));
    return 0;
}
