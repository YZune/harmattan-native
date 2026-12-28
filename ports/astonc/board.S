/* SPDX-License-Identifier: GPL-2.0-only */
/* A writable template inside the loaded Image, independent of its final BSS. */
.section .data,"aw",%progbits
.balign 4096
.global astonc_dtb
.type astonc_dtb,%object
astonc_dtb:
.incbin "astonc.dtb"
.size astonc_dtb, . - astonc_dtb
.section .note.GNU-stack,"",%progbits
