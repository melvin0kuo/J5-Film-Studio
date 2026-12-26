.syntax unified
.arch armv5te
.thumb
.text
.balign 4
    b load_hwpc_table
    b fast_grain_loop

/*
 * EXPEED 5A Hardware Picture Control Table Loader (0x4564 bytes = 17,764 B).
 * Args: r0 = style (0..11), r1 = hwpc_buf (18 KB dedicated RAM slot).
 * Tag byte at [hwpc_buf + 0x4564] caches the loaded style (0xff = none/stock).
 */
.thumb_func
load_hwpc_table:
    push {r4, r5, r6, r7, lr}
    sub sp, #36                /* +0..7: handle, +8..31: path */
    movs r4, r0                /* style (0..11) */
    movs r5, r1                /* hwpc_buf */
    ldr r7, =0x4564            /* 17,764 bytes */

    cmp r4, #11
    bhi hwpc_clear
    movs r0, #1
    lsls r0, r0, r4
    ldr r1, =0x4c1             /* skip 0=Original, 6=Tri-X, 7=HP5, 10=Acros */
    tst r0, r1
    bne hwpc_clear

    ldrb r0, [r5, r7]
    cmp r0, r4
    beq hwpc_ok

    adr r0, hwpc_path_tpl
    add r1, sp, #8
    ldmia r0!, {r2, r3, r6}
    stmia r1!, {r2, r3, r6}
    ldmia r0!, {r2, r3, r6}
    stmia r1!, {r2, r3, r6}
    adds r0, r4, #1            /* 2..12 */
    movs r2, #'0'
    cmp r0, #10
    blo hwpc_ones
    subs r0, #10
    movs r2, #'1'
hwpc_ones:
    adds r0, #'0'
    add r1, sp, #8
    strb r2, [r1, #17]
    strb r0, [r1, #18]

    movs r0, #0
    str r0, [sp]
    str r0, [sp, #4]
    mov r0, sp
    add r1, sp, #8
    movs r2, #0
    ldr r3, =0x000827b9        /* File open */
    blx r3
    movs r1, #0xf
    lsls r1, r1, #28
    cmp r0, r1
    bne hwpc_clear

    mov r0, sp
    movs r1, r5
    movs r2, r7
    ldr r3, =0x0008284f        /* File read */
    blx r3
    movs r6, r0
    mov r0, sp
    ldr r3, =0x000827fd        /* File close */
    blx r3
    cmp r6, r7
    bne hwpc_clear

    strb r4, [r5, r7]
    ldr r3, =0x000800e8        /* clean_dcache so EXPEED 5A DMA sees RAM table! */
    blx r3
hwpc_ok:
    movs r0, #1
    b hwpc_ret

hwpc_clear:
    movs r0, #0xff
    strb r0, [r5, r7]
    movs r0, #0
hwpc_ret:
    add sp, #36
    pop {r4, r5, r6, r7, pc}

/*
 * Fast cache-line-skipping YVYU luma grain (~150ms on 20MP, 0ms when grain == 0).
 * Args: r0 = yuv_buf, r1 = byte_len, r2 = grain (0..3), r3 = shots_seed
 * Returns: r0 = 1 if modified, 0 if skipped.
 */
.thumb_func
fast_grain_loop:
    push {r4, r5, r6, r7, lr}
    cmp r2, #0
    beq fg_skip
    cmp r2, #3
    bhi fg_skip
    movs r4, r0                /* yuv_ptr */
    subs r6, r2, #1            /* shift: 0=FINE (+-7), 1=MED (+-14), 2=HIGH (+-28) */
    subs r1, #16
    adds r5, r4, r1            /* end pointer */
    ldr r2, =0x9e3779b9
    muls r3, r2, r3
    eors r3, r4
    eors r3, r2
    cmp r3, #0
    bne fg_mask
    movs r3, #1
fg_mask:
    movs r2, #7
fg_lp:
    lsls r0, r3, #13
    eors r3, r0
    lsrs r0, r3, #17
    eors r3, r0
    lsls r0, r3, #5
    eors r3, r0
    movs r0, r3
    lsrs r1, r3, #3
    ands r0, r2
    ands r1, r2
    subs r0, r0, r1
    lsls r0, r0, r6
    ldrb r1, [r4]
    adds r0, r0, r1
    bpl fg0_hi
    movs r0, #0
fg0_hi:
    cmp r0, #255
    bls fg0_st
    movs r0, #255
fg0_st:
    strb r0, [r4]
    lsrs r0, r3, #6
    lsrs r1, r3, #9
    ands r0, r2
    ands r1, r2
    subs r0, r0, r1
    lsls r0, r0, r6
    ldrb r1, [r4, #4]
    adds r0, r0, r1
    bpl fg1_hi
    movs r0, #0
fg1_hi:
    cmp r0, #255
    bls fg1_st
    movs r0, #255
fg1_st:
    strb r0, [r4, #4]
    movs r0, #0x7e
    lsrs r1, r3, #12
    ands r1, r0
    adds r1, #64
    adds r4, r4, r1
    cmp r4, r5
    blo fg_lp
    movs r0, #1
    pop {r4, r5, r6, r7, pc}
fg_skip:
    movs r0, #0
    pop {r4, r5, r6, r7, pc}

.ltorg
.balign 4
hwpc_path_tpl:
    .asciz "/sd0/J5FILM/HWPC/00.BIN"
.balign 4
