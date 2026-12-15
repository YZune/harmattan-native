/* Exercise the driver callback without starting an X server. */
#include <assert.h>
#include <stddef.h>

typedef void *pointer;
typedef void *OSTimePtr;
typedef int *ScreenPtr;
typedef void (*BlockHandlerProcPtr)(pointer, OSTimePtr, pointer);
typedef void (*WakeupHandlerProcPtr)(pointer, int, pointer);
enum { TRUE = 1 };

static int noRRExtension, queries;
static BlockHandlerProcPtr pending;
static pointer owner;
static void NoopDDA(void) {}

static int RegisterBlockAndWakeupHandlers(BlockHandlerProcPtr block, WakeupHandlerProcPtr wake,
                                         pointer data)
{
    assert(!pending && wake == (WakeupHandlerProcPtr)NoopDDA);
    pending = block;
    owner = data;
    return TRUE;
}

static void RemoveBlockAndWakeupHandlers(BlockHandlerProcPtr block, WakeupHandlerProcPtr wake,
                                         pointer data)
{
    if (pending == block && wake == (WakeupHandlerProcPtr)NoopDDA && owner == data)
        pending = NULL;
}

static int RRGetInfo(ScreenPtr screen, int force)
{
    assert(!pending && screen == owner && force == TRUE);
    ++queries;
    return TRUE;
}

#include "../dummy_randr.h"

int main(void)
{
    int screen, other;
    dummy_schedule_randr(&screen);
    assert(pending && queries == 0);
    dummy_cancel_randr(&other);
    assert(pending);
    pending(owner, NULL, NULL);
    assert(!pending && queries == 1);
    dummy_cancel_randr(&screen);

    dummy_schedule_randr(&screen);
    dummy_cancel_randr(&screen);
    assert(!pending && queries == 1);

    noRRExtension = TRUE;
    dummy_schedule_randr(&screen);
    pending(owner, NULL, NULL);
    assert(!pending && queries == 1);
}
