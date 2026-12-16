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
