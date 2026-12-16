/* The first MPI image and its PR1.3 JPEG library are in the initramfs.
 * Decode once as the desktop user. Only a RAM file crosses the ABI. */
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>
#include <jpeglib.h>
#include "touch.h"

int main(int argc, char **argv) {
    if (argc != 2 || getuid() != 1000)
        return 1;
    int fd = atoi(argv[1]);
    FILE *file = fopen("/usr/share/MProgressIndicator/themes/custom/nokia-logo.jpg", "rb");
    if (!file || fd < 3)
        return 2;
    struct jpeg_decompress_struct jpeg;
    struct jpeg_error_mgr error;
    jpeg.err = jpeg_std_error(&error);
    jpeg_create_decompress(&jpeg);
    jpeg_stdio_src(&jpeg, file);
    if (jpeg_read_header(&jpeg, TRUE) != JPEG_HEADER_OK ||
        jpeg.image_width != HEIGHT || jpeg.image_height != WIDTH)
        return 3;
    jpeg.out_color_space = JCS_RGB;
    if (!jpeg_start_decompress(&jpeg) || jpeg.output_components != 3)
        return 4;
    while (jpeg.output_scanline < jpeg.output_height) {
        JSAMPLE row[HEIGHT * 3], *line = row;
        if (jpeg_read_scanlines(&jpeg, &line, 1) != 1 || write(fd, row, sizeof row) != sizeof row)
            return 5;
    }
    int complete = jpeg_finish_decompress(&jpeg) && !error.num_warnings;
    jpeg_destroy_decompress(&jpeg);
    fclose(file);
    close(fd);
    return complete ? 0 : 6;
}
