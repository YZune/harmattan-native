// SPDX-License-Identifier: GPL-2.0-or-later
/* PID 1 links the group policy from the same archive as xbridge. */
#ifndef FAJITA_BOOST_GROUP_H
#define FAJITA_BOOST_GROUP_H
#include <stdint.h>

struct boost_group_config {
    const char *name;
    const char *weight;
};
_Static_assert(sizeof(struct boost_group_config) == 2 * sizeof(const char *) &&
               _Alignof(struct boost_group_config) == _Alignof(const char *),
               "Rust group config layout");

/* All returned strings are static. A null name terminates the list. */
struct boost_group_config boost_group_at(uint32_t index);
const char *boost_group(const char *path);
#endif
