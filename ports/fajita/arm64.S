.equ size, 24
.global _start
.type _start,%function
_start:
    mov x0, #1
    adr x1, message
    mov x2, #size
    mov x8, #64
    svc #0
    cmp x0, #size
    b.ne failed
    ldr x0, [sp]
    cmp x0, #1
    b.eq done
    adr x0, armname
    add x1, sp, #16
    ldr x2, [sp]
    add x2, x1, x2, lsl #3
    mov x8, #221
    svc #0
    neg x0, x0
    b exit
done:
    mov x0, #0
    b exit
failed:
    mov x0, #120
exit:
    mov x8, #93
    svc #0
message: .ascii "HARMATTAN_ARM64_EXEC_OK\n"
.if (. - message) != size
.error "length mismatch"
.endif
armname: .asciz "./armv7"
.section .note.GNU-stack,"",%progbits
