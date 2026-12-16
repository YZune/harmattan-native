/* Read-only evidence for the original orientation service. Never supply a
 * pose or adjust the thresholds used by sensorfw, MCE or applications. */
struct PoseEvidence {
    int since;
    bool recorded;

    PoseEvidence() : since(0), recorded(false) {}

    void begin(int elapsed) {
        since = elapsed;
        recorded = false;
    }

    // The first matched Qt/evdev sample can still be mid-turn. Keep it and
    // at most one later, aligned reading for this unchanged pose/edge pair.
    bool held(int elapsed, int pose, int edge, const int *mg) {
        if (recorded || elapsed - since < 250 || pose != edge || pose < 1 || pose > 4)
            return false;
        const int x = mg[0], y = mg[1], z = mg[2];
        const int up[] = {y, -y, -x, x};
        if (up[pose - 1] < 800 || x*x + y*y + z*z > 1250*1250)
            return false;
        recorded = true;
        return true;
    }
};
