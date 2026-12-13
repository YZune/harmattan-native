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
}
