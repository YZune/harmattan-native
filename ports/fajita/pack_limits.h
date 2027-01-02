/* The two legacy and two OverlayFS ranges in system_b never overlap. The 4 KiB envelope
 * header and any final zero padding are inside this limit. */
#ifndef FAJITA_PACK_LIMITS_H
#define FAJITA_PACK_LIMITS_H
#define RETAIL_OFFSET(bank) ((bank) == 0 ? 0u : 2u * SYSTEM_BANK_BYTES + ((bank) - 2u) * RETAIL_BANK_BYTES)
enum { SYSTEM_BANK_BYTES = 128u << 20, RETAIL_BANK_BYTES = 640u << 20,
       DESKTOP_WIRE = SYSTEM_BANK_BYTES - 4096,
       RAM_DESKTOP_WIRE = 144u << 20, DESKTOP_RAW = 320u << 20 };
#endif
