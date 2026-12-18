/* The 6T product name contains a space. PR1.3 Video & TV embeds
 * QSystemDeviceInfo::model() in a SPARQL equipment IRI without escaping;
 * the N9 model name had no space. Normalize only that IRI inside the
 * original query object so the unmodified Video & TV client can query
 * Tracker. All other queries and the displayed product name stay intact. */
#include <QString>
#include <cstdio>
#include <cstdlib>
#include <dlfcn.h>

static const char SYMBOL[] = "_ZN12QSparqlQueryC1ERK7QStringNS_13StatementTypeE";

static QString normalize(const QString &query) {
    const QString prefix = QString::fromLatin1("<urn:equipment:");
    if (query.indexOf(prefix) < 0)
        return query;
    QString out;
    out.reserve(query.size());
    bool inside = false;
    bool changed = false;
    for (int i = 0; i < query.size(); ++i) {
        QChar c = query.at(i);
        if (!inside && c == QLatin1Char('<') && query.mid(i, prefix.size()) == prefix) {
            inside = true;
        } else if (inside && c == QLatin1Char('>')) {
            inside = false;
        }
        if (inside && c != QLatin1Char('<') &&
            (c.unicode() <= 0x20 || c == QLatin1Char('"') || c == QLatin1Char('{') ||
             c == QLatin1Char('}') || c == QLatin1Char('|') || c == QLatin1Char('^') ||
             c == QLatin1Char('`') || c == QLatin1Char('\\'))) {
            out += QLatin1Char('_');
            changed = true;
        } else {
            out += c;
        }
    }
    return changed ? out : query;
}

typedef void (*query_ctor)(void *, const QString &, int);

static query_ctor original_ctor() {
    static query_ctor real = NULL;
    if (real)
        return real;
    real = (query_ctor)dlsym(RTLD_NEXT, SYMBOL);
    if (!real) {
        void *lib = dlopen("libQtSparql.so.0", RTLD_LAZY | RTLD_NOLOAD);
        if (!lib)
            lib = dlopen("/usr/lib/libQtSparql.so.0", RTLD_LAZY);
        if (lib)
            real = (query_ctor)dlsym(lib, SYMBOL);
    }
    if (!real) {
        /* Returning would leave the caller with an unconstructed query. */
        fprintf(stderr, "FAJITA query: ambiguous original QSparqlQuery constructor\n");
        abort();
    }
    return real;
}

extern "C" void fajita_query_ctor(void *self, const QString &query, int type)
    __asm__("_ZN12QSparqlQueryC1ERK7QStringNS_13StatementTypeE");
extern "C" void fajita_query_forward(void *self, const void *query, int type, void *original) {
    const QString &text = *static_cast<const QString *>(query);
    query_ctor real = (query_ctor)original;
    QString fixed = normalize(text);
    real(self, fixed, type);
}

extern "C" void fajita_query_ctor(void *self, const QString &query, int type) {
    query_ctor real = original_ctor();
    QString fixed = normalize(query);
    real(self, fixed, type);
}
