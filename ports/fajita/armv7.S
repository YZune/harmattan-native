.equ size, 24
.syntax unified
.arm
.global _start
.type _start,%function
_start:
    mov r0, #1
    adr r1, message
    mov r2, #size
    mov r7, #4
    svc #0
    cmp r0, #size
    moveq r0, #0
    movne r0, #2
    mov r7, #1
    svc #0
message: .ascii "HARMATTAN_ARM32_EXEC_OK\n"
.if (. - message) != size
.error "length mismatch"
.endif
.section .note.GNU-stack,"",%progbits
