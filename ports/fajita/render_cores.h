/* Optional affinity for the 6T's two CPU clusters. Use only CPUs in the
 * inherited mask. A missing capacity or an unexpected topology leaves
 * scheduling unchanged. The kernel still controls frequency and cooling. */
static unsigned render_mask(unsigned allowed, const int capacity[8]) {
    int maximum = 0;
    unsigned fast = 0;
    int count = 0;
    for (unsigned i = 0; i < 8; ++i) {
        if (!(allowed & (1u << i)))
            continue;
        if (capacity[i] <= 0 || capacity[i] > 1024)
            return 0;
        if (capacity[i] > maximum)
            maximum = capacity[i];
    }
    for (unsigned i = 0; i < 8; ++i)
        if ((allowed & (1u << i)) && capacity[i] == maximum) {
            fast |= 1u << i;
            ++count;
        }
    return count == 4 && fast != allowed ? fast : 0;
}
