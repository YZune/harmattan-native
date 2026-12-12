#include <assert.h>
#include "../calibration.h"
int main(void) {
    for (int i = 0; i < 4; i++) {
        assert(label_index(nv_labels, 4, nv_labels[i]) == i);
        assert(!strncmp(nv_files[i], "/boot/modem_", 12));
    }
    assert(label_index(nv_labels, 4, "modemst1_a") == -1 && label_index(nv_labels, 4, "fsg\n") == -1 && label_index(nv_labels, 4, "userdata") == -1);
    assert(partition_name("sda1") && partition_name("sdf123"));
    assert(!partition_name("") && !partition_name("sd") && !partition_name("sda"));
    assert(!partition_name("sda0") && !partition_name("sda1234") && !partition_name("sdh1/"));
    assert(!partition_name("nvme0n1") && !partition_name("sda1\n") && !partition_name("sda01"));
    assert(!nv_size(4095) && !nv_size(4097) && !nv_size(16777216 + 512));
    assert(nv_size(4096) && nv_size(16777216));
}
