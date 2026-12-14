#include <assert.h>
#include "../render_cores.h"

int main(void) {
    int caps[] = {407, 407, 407, 407, 1024, 1024, 1024, 1024};
    assert(render_mask(255, caps) == 240);
    assert(!render_mask(240, caps));
    assert(!render_mask(127, caps));
    assert(!render_mask(0, caps));
    caps[1] = 0;
    assert(!render_mask(255, caps));
    assert(render_mask(253, caps) == 240);
    caps[1] = 1025;
    assert(!render_mask(255, caps));
    caps[1] = 1024;
    assert(!render_mask(255, caps));
    caps[6] = 407;
    assert(render_mask(255, caps) == 178);

    int board[] = {407, 407, 407, 407, 1024, 1024, 1024, 1024};
    assert(phone_cpu(255, board) == 4);
    assert(phone_cpu(0x43, board) == 6);
    assert(phone_cpu(0x80, board) == 7);
    assert(phone_cpu(0x0c, board) == 2);
    assert(phone_cpu(0, board) == -1);
    assert(phone_cpu(0x100, board) == -1);
    board[1] = 0;
    assert(phone_cpu(0x82, board) == 1);
    assert(phone_cpu(0x81, board) == 7);
    board[1] = 1025;
    assert(phone_cpu(0x82, board) == 1);
}
