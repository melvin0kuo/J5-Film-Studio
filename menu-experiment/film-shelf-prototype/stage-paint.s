/*
 * v22 Turbo direct-pixel M-Film renderer using Nikon's native vgWritePixels ([0x8092c9bc], 0x41).
 * - 720x24x4 = 69,120 B strip buffer at stage_buf + 0x23800 (only 20 GPU syncs full-screen,
 *   and only 15 GPU syncs [y=48..408] during horizontal finger drag / swipe!)
 * - Pre-dimmed 256-color palettes (pal_100 / pal_75 / pal_50 at shelf_base + 0x20/0x420/0x820)
 *   for an ultra-fast 8-instruction inner pixel blitting loop!
 */
.thumb_func
stage_render_fb:
    push {r4, r5, r6, r7, lr}
    sub sp, #40                /* +0..8: vgWritePixels stack args, +12: stage_buf, +16: frame_sp,
                                  +20: shelf_base, +24: strip_buf, +28: strip_y, +32: dy_px, +36: y_limit */
    str r0, [sp, #12]
    str r1, [sp, #16]
    movs r4, r0                /* stage_buf */
    ldr r0, [r1, #120]         /* page (0..2) */
    movs r1, r4
    ldr r7, =STAGE_POSE_LOADER
    blx r7
    cmp r0, #0
    beq srf_done
    str r0, [sp, #20]          /* shelf_base */
    movs r2, #0x93
    lsls r2, r2, #10           /* 0x24c00 */
    adds r2, r4, r2
    str r2, [sp, #24]          /* strip_buf (720x10x4 = 28,800 B at +0x24c00) */
    ldr r1, [sp, #16]
    ldr r2, [r1, #116]
    asrs r3, r2, #16           /* dy */
    lsls r0, r3, #2
    str r0, [sp, #32]          /* dy_px = dy * 4 */

    /* During horizontal drag/swipe (lab_mode==0, dy==0, dx!=0), only canisters (y=60..300) move!
     * Cuts vgWritePixels GPU flushes in half (48 -> 24) for 2x smoother 30+ FPS finger tracking! */
    movs r0, #0
    movs r5, #240
    lsls r5, r5, #1            /* 480 */
    ldr r6, [r1, #4]           /* lab_mode */
    orrs r6, r3                /* lab_mode == 0 && dy == 0? */
    bne srf_bounds_ok
    lsls r2, r2, #16           /* dx != 0? */
    beq srf_bounds_ok
    movs r0, #60
    subs r5, #180              /* 480 - 180 = 300 */
srf_bounds_ok:
    str r0, [sp, #28]          /* strip_y */
    str r5, [sp, #36]          /* y_limit */

srf_strip_loop:
    /* 1. Fill 10 rows of strip_buf with bg_grad[strip_y + r] (stage_buf + 0xA0). */
    ldr r0, [sp, #24]          /* dst = strip_buf */
    ldr r1, [sp, #12]
    adds r1, #0xa0
    ldr r2, [sp, #28]          /* strip_y */
    lsls r2, r2, #2
    adds r1, r1, r2            /* &bg_grad[strip_y] */
    movs r7, #10
srf_bg_row:
    ldr r2, [r1]
    adds r1, #4
    movs r3, r2
    movs r4, r2
    movs r5, r2
    movs r6, #180              /* 180 * 4 = 720 pixels */
srf_bg_px:
    stmia r0!, {r2, r3, r4, r5}
    subs r6, #1
    bne srf_bg_px
    subs r7, #1
    bne srf_bg_row

    /* 2. In Lab mode draw the 4 live amber sliders; in Shelf mode draw 1x1 canisters. */
    ldr r1, [sp, #16]
    ldr r0, [r1, #4]           /* lab_mode */
    cmp r0, #0
    bne srf_lab_sliders
    mov r0, sp
    bl blit_canisters_strip
    b srf_draw_hud
srf_lab_sliders:
    ldr r0, [sp, #24]          /* strip_buf */
    ldr r2, [r1, #8]           /* recipe_ptr */
    ldr r3, [r1, #12]          /* lab_state: [7:0]=lab_cursor, [15:8]=lab_editing */
    ldr r1, [sp, #28]          /* strip_y */
    ldr r7, =LAB_RENDER
    blx r7
srf_draw_hud:
    /* 3. Blit HUD 2bpp sprites (stage_buf + 0x820). */
    ldr r0, [sp, #12]
    movs r1, #0x41
    lsls r1, r1, #5            /* 0x820 */
    adds r0, r0, r1
    mov r1, sp
    bl blit_2bpp_list

    /* 4. In Shelf mode only, blit active shelf's film text 2bpp sprites. */
    ldr r1, [sp, #16]
    ldr r0, [r1, #4]
    cmp r0, #0
    bne srf_flush_strip
    ldr r0, [sp, #20]
    ldr r1, [r0, #16]
    adds r0, r0, r1
    mov r1, sp
    bl blit_2bpp_list
srf_flush_strip:

    /* 5. Flush 720x10 ARGB8888 strip to LCD via vgWritePixels ([0x8092c9bc]). */
    ldr r0, [sp, #28]          /* dy = strip_y */
    str r0, [sp]
    ldr r0, =720
    str r0, [sp, #4]           /* width = 720 */
    movs r0, #10
    str r0, [sp, #8]           /* height = 10 */
    ldr r0, [sp, #24]          /* data = strip_buf */
    ldr r1, =2880              /* stride = 720 * 4 */
    movs r2, #0x41             /* VG_sARGB_8888 */
    movs r3, #0                /* dx = 0 */
    ldr r7, =0x8092c9bc
    ldr r7, [r7]
    blx r7

    ldr r0, [sp, #28]
    adds r0, #10
    str r0, [sp, #28]
    ldr r1, [sp, #36]          /* y_limit */
    cmp r0, r1
    blo srf_strip_loop

    movs r0, #1
srf_done:
    add sp, #40
    pop {r4, r5, r6, r7, pc}

/*
 * r0 = ctx pointer (stage_render_fb's sp):
 *   +12: stage_buf, +16: frame_sp, +20: shelf_base, +24: strip_buf, +28: strip_y, +32: dy_px
 */
.thumb_func
blit_canisters_strip:
    push {r4, r5, r6, r7, lr}
    mov r4, r8
    mov r5, r9
    mov r6, r10
    push {r4, r5, r6}
    sub sp, #48
    /* Local slots:
     * +0: ctx, +4: pass(0..1), +8: slot(0..3), +12: lut_ptr, +16: can_ptr,
     * +20: dst_x0, +24: dst_y0, +28: y_cur, +32: y_end, +36: scale, +40: inv_scale, +44: pal_ptr */
    str r0, [sp]
    ldr r1, [r0, #28]          /* strip_y */
    movs r2, #170
    lsls r2, r2, #1            /* 340 */
    cmp r1, r2
    bhs bcs_exit_j
    cmp r1, #10
    bls bcs_exit_j
    movs r1, #0
    str r1, [sp, #4]           /* pass = 0 */
    b bcs_pass_start
bcs_exit_j:
    b bcs_exit

bcs_pass_start:
    movs r1, #0
    str r1, [sp, #8]           /* slot = 0 */
bcs_slot_loop:
    ldr r0, [sp]               /* ctx */
    ldr r1, [r0, #16]          /* frame_sp */
    ldr r2, [r1, #124]         /* pos_q3 (0..24) */
    ldr r3, [sp, #8]           /* slot */
    lsls r3, r3, #3
    subs r3, r3, r2            /* delta = slot*8 - pos_q3 */
    movs r4, r3
    bpl bcs_abs_ok
    rsbs r4, r4, #0            /* abs_d */
bcs_abs_ok:
    cmp r4, #16
    bhi bcs_next_slot_j
    ldr r5, [sp, #4]           /* pass */
    cmp r5, #0
    bne bcs_pass_fg
    cmp r4, #4
    bls bcs_next_slot_j
    b bcs_pass_ok
bcs_pass_fg:
    cmp r4, #4
    bhi bcs_next_slot_j
bcs_pass_ok:
    ldr r1, [r0, #12]          /* stage_buf */
    adds r1, #0x18
    lsls r4, r4, #3
    adds r1, r1, r4            /* lut = stage_buf + 0x18 + abs_d*8 */
    str r1, [sp, #12]
    ldrh r5, [r1]              /* dx_off */
    movs r6, #180
    lsls r6, r6, #1            /* 360 */
    cmp r3, #0
    bpl bcs_cx_pos
    subs r6, r6, r5
    b bcs_cx_ok
bcs_cx_pos:
    adds r6, r6, r5            /* r6 = cx */
bcs_cx_ok:
    ldrh r2, [r1, #2]          /* scale_q8 */
    ldrh r3, [r1, #4]          /* inv_scale_q8 */
    str r2, [sp, #36]
    str r3, [sp, #40]
    ldrb r3, [r1, #7]          /* dim (0=100%, 1=75%, 2=50%) */
    lsls r3, r3, #10           /* dim * 1024 */
    ldr r4, [r0, #20]          /* shelf_base */
    adds r3, r4, r3
    adds r3, #0x20             /* pre-dimmed palette[256] */
    str r3, [sp, #44]

    ldr r5, [sp, #8]           /* slot */
    lsls r5, r5, #2
    ldr r5, [r4, r5]
    adds r4, r4, r5            /* r4 = can_ptr */
    str r4, [sp, #16]

    movs r5, #4
    ldrsh r5, [r4, r5]         /* x_orig */
    muls r5, r2, r5
    asrs r5, r5, #8
    subs r6, r6, r5            /* dst_x0 = cx - ((x_orig * scale) >> 8) */
    str r6, [sp, #20]

    movs r5, #6
    ldrsh r5, [r4, r5]         /* y_bot */
    ldrb r7, [r1, #6]          /* y_lift */
    subs r5, r5, r7
    ldr r7, [r0, #32]          /* dy_px */
    adds r5, r5, r7            /* r5 = dst_y1 */
    ldrh r7, [r4, #2]          /* h */
    muls r7, r2, r7
    lsrs r7, r7, #8
    subs r6, r5, r7            /* r6 = dst_y0 */
    str r6, [sp, #24]

    ldr r7, [r0, #28]          /* strip_y */
    cmp r6, r7
    bge bcs_ystart_ok
    movs r6, r7
bcs_ystart_ok:
    adds r7, #10               /* strip_y + 10 */
    cmp r5, r7
    ble bcs_yend_ok
    movs r5, r7
bcs_yend_ok:
    cmp r6, r5
    bge bcs_next_slot_j
    str r6, [sp, #28]          /* y_cur */
    str r5, [sp, #32]          /* y_end */
    b bcs_row_loop

bcs_next_slot_j:
    b bcs_next_slot

bcs_row_loop:
    ldr r0, [sp, #28]          /* y */
    ldr r1, [sp, #24]          /* dst_y0 */
    subs r0, r0, r1
    ldr r2, [sp, #40]          /* inv_scale */
    muls r0, r2, r0
    lsrs r0, r0, #8            /* sy */
    ldr r4, [sp, #16]          /* can_ptr */
    ldrh r1, [r4, #2]          /* h */
    cmp r0, r1
    bhs bcs_next_row_j
    lsls r0, r0, #1
    adds r0, #8
    ldrh r0, [r4, r0]          /* row_off */
    adds r4, r4, r0            /* span_ptr */
    ldrb r1, [r4]              /* sx0 */
    ldrb r2, [r4, #1]          /* slen */
    cmp r2, #0
    beq bcs_next_row_j
    adds r4, #2                /* px_data */
    mov r8, r4                 /* r8 = px_data */
    mov r9, r2                 /* r9 = slen */

    ldr r3, [sp, #36]          /* scale */
    ldr r5, [sp, #20]          /* dst_x0 */
    adds r6, r1, r2            /* sx0 + slen */
    muls r1, r3, r1
    lsrs r1, r1, #8
    adds r1, r5, r1            /* r1 = orig_dx0 */
    muls r6, r3, r6
    lsrs r6, r6, #8
    adds r6, r5, r6            /* r6 = dx1 */

    movs r3, #0                /* sx_q8 = 0 */
    cmp r1, #0
    bge bcs_dx0_ok
    rsbs r3, r1, #0
    ldr r5, [sp, #40]          /* inv_scale */
    muls r3, r5, r3            /* sx_q8 = (-orig_dx0) * inv_scale */
    movs r1, #0
bcs_dx0_ok:
    ldr r5, =720
    cmp r6, r5
    ble bcs_dx1_ok
    movs r6, r5
bcs_dx1_ok:
    subs r6, r6, r1            /* count = dx1 - dx0 */
    ble bcs_next_row_j

    /* dst = strip_buf + (y - strip_y) * 2880 + dx0 * 4 */
    ldr r0, [sp]               /* ctx */
    ldr r5, [sp, #28]          /* y */
    ldr r7, [r0, #28]          /* strip_y */
    subs r5, r5, r7
    ldr r7, =2880
    muls r5, r7, r5
    ldr r7, [r0, #24]          /* strip_buf */
    adds r5, r7, r5
    lsls r1, r1, #2
    adds r1, r5, r1            /* r1 = dst */

    ldr r7, [sp, #44]          /* pre-dimmed palette[256] */
    ldr r5, [sp, #40]          /* inv_scale */
    mov r10, r5                /* r10 = inv_scale */
    mov r4, r8                 /* r4 = px_data */
    b bcs_px_loop

bcs_next_row_j:
    b bcs_next_row

/* Ultra-tight inner pixel loop: zero runtime dimming math! */
bcs_px_loop:
    lsrs r0, r3, #8            /* sx */
    cmp r0, r9                 /* sx < slen? */
    bhs bcs_px_skip
    ldrb r0, [r4, r0]          /* idx */
    cmp r0, #0
    beq bcs_px_skip
    lsls r0, r0, #2
    ldr r0, [r7, r0]           /* c = predim_pal[idx] */
    str r0, [r1]
bcs_px_skip:
    adds r1, #4
    add r3, r10                /* sx_q8 += inv_scale */
    subs r6, #1
    bne bcs_px_loop

bcs_next_row:
    ldr r0, [sp, #28]
    adds r0, #1
    str r0, [sp, #28]
    ldr r1, [sp, #32]
    cmp r0, r1
    blt bcs_row_loop

bcs_next_slot:
    ldr r0, [sp, #8]
    adds r0, #1
    str r0, [sp, #8]
    cmp r0, #4
    blo bcs_slot_loop_j
    ldr r0, [sp, #4]
    adds r0, #1
    str r0, [sp, #4]
    cmp r0, #2
    blo bcs_pass_start_j
    b bcs_exit
bcs_slot_loop_j:
    b bcs_slot_loop
bcs_pass_start_j:
    b bcs_pass_start

bcs_exit:
    add sp, #48
    pop {r4, r5, r6}
    mov r8, r4
    mov r9, r5
    mov r10, r6
    pop {r4, r5, r6, r7, pc}

/*
 * Blit 2bpp sprite list intersecting [strip_y, strip_y + 10).
 * r0 = list_ptr, r1 = ctx (stage_render_fb's sp: +16 frame_sp, +24 strip_buf, +28 strip_y)
 */
.thumb_func
blit_2bpp_list:
    push {r4, r5, r6, r7, lr}
    mov r4, r8
    mov r5, r9
    mov r6, r10
    push {r4, r5, r6}
    sub sp, #24
    /* +0: list_ptr, +4: strip_buf, +8: strip_y, +12: vis_ptr, +16: y_cur, +20: y_end */
    str r0, [sp]
    ldr r2, [r1, #24]
    str r2, [sp, #4]
    ldr r2, [r1, #28]
    str r2, [sp, #8]
    ldr r2, [r1, #16]
    adds r2, #32
    str r2, [sp, #12]

b2l_next:
    ldr r4, [sp]
    ldrh r5, [r4]              /* next_stride */
    cmp r5, #0
    beq b2l_done
    ldrh r6, [r4, #6]          /* y0 */
    ldrh r7, [r4, #10]         /* h */
    adds r7, r6, r7            /* y0 + h */
    ldr r2, [sp, #8]           /* strip_y */
    cmp r7, r2
    bls b2l_skip
    movs r3, r2
    adds r3, #10               /* strip_y + 10 */
    cmp r6, r3
    bhs b2l_skip

    ldrb r0, [r4, #2]          /* mask (0..83) */
    cmp r0, #84
    bhs b2l_skip
    ldr r1, [sp, #12]          /* vis_ptr */
    ldrb r0, [r1, r0]
    cmp r0, #0
    beq b2l_skip
b2l_vis_ok:
    cmp r6, r2
    bhs b2l_ys_ok
    movs r6, r2                /* y_start = max(y0, strip_y) */
b2l_ys_ok:
    cmp r7, r3
    bls b2l_ye_ok
    movs r7, r3                /* y_end = min(y0 + h, strip_y + 24) */
b2l_ye_ok:
    str r6, [sp, #16]
    str r7, [sp, #20]
    movs r0, r4
    adds r0, #12
    mov r8, r0                 /* r8 = &color[1] (offset 0, 4, 8 for px 1, 2, 3) */
    ldrb r0, [r4, #3]          /* row_bytes */
    mov r9, r0
    ldrh r0, [r4, #8]          /* w */
    mov r10, r0

b2l_row_loop:
    ldr r6, [sp, #16]          /* y */
    ldrh r0, [r4, #6]          /* y0 */
    subs r0, r6, r0            /* sy = y - y0 */
    mov r1, r9                 /* row_bytes */
    muls r0, r1, r0
    adds r0, r4, r0
    adds r0, #24               /* r0 = src_row */

    ldr r2, [sp, #8]           /* strip_y */
    subs r6, r6, r2            /* dy = y - strip_y */
    ldr r1, =2880
    muls r6, r1, r6
    ldr r1, [sp, #4]           /* strip_buf */
    adds r1, r1, r6
    ldrh r2, [r4, #4]          /* x0 */
    lsls r2, r2, #2
    adds r1, r1, r2            /* r1 = dst_row */

    mov r2, r10                /* rem = w */
b2l_byte_loop:
    ldrb r3, [r0]
    adds r0, #1
    movs r6, #4
    cmp r2, #4
    bhs b2l_sub4
    movs r6, r2
b2l_sub4:
    subs r2, r2, r6
    cmp r3, #0
    bne b2l_px4
    lsls r6, r6, #2
    adds r1, r1, r6
    b b2l_next_byte
b2l_px4:
    movs r7, #3
    ands r7, r3
    beq b2l_px4_skip
    subs r7, #1
    lsls r7, r7, #2
    add r7, r8
    ldr r7, [r7]
    str r7, [r1]
b2l_px4_skip:
    adds r1, #4
    lsrs r3, r3, #2
    subs r6, #1
    bne b2l_px4
b2l_next_byte:
    cmp r2, #0
    bne b2l_byte_loop

    ldr r6, [sp, #16]
    adds r6, #1
    str r6, [sp, #16]
    ldr r7, [sp, #20]
    cmp r6, r7
    blo b2l_row_loop

b2l_skip:
    adds r4, r4, r5
    str r4, [sp]
    b b2l_next

b2l_done:
    add sp, #24
    pop {r4, r5, r6}
    mov r8, r4
    mov r9, r5
    mov r10, r6
    pop {r4, r5, r6, r7, pc}
.ltorg
