#include <cassert>
#include "../pose_evidence.h"

int main() {
    PoseEvidence evidence;
    const int transition[] = {-117, 610, 787};
    const int upright[] = {0, 965, 136};
    const int shaking[] = {680, 1180, 300};
    const int horizontal[] = {1016, -11, 78};
    evidence.begin(1000);
    assert(!evidence.held(1249, 1, 1, upright));
    assert(!evidence.held(1250, 1, 1, transition));
    assert(!evidence.held(1500, 1, 1, shaking));
    assert(!evidence.held(1600, 1, 4, upright));
    assert(!evidence.held(1700, 2, 2, upright));
    assert(evidence.held(1800, 1, 1, upright));
    assert(!evidence.held(2800, 1, 1, upright));
    evidence.begin(3200);
    assert(!evidence.held(3400, 4, 4, horizontal));
    assert(!evidence.held(3500, 3, 3, horizontal));
    assert(evidence.held(3600, 4, 4, horizontal));
}
