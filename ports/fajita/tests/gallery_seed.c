/* Supply every possible position of a group of adjacent tied JPEGs. */
#include <assert.h>
#include <dirent.h>
#include <stdio.h>
#include <string.h>

struct directory {
    const char *const *files;
    int index;
    struct dirent next;
};

static struct dirent *read_name(struct directory *dir) {
    const char *name = dir->files[dir->index++];
    if (!name)
        return NULL;
    snprintf(dir->next.d_name, sizeof dir->next.d_name, "%s", name);
    return &dir->next;
}

#define DIR struct directory
#define readdir read_name
#include "../gallery_seed.h"

static int order(const char *const *names, char files[GALLERY_COUNT][GALLERY_NAME]) {
    struct directory src = {.files = names};
    return gallery_seed_order(&src, files);
}

int main(void) {
    const char *ties[] = {"Leaves.jpg", "Trees.jpg", "Water-Drops.jpg", "Feathers.jpg",
                          "Blue-Bird.jpg", "Brown-Feathers.jpg", "Autumn.jpg"};
    char items[24][32], files[GALLERY_COUNT][GALLERY_NAME];
    const char *input[35] = {".", "..", "ignore.txt"};
    for (int i = 0; i < 24; ++i)
        snprintf(items[i], sizeof items[i], "dated%02d.jpg", i);
    for (int p = 0; p <= 23; ++p) {
        for (int i = 0; i < 30; ++i)
            input[i+3] = i < p ? items[i] : i < p+7 ? ties[i-p] : items[i-7];
        assert(order(input, files));
        for (int i = 0, j = 0; i < 30; ++i)
            assert(!strcmp(files[i], (i%4 == 1 && i < 28) ? ties[i/4] : items[j++]));
    }
    input[32] = ties[0];
    assert(!order(input, files));
    input[32] = ties[6];
    input[33] = items[23];
    assert(!order(input, files));
    input[33] = NULL;
    input[32] = items[23];
    assert(!order(input, files));
    input[32] = NULL;
    assert(!order(input, files));
    input[32] = ties[6];
    input[3] = "123456789012345678901234567890123456789012345678901234567890.jpg";
    assert(!order(input, files));
}
