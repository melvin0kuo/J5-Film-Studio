.syntax unified
.arch armv5te
.thumb
.text
.balign 4
    b load_film_state
    b save_film_state

/*
 * r0 = settings (HEAP + 0x3200).
 * Reads 8-byte /sd0/J5FILM/STATE.BIN:
 *   "J5ST", style (0..3), grain (0..1), roll (0..3), style^grain^roll^0x5a.
 */
.thumb_func
load_film_state:
    push {r4, r5, r6, lr}
    sub sp, #16
    movs r4, r0
    movs r2, #0
    ldr r6, =0x0008284f        /* File read (0x289e). */
    bl state_open_io_close
    cmp r5, #8
    bne state_done
    ldr r0, [sp, #8]
    ldr r1, =0x5453354a        /* "J5ST" */
    cmp r0, r1
    bne state_done
    add r3, sp, #12
    ldrb r0, [r3]              /* style */
    cmp r0, #3
    bhi state_done
    ldrb r1, [r3, #1]          /* grain */
    cmp r1, #1
    bhi state_done
    ldrb r2, [r3, #2]          /* roll */
    cmp r2, #3
    bhi state_done
    ldrb r5, [r3, #3]
    eors r5, r0
    eors r5, r1
    eors r5, r2
    cmp r5, #0x5a
    bne state_done
    strb r0, [r4]
    strb r1, [r4, #1]
    strb r2, [r4, #3]
state_done:
    add sp, #16
    pop {r4, r5, r6, pc}

/*
 * r0 = settings (HEAP + 0x3200).
 * Writes 8-byte /sd0/J5FILM/STATE.BIN via O_WRONLY|O_CREAT|O_TRUNC (0x301).
 */
.thumb_func
save_film_state:
    push {r4, r5, r6, lr}
    sub sp, #16
    movs r4, r0
    ldr r0, =0x5453354a        /* "J5ST" */
    str r0, [sp, #8]
    ldrb r0, [r4]
    ldrb r1, [r4, #1]
    ldrb r2, [r4, #3]
    add r3, sp, #12
    strb r0, [r3]
    strb r1, [r3, #1]
    strb r2, [r3, #2]
    eors r0, r1
    eors r0, r2
    movs r1, #0x5a
    eors r0, r1
    strb r0, [r3, #3]
    ldr r2, =0x301
    ldr r6, =0x00082821        /* File write (0x2870). */
    bl state_open_io_close
    b state_done

/* Shared open -> read/write (r6) -> close; returns byte count (or 0 on open fail) in r5. */
.thumb_func
state_open_io_close:
    push {lr}
    movs r5, #0
    str r5, [sp, #4]
    str r5, [sp, #8]
    add r0, sp, #4
    adr r1, state_file
    ldr r3, =0x000827b9        /* File open (0x2808). */
    blx r3
    lsrs r0, r0, #28
    cmp r0, #15
    bne state_io_ret
    add r0, sp, #4
    add r1, sp, #12
    movs r2, #8
    blx r6
    movs r5, r0
    add r0, sp, #4
    ldr r3, =0x000827fd        /* File close (0x284c). */
    blx r3
state_io_ret:
    pop {pc}
.ltorg
.balign 4
state_file:
    .asciz "/sd0/J5FILM/STATE.BIN"
.balign 4
