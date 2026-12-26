.syntax unified
.arch armv5te
.thumb
.text
.balign 4

/*
 * M-Film 1.5 KB L1-Cache-Locked YVYU LUT + Fused 100% 2x1 Clumped Film Grain Engine.
 * Args: r0 = yuv_buf, r1 = byte_len (4B aligned), r2 = scratch_buf (32 KB),
 *       r3 = (lut_level << 16) | (grain_mask << 8) | style
 * Returns: r0 = 1 if modified, 0 if skipped (no LUT and grain == 0).
 */
.thumb_func
apply_mfilm_lut:
    push {r4, r5, r6, r7, lr}
    sub sp, #48                /* +0..7: handle, +8..31: path, +32: yuv_buf, +36: byte_len, +40: grain_mask, +44: lut_off */
    str r0, [sp, #32]
    str r1, [sp, #36]
    movs r5, r2                /* r5 = scratch_buf */
    lsrs r0, r3, #16
    lsls r0, r0, #8            /* lut_off = lut_level * 0x600 */
    str r0, [sp, #44]
    lsls r0, r3, #16
    lsrs r0, r0, #24           /* grain_mask */
    str r0, [sp, #40]
    lsls r4, r3, #24
    lsrs r4, r4, #24           /* style (0..11) */

    /* Check if this style uses a .LUT file (skip 0=Original, 6=Tri-X, 7=HP5, 10=Acros). */
    cmp r4, #11
    bhi lut_no_file
    movs r0, #1
    lsls r0, r0, r4
    ldr r1, =0x4c1             /* bits 0, 6, 7, 10 */
    tst r0, r1
    bne lut_no_file

    /* Copy 24-byte path "/sd0/J5FILM/LUTS/00.LUT\0" to sp+8 and patch digits at +17,+18. */
    adr r0, lut_path_tpl
    add r1, sp, #8
    ldmia r0!, {r2, r3, r6}
    stmia r1!, {r2, r3, r6}
    ldmia r0!, {r2, r3, r6}
    stmia r1!, {r2, r3, r6}
    adds r4, #1                /* 2..12 */
    movs r0, #'0'
    cmp r4, #10
    blo lut_ones
    subs r4, #10
    movs r0, #'1'
lut_ones:
    adds r4, #'0'
    add r1, sp, #8
    strb r0, [r1, #17]
    strb r4, [r1, #18]

    /* Open, read 0x600 (1,536 B), close. */
    movs r0, #0
    str r0, [sp]
    str r0, [sp, #4]
    mov r0, sp
    add r1, sp, #8
    movs r2, #0
    ldr r3, =0x000827b9        /* File open (0x2808) */
    blx r3
    asrs r0, r0, #28
    adds r0, #1                /* 0xf0000000 -> -1 + 1 == 0 */
    bne lut_no_file

    mov r0, sp
    movs r1, r5
    movs r7, #0x18
    lsls r7, r7, #8            /* r7 = 0x1800 = 6,144 B (4 tiers x 1.5 KB) */
    movs r2, r7
    ldr r3, =0x0008284f        /* File read (0x289e) */
    blx r3
    movs r6, r0
    mov r0, sp
    ldr r3, =0x000827fd        /* File close (0x284c) */
    blx r3
    cmp r6, r7
    bne lut_no_file
    ldr r0, [sp, #44]          /* lut_level * 0x600 */
    adds r5, r5, r0
    b lut_run_arm

lut_no_file:
    /* No .LUT applied: if grain_mask == 0, return 0 directly; else build 1.5 KB identity table! */
    ldr r0, [sp, #40]
    cmp r0, #0
    bne lut_make_id
    b lut_ret
lut_make_id:
    movs r0, #0
    movs r1, #4
    lsls r1, r1, #8            /* 0x400 */
    adds r2, r5, r1            /* chroma_v */
    lsrs r1, r1, #2            /* 0x100 */
    adds r3, r2, r1            /* chroma_u */
lut_id_lp:
    lsls r4, r0, #2
    str r0, [r5, r4]
    strb r0, [r2, r0]
    strb r0, [r3, r0]
    adds r0, #1
    cmp r0, #255
    bls lut_id_lp

lut_run_arm:
    /* Resolve settings pointer for full-size 20MP JPEGs (>= 4 MB):
     * 1) Deduplicate RAW+JPG Call #2 (NEF embedded preview transcoded from Call #1)
     *    via a 16-pixel L1 Y-channel fingerprint (survives lossy JPEG Fine decode!).
     * 2) Drive the direct-to-DRAM 16-step amber progress bar. */
    movs r6, #0                /* r6 = settings (or 0 if < 4 MB / uninitialized) */
    ldr r0, [sp, #36]          /* byte_len */
    lsrs r1, r0, #22           /* >= 4 MB? */
    beq lut_fp_done
    ldr r1, =0x8092e988
    ldr r1, [r1]
    cmp r1, #0
    beq lut_fp_done
    ldr r2, =0x00fe6fe4
    cmp r1, r2
    beq lut_fp_done
    movs r2, #0x32
    lsls r2, r2, #8
    adds r6, r1, r2            /* r6 = settings (HEAP + 0x3200) */

    /* Check 16-pixel post-LUT Y fingerprint if [settings + 62] == 1. */
    movs r1, #62
    ldrb r2, [r6, r1]
    cmp r2, #1
    bne lut_fp_done
    ldr r0, [sp, #32]          /* yuv_buf */
    ldr r1, [sp, #36]          /* byte_len */
    lsrs r1, r1, #5            /* stride = (byte_len / 32) & ~3 (top/mid 50%, away from date stamp) */
    lsrs r1, r1, #2
    lsls r1, r1, #2
    movs r2, #0                /* l1_sum = 0 */
    movs r3, #0                /* i = 0..15 */
    movs r7, r6
    adds r7, #64               /* &settings[64] = last_post_Y[0..15] */
lut_fp_cmp_lp:
    adds r0, r0, r1
    ldrb r4, [r0]              /* cur Y */
    str r1, [sp]               /* borrow sp+0 (handle no longer needed) */
    ldrb r1, [r7, r3]          /* saved post-LUT Y */
    subs r4, r4, r1
    bpl lut_fp_abs
    rsbs r4, r4, #0
lut_fp_abs:
    adds r2, r2, r4
    ldr r1, [sp]
    adds r3, #1
    cmp r3, #16
    blo lut_fp_cmp_lp

    cmp r2, #96                /* L1 diff <= 96 (avg <= 6/px) -> Call #2 NEF re-encode! */
    bhi lut_fp_done
    movs r1, #62
    movs r0, #0
    strb r0, [r6, r1]          /* Consume one-shot match so next photo always runs! */
    b lut_ret                  /* Return 0 -> 0 ms skip, NEF matches JPG 100%! */

lut_fp_done:
    ldr r0, [sp, #32]          /* cur_ptr = yuv_buf */
    ldr r7, [sp, #36]          /* byte_len */
    adds r7, r0, r7            /* total_end = yuv_buf + byte_len */
    ldr r1, [sp, #36]
    lsrs r1, r1, #4            /* chunk_len = (byte_len / 16) & ~3 */
    lsrs r1, r1, #2
    lsls r1, r1, #2
    bne lut_chunk_ok
    movs r1, #4
lut_chunk_ok:
    str r1, [sp, #36]          /* [sp+36] = chunk_len */
    str r7, [sp, #44]          /* [sp+44] = total_end */
    movs r7, #1                /* step = 1..16 */

lut_step_loop:
    cmp r6, #0
    beq lut_no_prog_st
    push {r0}
    movs r0, r7                /* step = 1..16 */
    ldr r3, =HUD_PROGRESS_FN
    blx r3
    pop {r0}
lut_no_prog_st:
    ldr r1, [sp, #36]          /* chunk_len */
    adds r1, r0, r1            /* chunk_end = cur_ptr + chunk_len */
    ldr r3, [sp, #44]          /* total_end */
    cmp r7, #16
    bhs lut_last_chunk
    cmp r1, r3
    blo lut_do_chunk
lut_last_chunk:
    movs r1, r3
lut_do_chunk:
    movs r2, r5                /* y_split (1,024 B) */
    ldr r4, [sp, #40]          /* grain_mask (0, 7, 15, 31) */
    .balign 4
    bx pc
    nop
.arm
    stmfd sp!, {r4-r11, lr}
    add r3, r2, #0x400         /* chroma_v = y_split + 0x400 */
    mov lr, r4                 /* lr = grain_mask */
    add r11, r3, #0x100        /* r11 = chroma_u */
    orr r12, r0, #0x37         /* non-zero PRNG seed */
lal_px:
    ldr r4, [r0]
    and r5, r4, #0xff          /* Y0 */
    and r6, r4, #0xff00        /* V << 8 */
    and r7, r4, #0xff0000      /* Y1 << 16 */
    mov r8, r4, lsr #24        /* U */

    ldr r9, [r2, r5, lsl #2]   /* [0 | split_u | split_v | y_curve(Y0)] */
    ldrb r7, [r2, r7, lsr #14] /* Y1' = y_curve(Y1)  (<<16 >>14 = <<2!) */
    and r5, r9, #0xff          /* Y0' = y_curve(Y0) */

    /* Fused 100% 2x1 clumped organic film grain (fast-skip all 14 insns when lr == 0!) */
    cmp lr, #0
    beq lal_nograin
    eor r12, r12, r12, lsl #13
    eor r12, r12, r12, lsr #17
    eor r12, r12, r12, lsl #5
    and r10, r12, lr
    and r4, lr, r12, lsr #6
    subs r10, r10, r4
    adds r5, r5, r10
    movlt r5, #0
    cmp r5, #255
    movgt r5, #255
    adds r7, r7, r10
    movlt r7, #0
    cmp r7, #255
    movgt r7, #255

lal_nograin:
    /* Chroma V & U are pre-clamped at bake time so cv+sv and cu+su never overflow 0..255! */
    ldrb r6, [r3, r6, lsr #8]
    mov r10, r9, lsl #16
    add r6, r6, r10, asr #24

    ldrb r8, [r11, r8]
    mov r10, r9, lsl #8
    add r8, r8, r10, asr #24

    orr r4, r5, r6, lsl #8
    orr r4, r4, r7, lsl #16
    orr r4, r4, r8, lsl #24
    str r4, [r0], #4
    cmp r0, r1
    blo lal_px
lal_done:
    ldmfd sp!, {r4-r11, lr}
    add r3, pc, #1
    bx r3
.thumb
    ldr r3, [sp, #44]          /* total_end */
    cmp r0, r3
    bhs lut_all_done
    adds r7, #1
    b lut_step_loop
lut_all_done:
    /* Save 16 post-LUT Y pixels for RAW+JPG Call #2 deduplication (when r6 = settings != 0). */
    cmp r6, #0
    beq lut_ok_ret
    ldr r0, [sp, #32]          /* yuv_buf */
    ldr r1, [sp, #44]          /* total_end */
    subs r1, r1, r0            /* byte_len */
    lsrs r1, r1, #5
    lsrs r1, r1, #2
    lsls r1, r1, #2            /* stride = (byte_len / 32) & ~3 */
    movs r3, #0
    movs r7, r6
    adds r7, #64               /* &settings[64] */
lut_fp_save_lp:
    adds r0, r0, r1
    ldrb r4, [r0]
    strb r4, [r7, r3]
    adds r3, #1
    cmp r3, #16
    blo lut_fp_save_lp
    movs r1, #62
    movs r0, #1
    strb r0, [r6, r1]          /* settings[62] = 1 (fingerprint valid) */
lut_ok_ret:
    movs r0, #1
lut_ret:
    add sp, #48
    pop {r4, r5, r6, r7, pc}

.ltorg
.balign 4
lut_path_tpl:
    .asciz "/sd0/J5FILM/LUTS/00.LUT"
.balign 4
