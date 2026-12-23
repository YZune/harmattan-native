/* The two fixed system_b ranges never overlap. The 4 KiB envelope
 * header and any final zero padding are inside this limit. */
#ifndef FAJITA_PACK_LIMITS_H
#define FAJITA_PACK_LIMITS_H
enum { SYSTEM_BANK_BYTES = 128u << 20, DESKTOP_WIRE = SYSTEM_BANK_BYTES - 4096,
       RAM_DESKTOP_WIRE = 144u << 20, DESKTOP_RAW = 320u << 20 };
#endif
