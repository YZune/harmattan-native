/* This port's Shanghai zone has a fixed +08:00 offset in 2025..2037.
 * Stay below the ARM32 time_t limit, including the rest of the session. */
#ifndef FAJITA_CIVIL_H
#define FAJITA_CIVIL_H
#include <stdint.h>
#include <time.h>

enum { YEAR, MONTH, DAY, HOUR, MINUTE, FIELDS };
struct civil_time { int field[FIELDS]; };

static inline int month_days(int year, int month) {
    static const int days[] = {31,28,31,30,31,30,31,31,30,31,30,31};
    return days[month-1] + (month == 2 && year % 4 == 0);
}

static inline int session_time(uint32_t utc) {
    return utc >= 1735660800U && utc < 2145888000U;  /* local midnight boundaries */
}

static inline void civil_from_utc(struct civil_time *out, uint32_t utc) {
    time_t local = (time_t)(session_time(utc) ? utc : 1735660800U) + 8*3600;
    struct tm t;
    gmtime_r(&local, &t);
    out->field[YEAR] = 1900 + t.tm_year;
    out->field[MONTH] = 1 + t.tm_mon;
    out->field[DAY] = t.tm_mday;
    out->field[HOUR] = t.tm_hour;
    out->field[MINUTE] = t.tm_min;
}

static inline uint32_t civil_to_utc(const struct civil_time *in) {
    const int *v = in->field;
    if (v[YEAR] < 2025 || v[YEAR] > 2037 || v[MONTH] < 1 || v[MONTH] > 12 ||
        v[DAY] < 1 || v[DAY] > month_days(v[YEAR], v[MONTH]) ||
        v[HOUR] < 0 || v[HOUR] > 23 || v[MINUTE] < 0 || v[MINUTE] > 59)
        return 0;
    unsigned days = v[DAY] - 1;
    for (int year = 2025; year < v[YEAR]; ++year)
        days += 365 + (year % 4 == 0);
    for (int month = 1; month < v[MONTH]; ++month)
        days += month_days(v[YEAR], month);
    return 1735660800U + 86400U*days + 3600U*v[HOUR] + 60U*v[MINUTE];
}

static inline void civil_step(struct civil_time *in, int row, int by) {
    if (row < 0 || row >= FIELDS || (by != -1 && by != 1) || !civil_to_utc(in))
        return;
    int *v = in->field;
    const int low[] = {2025,1,1,0,0};
    const int high[] = {2037,12,month_days(v[YEAR], v[MONTH]),23,59};
    v[row] += by;
    if (v[row] > high[row])
        v[row] = low[row];
    if (v[row] < low[row])
        v[row] = high[row];
    int maxday = month_days(v[YEAR], v[MONTH]);
    if (v[DAY] > maxday)
        v[DAY] = maxday;
}
#endif
