/* PR1.3 uses a peer-to-peer D-Bus transport for queries. Match the
 * listener to a descriptor in the original session job, without making
 * a second client connection or reading any query text. */
static int owns_search_socket(int pid, unsigned long inode) {
    char path[64];
    snprintf(path, sizeof path, "/proc/%d/fd", pid);
    DIR *dir = opendir(path);
    if (!dir)
        return 0;
    struct dirent *entry;
    int found = 0;
    while ((entry = readdir(dir))) {
        struct stat st;
        if (!fstatat(dirfd(dir), entry->d_name, &st, 0) && S_ISSOCK(st.st_mode) && st.st_ino == inode) {
            found = 1;
            break;
        }
    }
    closedir(dir);
    return found;
}

static int search_index_ready(void) {
    struct stat trie;
    /* The empty trie has an eight-byte header. */
    return !lstat("/home/user/.smartsearch/search_basic.ln", &trie) &&
           S_ISREG(trie.st_mode) && trie.st_uid == 1000 && trie.st_size > 8;
}

static void report_search_peer(int pid, const char *phase) {
    FILE *f = fopen("/proc/net/unix", "re");
    char line[512];
    unsigned long inode;
    int listeners = 0, peers = 0;
    if (f) {
        while (fgets(line, sizeof line, f)) {
            unsigned flags, type, state;
            int end = 0;
            if (sscanf(line, "%*s %*x %*x %x %x %x %lu @/tmp/smartsearch-p2p%n",
                       &flags, &type, &state, &inode, &end) == 4 &&
                end && line[end] == '\n' && type == 1 && owns_search_socket(pid, inode)) {
                listeners += flags == 0x10000 && state == 1;
                peers += state == 3;
            }
        }
        fclose(f);
    }
    struct stat db;
    int indexed = search_index_ready();
    int tracker = !lstat("/home/user/.cache/tracker/meta.db", &db) &&
                  S_ISREG(db.st_mode) && db.st_uid == 1000 && db.st_size > 0;
    say("SEARCH phase=%s pid=%d listener=%d peers=%d tracker=%d indexed=%d\n",
        phase, pid, listeners, peers, tracker, indexed);
}
