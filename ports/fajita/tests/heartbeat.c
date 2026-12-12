#include "../heartbeat.h"
#include <assert.h>

int main(void) {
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
