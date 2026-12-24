/* Shared by the viewer and the one-way USB sender. The receiver test
 * exercises the last real PNG and the first invalid index end to end. */
#ifndef FAJITA_CAPTURE_LIMITS_H
#define FAJITA_CAPTURE_LIMITS_H
#ifdef MOTION_CHECK
#define FRAME_COUNT_LIMIT 44
#else
#define FRAME_COUNT_LIMIT 40
#endif
#ifdef WITH_BILINEAR
/* Two bounded RGB rasters plus deflate and chunk overhead. */
#define FRAME_BYTES_LIMIT 9000000
#else
#define FRAME_BYTES_LIMIT 1600000
#endif
#endif
