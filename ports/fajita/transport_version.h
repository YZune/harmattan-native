/* SPDX-License-Identifier: GPL-2.0-only */
#include <linux/module.h>

/* Insert the target's live_read_fn type here. */

struct fajita_reader {
	struct module *owner;
	live_read_fn *read;
	unsigned int id;
};

int fajita_publish_reader(const struct fajita_reader *v);
void fajita_remove_reader(const struct fajita_reader *v);
