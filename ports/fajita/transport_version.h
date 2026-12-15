/* SPDX-License-Identifier: GPL-2.0-only */
#include <linux/module.h>

struct rmi_transport_dev;
typedef int live_read_fn(struct rmi_transport_dev *, u16, void *, size_t);

struct fajita_reader {
	struct module *owner;
	live_read_fn *read;
	unsigned int id;
};

int fajita_publish_reader(const struct fajita_reader *v);
void fajita_remove_reader(const struct fajita_reader *v);
