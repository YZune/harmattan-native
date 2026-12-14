/* Use the PR1.3 native display in mcompositor. The N9 portrait view
 * has its top at X=0 and its left at Y=479. The logical UI remains
 * 480 x 854, including the original replay coordinates. */
#ifndef FAJITA_CANVAS_H
#define FAJITA_CANVAS_H
#if defined(WITH_RETAIL_UI) && !defined(WITH_MCOMPOSITOR)
#error The Harmattan desktop requires the PR1.3 compositor
#endif
#ifdef WITH_MCOMPOSITOR
#define X_SCREEN "854x480x24"
#define RASTER_LIB "/usr/lib/libfajita-raster.so"
#define RASTER_EXTRA " " RASTER_LIB
#define QT_TARGET "Default"
#define QT_ROTATION "270"
enum { CANVAS_W = 854, CANVAS_H = 480 };
#else
#define X_SCREEN "480x854x24"
#define RASTER_EXTRA ""
#define QT_TARGET "DefaultPortrait"
#define QT_ROTATION "0"
enum { CANVAS_W = 480, CANVAS_H = 854 };
#endif
#endif
