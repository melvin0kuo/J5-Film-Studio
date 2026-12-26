.syntax unified
.arch armv5te
.thumb
.text
.balign 4
    b hud_pre_swap_hook
    b hud_draw_progress_direct

/*
 * =========================================================================
 * Entry 0 (HUD_ARENA + 0): Real eglSwapBuffers Pre-TranslateData LiveView HUD
 * Hooked at file 0x13004a (rt 0x001afffa), replacing `bl #0x001aff40`.
 * Arg: r0 = GuiCtx (must be preserved and passed to stock 0x001aff40!).
 * Draws a 112x16 top-center pill at (304, 6) showing active film + shots
 * ("EKTR 05/12") or " FILM OFF " whenever panel_active == 0 & lv_active == 1.
 * =========================================================================
 */
.thumb_func
hud_pre_swap_hook:
    push {r0, r4, r5, r6, r7, lr}
    ldr r0, =0x8092c9bc
    ldr r0, [r0]
    cmp r0, #0
    beq hud_bail
    ldr r4, =0x8092e988
    ldr r4, [r4]
    cmp r4, #0
    beq hud_bail
    ldr r1, =0x00fe6fe4
    cmp r4, r1
    beq hud_bail
    movs r1, #0x32
    lsls r1, r1, #8
    adds r4, r4, r1            /* r4 = settings (HEAP + 0x3200) */
    ldrb r0, [r4, #23]         /* boot_ready == 0xff? */
    cmp r0, #0xff
    bne hud_bail

    /* Skip if inside 3D Film Shelf (panel_active != 0) or not in LiveView. */
    ldr r0, =PANEL_TAIL_FROM_SETTINGS
    adds r0, r4, r0
    ldrb r0, [r0, #6]
    cmp r0, #0
    bne hud_bail
    movs r1, #61
    ldrb r0, [r4, r1]          /* lv_active */
    cmp r0, #0
    bne hud_draw_lv

hud_bail:
    pop {r0}                   /* Restore original r0 = GuiCtx for stock 0x001aff40! */
    ldr r3, =0x001aff41        /* Stock pre-TranslateData helper (rt 0x001aff40 | 1) */
    blx r3
    pop {r4, r5, r6, r7, pc}

/*
 * =========================================================================
 * Entry 1 (HUD_ARENA + 2): Direct-to-Hardware-OSD Capture Progress Bar (v49)
 * Uses a safe 128-byte stack frame (larger than Nikon's 0x64 at 0x001aff4c!)
 * so DisplayController->vtable[+0x5c](ctrl, 0x10, buf_array) can NEVER
 * overflow stride_bytes or saved lr. Draws 256x16 glowing amber bar at
 * (x=232, y=232..247) with real 1920-px stride (7,680 B/row) into BOTH
 * FB0 & FB1, flushes D-cache, and commits ONCE on step == 1 (zero flash!).
 * Arg: r0 = progress (1..16)
 * =========================================================================
 */
.thumb_func
hud_draw_progress_direct:
    push {r0, r4, r5, r6, r7, lr}
    sub sp, #128               /* sp+0..111: buf_array (112 B > Nikon's 0x64), sp+112: stride_bytes, sp+128: saved step */
    /* Check GuiCtx initialized flag: (*(u32*)(0x80920e88 + 0x14) & 1) != 0 */
    ldr r1, =0x80920e9c
    ldr r1, [r1]
    lsls r1, r1, #31
    beq hdp_ret

    cmp r0, #1
    blo hdp_ret
    cmp r0, #16
    bls hdp_clamped
    movs r0, #16
hdp_clamped:
    lsls r5, r0, #4
    subs r5, #4                /* r5 = fill_end (12..252) */

    /* Read real HW OSD stride in pixels from [GuiCtx + 0x1a] (1920 on J5 -> 7,680 B/row!) */
    ldr r0, =0x80bd0cf0
    movs r1, #0x1a
    ldrsh r1, [r0, r1]
    ldr r2, =720
    cmp r1, r2
    bge hdp_stride_ok
    ldr r1, =1920
hdp_stride_ok:
    lsls r1, r1, #2            /* stride_bytes = stride_px * 4 */
    str r1, [sp, #112]

    /* Query DisplayController->vtable[+0x5c](ctrl, 0x10, buf_array) for BOTH live HW OSD buffers! */
    movs r1, #0
    str r1, [sp, #4]           /* buf_array[1] = 0 */
    str r1, [sp, #8]           /* buf_array[2] = 0 */
    ldr r4, =0x8091e864
    ldr r4, [r4]
    cmp r4, #0
    beq hdp_ret
    ldr r1, [r4]
    cmp r1, #0
    beq hdp_ret
    ldr r3, [r1, #0x5c]        /* getLayerBuffers(ctrl, 0x10, buf_array) */
    movs r0, r4
    movs r1, #0x10
    mov r2, sp
    blx r3

    movs r4, #0                /* 0: buf_array[1], 1: buf_array[2] */
hdp_buf_loop:
    cmp r4, #0
    bne hdp_load_b2
    ldr r7, [sp, #4]           /* HW OSD buffer 0 */
    b hdp_chk_fb
hdp_load_b2:
    ldr r7, [sp, #8]           /* HW OSD buffer 1 */
hdp_chk_fb:
    cmp r7, #0
    beq hdp_next_buf
    /* If physical address (< 0x40000000), map via cached DRAM 0x8xxxxxxx alias */
    lsrs r1, r7, #28
    cmp r1, #4
    bhs hdp_fb_ok
    movs r1, #8
    lsls r1, r1, #28
    orrs r7, r1
hdp_fb_ok:
    /* Start pointer at (x=232, y=232): fb + 232 * stride_bytes + 232 * 4 */
    ldr r1, [sp, #112]         /* stride_bytes (safe at sp+112!) */
    movs r2, #232
    muls r1, r2, r1            /* 232 * stride_bytes */
    adds r7, r7, r1
    lsls r2, r2, #2            /* 232 * 4 = 928 */
    adds r7, r7, r2

    movs r6, #0                /* row = 0..15 */
hdp_row_loop:
    movs r0, r7                /* dst = row start */
    movs r1, #0                /* x = 0..255 */
hdp_px_loop:
    cmp r6, #0
    beq hdp_border
    cmp r6, #15
    beq hdp_border
    cmp r1, #0
    beq hdp_border
    cmp r1, #255
    beq hdp_border
    cmp r6, #1
    beq hdp_pad
    cmp r6, #14
    beq hdp_pad
    cmp r1, #4
    blo hdp_pad
    cmp r1, #252
    bhs hdp_pad
    cmp r1, r5
    bhs hdp_track
    ldr r2, =0xfff6ab11        /* warm amber fill */
    cmp r6, #3
    bhi hdp_store
    ldr r2, =0xffffd870        /* top specular highlight */
    b hdp_store
hdp_track:
    ldr r2, =0xff2a2a32
    b hdp_store
hdp_pad:
    ldr r2, =0xff141418
    b hdp_store
hdp_border:
    ldr r2, =0xff686874
hdp_store:
    str r2, [r0]
    adds r0, #4
    adds r1, #1
    cmp r1, #255
    bls hdp_px_loop

    ldr r1, [sp, #112]         /* advance by real stride_bytes (7,680 B)! */
    adds r7, r7, r1
    adds r6, #1
    cmp r6, #16
    blo hdp_row_loop

hdp_next_buf:
    adds r4, #1
    cmp r4, #2
    blo hdp_buf_loop

    ldr r3, =0x000800e8        /* ARM-mode clean_dcache: flush progress bar to physical DRAM! */
    blx r3

    /* Enable OSD layer 0x10 and commit ONLY ONCE on step == 1 (zero flashing!). */
    ldr r0, [sp, #128]         /* saved step (1..16) */
    cmp r0, #1
    bne hdp_ret
    ldr r4, =0x8091e864
    ldr r4, [r4]
    ldr r1, [r4]
    ldr r3, [r1, #0x3c]        /* setLayerEnable(ctrl, 0x10, 1) */
    movs r0, r4
    movs r1, #0x10
    movs r2, #1
    blx r3
    ldr r1, [r4]
    ldr r3, [r1, #0x50]        /* commit(ctrl) */
    movs r0, r4
    blx r3

hdp_ret:
    add sp, #128
    pop {r0, r4, r5, r6, r7, pc}

/* =========================================================================
 * Mode B: 164x24 (3x scale!) LiveView Film/Shot Pill at upper-left (x=14, y=52)
 * Positioned cleanly below Nikon's top icon bar (y=0..48) to avoid overlap.
 * r4 = settings
 * ========================================================================= */
hud_draw_lv:
    sub sp, #508
    sub sp, #180               /* 688 B: +0..11 vg args, +12..21 10 glyph IDs, +22 old_scissor,
                                  +24 fg_col, +28 brd_col, +32..687 164x4 (656 B) row buf */
    add r5, sp, #12            /* r5 = glyph string buffer (10 bytes) */
    ldrb r0, [r4, #2]          /* bit 7 = FILM OFF */
    lsls r0, r0, #24
    bmi hdl_off_mode

    /* FILM ON: amber text + warm amber border */
    ldr r0, =0xfff6ab11
    str r0, [sp, #24]
    ldr r0, =0xff8c6214
    str r0, [sp, #28]

    /* Copy 4-byte film code */
    ldrb r0, [r4]              /* style 0..11 */
    cmp r0, #11
    bls hdl_st_ok
    movs r0, #0
hdl_st_ok:
    lsls r0, r0, #2
    adr r1, film_codes
    adds r1, r1, r0
    ldr r0, [r1]
    str r0, [r5]               /* chars 0..3 */
    movs r0, #10               /* ' ' */
    strb r0, [r5, #4]

    /* Format shots (0..99) -> chars 5..6 */
    ldrb r0, [r4, #20]
    cmp r0, #99
    bls hdl_sh_ok
    movs r0, #99
hdl_sh_ok:
    movs r1, #0
hdl_div10:
    cmp r0, #10
    blo hdl_div_done
    subs r0, #10
    adds r1, #1
    b hdl_div10
hdl_div_done:
    strb r1, [r5, #5]          /* tens digit 0..9 */
    strb r0, [r5, #6]          /* ones digit 0..9 */

    /* Format roll suffix -> chars 7..9 ("   ", "/12", "/24", "/36") */
    ldrb r0, [r4, #3]
    movs r1, #3
    ands r0, r1
    lsls r0, r0, #2
    adr r1, roll_codes
    adds r1, r1, r0
    ldrb r0, [r1]
    strb r0, [r5, #7]
    ldrb r0, [r1, #1]
    strb r0, [r5, #8]
    ldrb r0, [r1, #2]
    strb r0, [r5, #9]
    b hdl_render

hdl_off_mode:
    ldr r0, =0xff888894        /* dim gray text */
    str r0, [sp, #24]
    ldr r0, =0xff484852        /* dim gray border */
    str r0, [sp, #28]
    adr r1, off_code
    ldmia r1!, {r0, r2}
    stmia r5!, {r0, r2}
    ldrh r0, [r1]
    strh r0, [r5]
    add r5, sp, #12

hdl_render:
    /* Save & disable VG_SCISSORING (0x1131) so LiveView widget scissor rects never clip our HUD! */
    ldr r0, =0x1131
    ldr r3, =0x00391a24        /* ARM vgGeti(VG_SCISSORING) */
    blx r3
    strb r0, [r5, #10]         /* [sp+22] = old_scissor (free padding byte after 10-byte glyph str) */
    ldr r0, =0x1131
    movs r1, #0
    ldr r3, =0x002f6088        /* ARM vgSeti(VG_SCISSORING, 0) */
    blx r3
    movs r6, #0                /* row = 0..23 (24 px tall) */
hdl_row_loop:
    add r0, sp, #32            /* dst = row_buf */
    ldr r2, =0xff141418        /* dark charcoal bg */
    cmp r6, #0
    beq hdl_fill_brd
    cmp r6, #23
    bne hdl_fill_bg
hdl_fill_brd:
    ldr r2, [sp, #28]          /* top/bottom 1px border */
hdl_fill_bg:
    movs r1, #164
hdl_bg_lp:
    str r2, [r0]
    adds r0, #4
    subs r1, #1
    bne hdl_bg_lp

    /* Left/right 1px border on interior rows */
    add r0, sp, #32
    ldr r2, [sp, #28]
    str r2, [r0]
    ldr r1, =652               /* 163 * 4 */
    str r2, [r0, r1]

    /* Glyph rows occupy screen rows 4..18 (5 glyph rows x 3x vertical scale = 15 px!) */
    cmp r6, #4
    blo hdl_blit_row
    cmp r6, #19
    bhs hdl_blit_row

    /* gy = (row - 4) / 3 (0..4) */
    subs r0, r6, #4
    movs r7, #0
hdl_div3:
    cmp r0, #3
    blo hdl_div3_ok
    subs r0, #3
    adds r7, #1
    b hdl_div3
hdl_div3_ok:
    lsls r7, r7, #2            /* bit shift = gy * 4 */
    movs r4, #0                /* char idx = 0..9 */

hdl_char_loop:
    ldrb r0, [r5, r4]          /* glyph id 0..31 */
    lsls r0, r0, #2
    adr r1, glyph_font
    ldr r0, [r1, r0]           /* 20-bit 4x5 glyph bitmap */
    lsrs r0, r0, r7

    /* dst_x = 8 + char_idx * 15; dst_ptr = row_buf + dst_x * 4 */
    lsls r1, r4, #4
    subs r1, r1, r4            /* char_idx * 15 */
    adds r1, #8
    lsls r1, r1, #2
    add r2, sp, #32
    adds r2, r2, r1            /* dst_ptr */
    ldr r3, [sp, #24]          /* fg_col */

    /* 4 horizontal glyph pixels, each 3x scaled (12 screen px wide!) */
    lsls r1, r0, #28
    bpl hdl_p1
    str r3, [r2]
    str r3, [r2, #4]
    str r3, [r2, #8]
hdl_p1:
    lsls r1, r0, #29
    bpl hdl_p2
    str r3, [r2, #12]
    str r3, [r2, #16]
    str r3, [r2, #20]
hdl_p2:
    lsls r1, r0, #30
    bpl hdl_p3
    str r3, [r2, #24]
    str r3, [r2, #28]
    str r3, [r2, #32]
hdl_p3:
    lsls r1, r0, #31
    bpl hdl_next_c
    str r3, [r2, #36]
    str r3, [r2, #40]
    str r3, [r2, #44]
hdl_next_c:
    adds r4, #1
    cmp r4, #10
    blo hdl_char_loop

hdl_blit_row:
    movs r0, #10
    adds r0, r0, r6            /* dy = 10 + row (top-left bar, right of Mode icon!) */
    str r0, [sp]
    movs r0, #164
    str r0, [sp, #4]           /* width = 164 */
    movs r0, #1
    str r0, [sp, #8]           /* height = 1 */
    add r0, sp, #32            /* data */
    ldr r1, =656               /* stride = 164 * 4 */
    movs r2, #0x41             /* VG_sARGB_8888 */
    movs r3, #84               /* dx = 84 (cleanly right of far-left Mode icon x=0..72!) */
    ldr r7, =0x8092c9bc
    ldr r7, [r7]
    blx r7

    adds r6, #1
    cmp r6, #24
    blo hdl_row_loop

    /* Restore original VG_SCISSORING state */
    ldrb r1, [r5, #10]
    ldr r0, =0x1131
    ldr r3, =0x002f6088        /* ARM vgSeti(VG_SCISSORING, old_scissor) */
    blx r3

    add sp, #508
    add sp, #180
    b hud_bail

.ltorg
.balign 4
film_codes:
    .byte 24, 26, 19, 17       /* 0: ORIG (01 Original) */
    .byte 13, 32, 15, 17       /* 1: CNEG (02 Classic Neg) */
    .byte 22, 15, 19, 13       /* 2: LEIC (03 Leica Vivid) */
    .byte 17, 26, 10, 25       /* 3: GR P (04 GR Positive) */
    .byte  8,  0,  0, 28       /* 4: 800T (05 CineStill 800T) */
    .byte 30, 15, 22, 30       /* 5: VELV */
    .byte 28, 26, 19, 31       /* 6: TRIX */
    .byte 18, 25,  5, 10       /* 7: HP5  */
    .byte 25,  4,  0,  0       /* 8: P400 */
    .byte 17, 24, 22, 14       /* 9: GOLD */
    .byte 12, 13, 26, 27       /* 10: ACRS */
    .byte 15, 21, 28, 26       /* 11: EKTR */

roll_codes:
    .byte 10, 10, 10, 0        /* 0: "   " (INF) */
    .byte 11,  1,  2, 0        /* 1: "/12" */
    .byte 11,  2,  4, 0        /* 2: "/24" */
    .byte 11,  3,  6, 0        /* 3: "/36" */

off_code:
    .byte 10, 16, 19, 22, 23, 10, 24, 16, 16, 10, 0, 0  /* " FILM OFF " */

.balign 4
glyph_font:
    .word 0x69996  /*  0: '0' */
    .word 0xf2262  /*  1: '1' */
    .word 0xf4296  /*  2: '2' */
    .word 0xe161e  /*  3: '3' */
    .word 0x22f99  /*  4: '4' */
    .word 0xe1e8f  /*  5: '5' */
    .word 0x69e86  /*  6: '6' */
    .word 0x4421f  /*  7: '7' */
    .word 0x69696  /*  8: '8' */
    .word 0x61796  /*  9: '9' */
    .word 0x00000  /* 10: ' ' */
    .word 0x84421  /* 11: '/' */
    .word 0x99f96  /* 12: 'A' */
    .word 0x78887  /* 13: 'C' */
    .word 0xe999e  /* 14: 'D' */
    .word 0xf8e8f  /* 15: 'E' */
    .word 0x88e8f  /* 16: 'F' */
    .word 0x79b87  /* 17: 'G' */
    .word 0x99f99  /* 18: 'H' */
    .word 0xe444e  /* 19: 'I' */
    .word 0x69117  /* 20: 'J' */
    .word 0x9aca9  /* 21: 'K' */
    .word 0xf8888  /* 22: 'L' */
    .word 0x99ff9  /* 23: 'M' */
    .word 0x69996  /* 24: 'O' */
    .word 0x88e9e  /* 25: 'P' */
    .word 0x9ae9e  /* 26: 'R' */
    .word 0xe1687  /* 27: 'S' */
    .word 0x4444f  /* 28: 'T' */
    .word 0x69999  /* 29: 'U' */
    .word 0x66999  /* 30: 'V' */
    .word 0x99699  /* 31: 'X' */
    .word 0x99bd9  /* 32: 'N' */
.balign 4
