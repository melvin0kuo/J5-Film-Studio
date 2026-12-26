.syntax unified
.arch armv5te
.thumb
.text
.global film_helper
.thumb_func
film_helper:
    push {r1, r3, r4, lr}
    ldr r0, [r7, #44]
    ldr r1, native_slot_zero
    cmp r0, r1
    bne replay
    ldrb r0, [r7]
    cmp r0, #0
    bne replay
    movs r0, #32
    ldrb r0, [r7, r0]
    cmp r0, #0
    bne replay
    adr r1, warm_matrix
    movs r3, r7
    adds r3, #2
    movs r4, #9
copy_matrix:
    ldrh r0, [r1]
    strh r0, [r3]
    adds r1, #2
    adds r3, #2
    subs r4, #1
    bne copy_matrix
    movs r0, #1
    strb r0, [r7]
replay:
    pop {r1, r3, r4}
    pop {r0}
    mov lr, r0
    ldr r0, [r5]
    movs r2, r7
    bx lr
.balign 4
native_slot_zero:
    .word 0x015a0df0
warm_matrix:
    .short 16257, 478, 48
    .short 139, 16192, 53
    .short 137, 462, 15457
