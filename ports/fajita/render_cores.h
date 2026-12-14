/* Consider only CPUs in the inherited mask. */
static unsigned fastest_mask(unsigned allowed, const int capacity[8]) {
    int maximum = 0;
    unsigned fast = 0;
    for (unsigned i = 0; i < 8; ++i) {
        if (!(allowed & (1u << i)))
            continue;
        if (capacity[i] <= 0 || capacity[i] > 1024)
            return 0;
        if (capacity[i] > maximum)
            maximum = capacity[i];
    }
    for (unsigned i = 0; i < 8; ++i)
        if ((allowed & (1u << i)) && capacity[i] == maximum)
            fast |= 1u << i;
    return fast;
}

/* Keep the renderer's original scheduling on an unexpected topology. */
static inline unsigned render_mask(unsigned allowed, const int capacity[8]) {
    unsigned fast = fastest_mask(allowed, capacity);
    int count = 0;
    for (unsigned i = 0; i < 8; ++i)
        count += (fast >> i) & 1u;
    return count == 4 && fast != allowed ? fast : 0;
}

/* Phone requires one allowed CPU even when capacity data is incomplete. */
static inline int phone_cpu(unsigned allowed, const int capacity[8]) {
    unsigned fast = fastest_mask(allowed, capacity);
    unsigned pool = fast ? fast : allowed;
    for (int i = 0; i < 8; ++i)
        if (pool & (1u << i))
            return i;
    return -1;
}
