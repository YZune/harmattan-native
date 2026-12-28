/* Enable the panel-coordinate paths only for the 6T scanout and its tests. */
#include "touch.h"
#ifdef WITH_BILINEAR
#include "bilinear.h"
#endif
#define MOTION_PANEL
#include "../../adapters/graphics/motion_grid.h"
#undef MOTION_PANEL
