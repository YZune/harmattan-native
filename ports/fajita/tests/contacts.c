#include <assert.h>
#include <stdio.h>
#include "../contacts.h"

int main(void) {
    struct contacts c;
    struct touch t = {0};
    assert(!init_contacts(&c, 0, 0) && !init_contacts(&c, 33, 0) && !init_contacts(&c, 4, 4));
    assert(init_contacts(&c, 10, 3));
    assert(!select_slot(&c, -1) && !select_slot(&c, 10));
    c.slot[3] = (struct point){-1, 337, 676};
    tracking_id(&c, 42);
    assert(sync_contacts(&c, &t, 1, WM_EDGES).kind == DOWN);
    c.slot[3].y = 700;
    struct action a = sync_contacts(&c, &t, 1, WM_EDGES);
    assert(a.kind == MOVE && a.x == 337 && a.y == 700);
    tracking_id(&c, -1);
    assert(sync_contacts(&c, &t, 1, WM_EDGES).kind == UP);
    tracking_id(&c, 43);
    assert(sync_contacts(&c, &t, 1, WM_EDGES).kind == DOWN);
    tracking_id(&c, 44);
    assert(sync_contacts(&c, &t, 1, WM_EDGES).kind == UP);
    assert(sync_contacts(&c, &t, 1, WM_EDGES).kind == NONE);
    tracking_id(&c, -1);
    assert(sync_contacts(&c, &t, 1, WM_EDGES).kind == NONE && t.state == IDLE);
    c.slot[3].x = 2;
    tracking_id(&c, 60);
    assert(sync_contacts(&c, &t, 1, WM_EDGES).kind == DOWN);
    c.slot[3].x = 810;
    assert(sync_contacts(&c, &t, 1, WM_EDGES).kind == MOVE);
    assert(select_slot(&c, 5));
    tracking_id(&c, 61);
    assert(sync_contacts(&c, &t, 1, WM_EDGES).kind == UP);
    tracking_id(&c, -1);
    assert(sync_contacts(&c, &t, 1, WM_EDGES).kind == NONE);
    assert(select_slot(&c, 3));
    tracking_id(&c, -1);
    assert(sync_contacts(&c, &t, 1, WM_EDGES).kind == NONE);
    tracking_id(&c, 62);
    assert(sync_contacts(&c, &t, 0, 1).kind == NONE);
    assert(sync_contacts(&c, &t, 1, WM_EDGES).kind == NONE);
    tracking_id(&c, -1);
    assert(sync_contacts(&c, &t, 1, WM_EDGES).kind == NONE && t.state == IDLE);
    puts("PASS nonzero slot, retained axes, ID changes, startup and second-finger cancellation");
}
