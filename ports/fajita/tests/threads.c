/* Emit two real v2 packets from the test's private, synthetic procfs. */
#define _GNU_SOURCE
#include <assert.h>
#include <fcntl.h>
#include <stdio.h>
#include <unistd.h>
#include "../battery.h"
#include "../sysread.h"
#define WITH_THREADS 1
#define PERF_ROOT "."
#define RUN_ID "HT60000000001"
#define say(...) fprintf(stderr, __VA_ARGS__)
static long performance_utc = 1800000000, last_power_ms = 8800, now = 9000;
static int renderer;
static struct reading last_power = {55, 4000000, -500000, 312, 0};
static long ms(void) { return now; }
#include "../performance.h"

int main(void) {
    performance_screen("LOCK visible=0 opens=1 closes=1\n");
    performance_poll(1, 10, 11, 12, 13);
    FILE *f = fopen("proc/10/task/10/schedstat", "w");
    assert(f && fprintf(f, "350000000 60000000 27\n") > 0 && !fclose(f));
    now += 1000;
    performance_poll(1, 10, 11, 12, 13);
    performance_end();
}
