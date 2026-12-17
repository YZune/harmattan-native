/* Search replay only. Check the two original stores without writing
 * either database or sending any indexed text to the host. */
#include <sqlite3.h>
#include <stdio.h>
#include <unistd.h>

static int one_id(const char *file, const char *sql) {
    sqlite3 *db = NULL;
    sqlite3_stmt *stmt = NULL;
    int n = -1;
    if (sqlite3_open_v2(file, &db, SQLITE_OPEN_READONLY, NULL) == SQLITE_OK &&
        sqlite3_prepare_v2(db, sql, -1, &stmt, NULL) == SQLITE_OK && sqlite3_step(stmt) == SQLITE_ROW) {
        n = sqlite3_column_int(stmt, 0);
        if (sqlite3_step(stmt) != SQLITE_DONE)
            n = -1;
    }
    sqlite3_finalize(stmt);
    sqlite3_close(db);
    return n;
}

int main(int argc, char **argv) {
    (void)argv;
    if (argc != 1 || getuid() != 1000)
        return 1;
    const char *tracker = "/home/user/.cache/tracker/meta.db";
    const char *index = "/home/user/.smartsearch/vtvmc.db";
    int source = one_id(tracker, "SELECT s.ID FROM \"nfo:SoftwareApplication\" s JOIN Resource r ON r.ID=s.ID "
                                "WHERE r.Uri COLLATE BINARY='file:///usr/share/applications/calc.desktop'");
    int indexed = one_id(index, "SELECT ID FROM App WHERE FILE_PATH='/usr/share/applications/calc.desktop' "
                               "AND KEYWORDS='maths'");
    int saved = one_id(tracker, "SELECT ID FROM \"nco:PersonContact\" WHERE \"nco:nameGiven\" COLLATE BINARY='Aie'");
    int contact = one_id(index, "SELECT ID FROM Contact WHERE FIRST_NAME='Aie'");
    printf("INDEX source=%d indexed=%d saved=%d contact=%d\n", source, indexed, saved, contact);
    return source > 0 && indexed == source && saved > 0 && contact == saved && saved != source ? 0 : 2;
}
