/* PR1.3 Xorg 1.9.5, xf86-video-dummy 0.3.4. Included by dummy_driver.c. */
#include <globals.h>
#include <randrstr.h>
#ifdef SHARED_SCREEN
#include "dummy_screen.h"
#endif

static void DUMMYBlockHandler(pointer data, OSTimePtr timeout, pointer readmask);

static void dummy_cancel_randr(ScreenPtr screen)
{
    RemoveBlockAndWakeupHandlers(DUMMYBlockHandler, (WakeupHandlerProcPtr)NoopDDA, screen);
}

static void DUMMYBlockHandler(pointer data, OSTimePtr timeout, pointer readmask)
{
    ScreenPtr screen = data;
    (void)timeout;
    (void)readmask;
    dummy_cancel_randr(screen);
#ifdef SHARED_SCREEN
    dummy_screen_init(screen);
#endif
    if (!noRRExtension)
        RRGetInfo(screen, TRUE);
}

/* CreateWindow is too early for RandR. On the first trip through the
 * dispatch loop the root is ready, but mcompositor has not yet selected
 * StructureNotifyMask. Finish the RandR 1.0 probe in that interval. */
static void dummy_schedule_randr(ScreenPtr screen)
{
    RegisterBlockAndWakeupHandlers(DUMMYBlockHandler, (WakeupHandlerProcPtr)NoopDDA, screen);
}
