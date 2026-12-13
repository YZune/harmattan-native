/* PR1.3 dbus-daemon only supports exact service names and '*'. The
 * unmodified music app would take an unbounded sequence of random names
 * here. Use a small pool of private, well-formed MAFW list IDs on the
 * session bus. A single music-suite owns the active playback queue. */
#include <QString>
#include <QAtomicInt>
#include <stdlib.h>

__attribute__((constructor)) static void local_only() { unsetenv("LD_PRELOAD"); }

class MafwPlaylist {
public:
    static QString getNewPlaylistId();
};

QString MafwPlaylist::getNewPlaylistId() {
    static QAtomicInt next(0);
    unsigned slot = static_cast<unsigned>(next.fetchAndAddRelaxed(1)) % 16;
    return QLatin1String(PLAYLIST_STEM) + QString::number(slot, 16);
}
