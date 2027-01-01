/* Only for the 7.3.9 Desktop replay. The original Gallery orders by
 * creation time alone. Keep the seven JPEGs without an EXIF date apart
 * in the file miner's input, retaining discovery order within each group.
 * The caller still copies every byte and sets the factory timestamps. */
enum { GALLERY_COUNT = 30, GALLERY_NAME = 64 };

/* These are the seven equal-date files, in the observed Tracker resource
 * order from the original successful Gallery captures. */
static const char *const undated[] = {
    "Autumn.jpg", "Blue-Bird.jpg", "Brown-Feathers.jpg", "Feathers.jpg",
    "Leaves.jpg", "Trees.jpg", "Water-Drops.jpg"
};
enum { GALLERY_TIED = sizeof undated / sizeof *undated };
#define GALLERY_WAITING "/home/user/MyDocs/.gallery-pending"
#define GALLERY_PICTURES "/home/user/MyDocs/Pictures"

#ifndef __cplusplus
static int gallery_tie(const char *file) {
    int i = 0;
    while (i < GALLERY_TIED && strcmp(file, undated[i]))
        ++i;
    return i;
}

static int gallery_seed_order(DIR *source, char files[GALLERY_COUNT][GALLERY_NAME]) {
    const int tied = GALLERY_TIED;
    unsigned seen = 0;
    int next = 0, plain = 0;
    struct dirent *entry;
    while ((entry = readdir(source))) {
        const char *file = entry->d_name;
        const char *suffix = strrchr(file, '.');
        if (!suffix || strcmp(suffix, ".jpg"))
            continue;
        if (strlen(file) >= GALLERY_NAME)
            return 0;
        int i = gallery_tie(file);
        int slot;
        if (i < tied) {
            if (seen & (1u << i))
                return 0;
            seen |= 1u << i;
            slot = 4 * plain++ + 1;
        } else {
            /* Slots 1, 5, ... 25 are reserved for the tied group. */
            if (next < 4 * tied && next % 4 == 1)
                ++next;
            slot = next++;
        }
        if (slot >= GALLERY_COUNT)
            return 0;
        strcpy(files[slot], file);
    }
    return plain == tied && next == GALLERY_COUNT;
}
#endif
