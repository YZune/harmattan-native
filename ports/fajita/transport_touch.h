/* SPDX-License-Identifier: GPL-2.0-only */
static int rmi_i2c_read_block(struct rmi_transport_dev *xport, u16 addr,
			      void *buf, size_t len)
{
	int rc;

	mutex_lock(&reader_lock);
	rc = readers[active_id]->read(xport, addr, buf, len);
	reader_done(rc != 0);
	return rc;
}

/* Use the same read-only descriptor as the RMI enumeration path.
 * Never consume or synthesize touch reports. */
static bool check_device(struct i2c_client *client)
{
	struct rmi_i2c_xport *rmi = i2c_get_clientdata(client);
	u8 descriptor[RMI_PDT_ENTRY_SIZE];

	return rmi && rmi->client == client && rmi->xport.ops &&
		rmi->xport.ops->read_block == rmi_i2c_read_block &&
		!rmi->xport.ops->read_block(&rmi->xport, PDT_START_SCAN_LOCATION,
					  descriptor, sizeof(descriptor)) &&
		descriptor[5] && descriptor[5] != 0xff;
}
