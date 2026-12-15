/* SPDX-License-Identifier: GPL-2.0-only */
#include "transport_version.h"

extern live_read_fn driver_read;

static const struct fajita_reader reader = {
	.owner = THIS_MODULE,
	.id = DRIVER_REVISION,
	.read = driver_read,
};

static int __init offer(void)
{
	return fajita_publish_reader(&reader);
}

static void __exit retire(void)
{
	fajita_remove_reader(&reader);
}

module_init(offer);
module_exit(retire);
MODULE_LICENSE("GPL");
MODULE_DESCRIPTION("One paired 6T synchronous driver read implementation");
