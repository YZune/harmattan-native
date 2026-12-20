/* Use the same 6T fbdev layout for the MPI still and the X11 handoff. */
#define STRIDE_MAX 4608
static int fb_stride(int fd) {
    struct fb_var_screeninfo v = {0};
    struct fb_fix_screeninfo f = {0};
    if (fd < 0 || ioctl(fd, FBIOGET_VSCREENINFO, &v) || ioctl(fd, FBIOGET_FSCREENINFO, &f))
        return 0;
    int stride = f.line_length;
    if (v.xres != W || v.yres != H || v.bits_per_pixel != 32 || v.xoffset || v.yoffset ||
        v.red.offset != 16 || v.green.offset != 8 || v.blue.offset || stride < W * 4 ||
        stride > STRIDE_MAX || stride % 4 || f.smem_len < (unsigned)(H * stride))
        return 0;
    return stride;
}

#ifdef FAJITA_FB_ACTIVATE
/* Ask DRM fbdev to commit its existing mode. Never invent a timing or take
 * the VT back from graphics mode. Only the early 7.3.9 RAM display uses it. */
static int fb_activate_current(int fd) {
    struct fb_var_screeninfo mode = {0};
    if (ioctl(fd, FBIOGET_VSCREENINFO, &mode))
        return errno;
    if (mode.xres != W || mode.yres != H || mode.bits_per_pixel != 32 ||
        mode.xoffset || mode.yoffset || mode.red.offset != 16 ||
        mode.green.offset != 8 || mode.blue.offset)
        return EINVAL;
    mode.activate = FB_ACTIVATE_NOW | FB_ACTIVATE_FORCE;
    return ioctl(fd, FBIOPUT_VSCREENINFO, &mode) ? errno : 0;
}
#endif
