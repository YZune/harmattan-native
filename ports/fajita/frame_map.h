/* Keep each linear mapping for the lifetime of its GBM buffer. The
 * worker owns the surface and its user data. CPU access still starts
 * and ends on every acquired frame, before the buffer is released. */
struct frame_map {
    int fd;
    size_t length;
    unsigned char *pixels;
};

static void unmap_frame(struct gbm_bo *bo, void *data) {
    (void)bo;
    struct frame_map *map = data;
    munmap(map->pixels, map->length);
    close(map->fd);
    free(map);
}

static struct frame_map *map_frame(struct gbm_bo *bo, unsigned pitch) {
    if (pitch < GL_WIDTH * 4 || pitch > GL_WIDTH * 8)
        return NULL;
    size_t length = pitch * GL_HEIGHT;
    struct frame_map *map = gbm_bo_get_user_data(bo);
    if (map)
        return map->length == length ? map : NULL;
    int fd = gbm_bo_get_fd(bo);
    if (fd < 0)
        return NULL;
    void *p = mmap(NULL, length, PROT_READ, MAP_SHARED, fd, 0);
    if (p == MAP_FAILED || !(map = malloc(sizeof *map))) {
        if (p != MAP_FAILED)
            munmap(p, length);
        close(fd);
        return NULL;
    }
    *map = (struct frame_map){fd, length, p};
    gbm_bo_set_user_data(bo, map, unmap_frame);
    return map;
}

static int read_frame(struct gbm_bo *bo, unsigned pitch, unsigned char *dest) {
    struct frame_map *map = map_frame(bo, pitch);
    struct dma_buf_sync sync = {.flags = DMA_BUF_SYNC_START | DMA_BUF_SYNC_READ};
    if (!map || ioctl(map->fd, DMA_BUF_IOCTL_SYNC, &sync))
        return 0;
    for (int y = 0; y < GL_HEIGHT; ++y)
        copy_row(dest + y * GL_WIDTH * 4, map->pixels + y * pitch);
    sync.flags = DMA_BUF_SYNC_END | DMA_BUF_SYNC_READ;
    return !ioctl(map->fd, DMA_BUF_IOCTL_SYNC, &sync);
}
