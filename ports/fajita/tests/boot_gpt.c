/* Synthetic GPT in a temporary file, constructed separately with Python. */
#define _POSIX_C_SOURCE 200809L
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/stat.h>
#include "../boot_gpt.h"

int main(int argc, char **argv) {
    struct boot_gpt g;
    struct stat st;
    assert(argc == 4 && !stat(argv[1], &st) && S_ISREG(st.st_mode));
    FILE *in = fopen(argv[1], "rb");
    assert(in && gpt_crc("123456789", 9) == 0xcbf43926);
    int rc = gpt_load(fileno(in), st.st_size, atoi(argv[2]), &g);
    assert(!fclose(in));
    if (rc != atoi(argv[3])) {
        fprintf(stderr, "Unexpected GPT result %d, expected %s\n", rc, argv[3]);
        return 2;
    }
    if (!rc) {
        assert(g.boot[0] == 1 && g.boot[1] == 2);
        assert(gpt_entry(&g, 1)[GPT_ATTR] == 63 && gpt_entry(&g, 2)[GPT_ATTR] == 58);
    }
    return 0;
}
