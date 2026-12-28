/* Two mock GBM buffers. Only the mapping can survive an acquisition. */
#include <assert.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>

enum { GL_WIDTH = 5, GL_HEIGHT = 3, PITCH = 24, ROW = GL_WIDTH*4 };
enum { DMA_BUF_SYNC_START = 0, DMA_BUF_SYNC_READ = 1, DMA_BUF_SYNC_END = 4, DMA_BUF_IOCTL_SYNC = 8 };
struct dma_buf_sync { unsigned flags; };
struct gbm_bo {
    int index;
    void *data;
    void (*destroy)(struct gbm_bo *, void *);
};
static int opened, maps, unmapped, closed, started, ended, copying, copies;
static unsigned char storage[2][PITCH*GL_HEIGHT];
enum error { OK, FD, MAP, BEGIN, END };
static enum error fail;

static int gbm_bo_get_fd(struct gbm_bo *bo) {
    if (fail == FD)
        return -1;
    ++opened;
    return 10 + bo->index;
}

static void gbm_bo_set_user_data(struct gbm_bo *bo, void *data,
                                 void (*destroy)(struct gbm_bo *, void *)) {
    assert(!bo->data && data && destroy);
    bo->data = data;
    bo->destroy = destroy;
}

static void *gbm_bo_get_user_data(struct gbm_bo *bo) { return bo->data; }

static void *map_memory(void *address, size_t length, int mode, int flags, int fd, int offset) {
    assert(!address && length == PITCH*GL_HEIGHT && mode == PROT_READ && flags == MAP_SHARED);
    assert((fd == 10 || fd == 11) && !offset);
    if (fail == MAP)
        return MAP_FAILED;
    ++maps;
    return storage[fd-10];
}

static void release_memory(void *p, size_t length) {
    assert(!copying && length == PITCH*GL_HEIGHT && (p == storage[0] || p == storage[1]));
    ++unmapped;
}

static void release_fd(int fd) {
    assert(!copying && (fd == 10 || fd == 11));
    ++closed;
}

static int synchronise(int fd, int command, struct dma_buf_sync *s) {
    assert(command == DMA_BUF_IOCTL_SYNC && (fd == 10 || fd == 11));
    if (s->flags == (DMA_BUF_SYNC_START | DMA_BUF_SYNC_READ)) {
        assert(!copying);
        if (fail == BEGIN)
            return -1;
        ++started;
        copying = fd;
        return 0;
    }
    assert(s->flags == (DMA_BUF_SYNC_END | DMA_BUF_SYNC_READ) && copying == fd);
    copying = 0;
    ++ended;
    return fail == END ? -1 : 0;
}

static void copy_row(unsigned char *dest, const unsigned char *pixels) {
    assert(copying && pixels == storage[copying-10] + (copies % GL_HEIGHT) * PITCH);
    memcpy(dest, pixels, ROW);
    ++copies;
}

#define close release_fd
#define ioctl synchronise
#define mmap map_memory
#define munmap release_memory
#include "../../../adapters/graphics/frame_map.h"

int main(void) {
    struct gbm_bo front[2] = {{.index = 0}, {.index = 1}};
    unsigned char rgb[GL_HEIGHT*ROW];
    assert(!read_frame(front, ROW-1, rgb) && !read_frame(front, ROW*2+1, rgb) && !opened);
    fail = FD;
    assert(!read_frame(front, PITCH, rgb) && !opened && !front->data);
    fail = MAP;
    assert(!read_frame(front, PITCH, rgb) && opened == 1 && closed == 1 && !front->data);
    fail = BEGIN;
    assert(!read_frame(front, PITCH, rgb) && !copies && !ended);
    fail = OK;
    for (int i = 0; i < 10; ++i) {
        int slot = i%2;
        for (int y = 0; y < GL_HEIGHT; ++y)
            memset(storage[slot]+y*PITCH, 10*i+y, ROW);
        assert(read_frame(&front[slot], PITCH, rgb));
        for (int j = 0; j < GL_HEIGHT*ROW; ++j)
            assert(rgb[j] == 10*i+j/ROW);
    }
    assert(!read_frame(front, PITCH+1, rgb));
    assert(maps == 2 && opened == 3 && started == 10 && ended == 10 && copies == 30);
    fail = END;
    assert(!read_frame(front, PITCH, rgb) && !copying && ended == 11);
    assert(!unmapped && closed == 1);
    for (int i = 0; i < 2; ++i)
        front[i].destroy(&front[i], front[i].data);
    assert(unmapped == 2 && closed == opened);
    return 0;
}
