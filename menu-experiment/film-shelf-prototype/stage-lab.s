.syntax unified
.arch armv5te
.thumb
.text
.balign 4
    b lab_render_strip
    b lab_handle_touch
    b lab_handle_key
    b save_films_asset

/*
 * Draw the 4 live M-Film Lab slider bars + active row selection indicator intersecting [strip_y, strip_y + 10).
 * r0 = strip_buf, r1 = strip_y, r2 = recipe_ptr (7 bytes: c, b, s, h, ab, gm, mode)
 * r3 = lab_state: [7:0] = lab_cursor (0..4), [15:8] = lab_editing (0..1)
 * Rows (track height 12 px):
 *   row 0 (CONTRAST):   y = 108..119, recipe[0] - 0x80 (-3..+3), scale = 32 px/step
 *   row 1 (SATURATION): y = 172..183, recipe[2] - 0x80 (-3..+3), scale = 32 px/step
 *   row 2 (WARMTH A-B): y = 236..247, (s8)recipe[4]    (-6..+6), scale = 16 px/step
 *   row 3 (TINT G-M):   y = 300..311, (s8)recipe[5]    (-6..+6), scale = 16 px/step
 *   row 4 (RESET):      y = 380..394, flanking indicators at x=276..282 and x=438..444
 * Track X: 324..536 (width 212, center = 430).
 */
.thumb_func
lab_render_strip:
    push {r4, r5, r6, r7, lr}
    sub sp, #28                /* +0: strip_buf, +4: strip_y, +8: recipe_ptr, +12: row(0..3),
                                  +16: bar_x0, +20: bar_x1, +24: lab_state */
    str r0, [sp]
    str r1, [sp, #4]
    str r2, [sp, #8]
    str r3, [sp, #24]
    movs r3, #0
    str r3, [sp, #12]

lrs_row_loop:
    ldr r3, [sp, #12]          /* row 0..3 */
    lsls r4, r3, #6
    adds r4, #108              /* r4 = track_y0 (108, 172, 236, 300) */
    movs r5, r4
    adds r5, #12               /* r5 = track_y1 */
    ldr r6, [sp, #4]           /* strip_y */
    cmp r5, r6
    bls lrs_next_row_j
    movs r7, r6
    adds r7, #10               /* strip_y + 10 */
    cmp r4, r7
    bhs lrs_next_row_j

    /* Compute signed value and amber bar [bar_x0, bar_x1) around center x = 430. */
    ldr r2, [sp, #8]           /* recipe_ptr */
    cmp r3, #0
    bne lrs_chk1
    ldrb r0, [r2]              /* contrast */
    subs r0, #0x80
    lsls r0, r0, #5            /* * 32 */
    b lrs_val_ok
lrs_chk1:
    cmp r3, #1
    bne lrs_chk2
    ldrb r0, [r2, #2]          /* saturation */
    subs r0, #0x80
    lsls r0, r0, #5            /* * 32 */
    b lrs_val_ok
lrs_chk2:
    cmp r3, #2
    bne lrs_chk3
    movs r1, #4
    ldrsb r0, [r2, r1]         /* ab (-6..+6) */
    lsls r0, r0, #4            /* * 16 */
    b lrs_val_ok
lrs_chk3:
    movs r1, #5
    ldrsb r0, [r2, r1]         /* gm (-6..+6) */
    lsls r0, r0, #4            /* * 16 */
lrs_val_ok:
    ldr r1, =430
    adds r2, r1, r0            /* x_val = 430 + offset */
    cmp r0, #0
    bpl lrs_pos_bar
    str r2, [sp, #16]          /* bar_x0 = x_val */
    str r1, [sp, #20]          /* bar_x1 = 430 */
    b lrs_bar_ok
lrs_pos_bar:
    str r1, [sp, #16]          /* bar_x0 = 430 */
    str r2, [sp, #20]          /* bar_x1 = x_val */
lrs_bar_ok:
    cmp r4, r6
    bhs lrs_ys_ok
    movs r4, r6
lrs_ys_ok:
    cmp r5, r7
    bls lrs_ye_ok
    movs r5, r7
lrs_ye_ok:
    b lrs_y_loop
lrs_next_row_j:
    b lrs_next_row

lrs_y_loop:
    /* dst_row = strip_buf + (y - strip_y) * 2880 */
    ldr r6, [sp, #4]
    subs r0, r4, r6
    ldr r1, =2880
    muls r0, r1, r0
    ldr r1, [sp]
    adds r6, r1, r0            /* r6 = dst_row */

    /* 0. If this row == lab_cursor, draw left selection indicator x = 84..90. */
    ldr r0, [sp, #24]
    lsls r1, r0, #24
    lsrs r1, r1, #24           /* lab_cursor */
    ldr r2, [sp, #12]
    cmp r1, r2
    bne lrs_draw_track
    lsrs r0, r0, #8            /* lab_editing */
    ldr r2, =0xfff6ab11        /* amber = selecting row */
    cmp r0, #0
    beq lrs_ind_fill
    movs r2, #0
    mvns r2, r2                /* 0xffffffff bright white = editing with dial! */
lrs_ind_fill:
    movs r0, #84
    movs r1, #90
    bl lrs_fill_span

lrs_draw_track:
    /* 1. Draw dark track x = 324..536 (0xFF282828, or 0xFF505050 when editing this row) */
    ldr r2, =0xff282828
    ldr r0, [sp, #24]
    lsrs r1, r0, #8
    cmp r1, #0
    beq lrs_trk_fill
    lsls r0, r0, #24
    lsrs r0, r0, #24
    ldr r1, [sp, #12]
    cmp r0, r1
    bne lrs_trk_fill
    ldr r2, =0xff909090
lrs_trk_fill:
    ldr r0, =324
    ldr r1, =536
    bl lrs_fill_span

    /* 2. Draw live amber bar [bar_x0, bar_x1) (0xFFF6AB11) */
    ldr r0, [sp, #16]
    ldr r1, [sp, #20]
    ldr r2, =0xfff6ab11
    bl lrs_fill_span

    /* 3. Draw center zero tick x = 429..432 (0xFF909090) */
    ldr r0, =429
    ldr r1, =432
    ldr r2, =0xff909090
    bl lrs_fill_span

    adds r4, #1
    cmp r4, r5
    blo lrs_y_loop

lrs_next_row:
    ldr r3, [sp, #12]
    adds r3, #1
    str r3, [sp, #12]
    cmp r3, #4
    blo lrs_row_loop

    /* 4. If lab_cursor == 4 (RESET RECIPE), draw left amber indicator at x=276..282, y=380..394. */
    ldr r0, [sp, #24]
    lsls r0, r0, #24
    lsrs r0, r0, #24
    cmp r0, #4
    bne lrs_done
    movs r4, #190
    lsls r4, r4, #1            /* 380 */
    movs r5, r4
    adds r5, #14               /* 394 */
    ldr r6, [sp, #4]           /* strip_y */
    cmp r5, r6
    bls lrs_done
    movs r7, r6
    adds r7, #10
    cmp r4, r7
    bhs lrs_done
    cmp r4, r6
    bhs lrs_r_ys
    movs r4, r6
lrs_r_ys:
    cmp r5, r7
    bls lrs_r_lp
    movs r5, r7
lrs_r_lp:
    ldr r6, [sp, #4]
    subs r0, r4, r6
    ldr r1, =2880
    muls r0, r1, r0
    ldr r1, [sp]
    adds r6, r1, r0
    movs r0, #138
    lsls r0, r0, #1            /* 276 */
    movs r1, r0
    adds r1, #6                /* 282 */
    ldr r2, =0xfff6ab11
    bl lrs_fill_span
    adds r4, #1
    cmp r4, r5
    blo lrs_r_lp

lrs_done:
    add sp, #28
    pop {r4, r5, r6, r7, pc}

/* Helper: fill pixels [r0, r1) in dst_row (r6) with color r2. Clobbers r0, r1, r3. */
.thumb_func
lrs_fill_span:
    cmp r0, r1
    bge lfs_ret
    lsls r3, r0, #2
    adds r3, r6, r3
    subs r1, r1, r0
lfs_lp:
    str r2, [r3]
    adds r3, #4
    subs r1, #1
    bne lfs_lp
lfs_ret:
    bx lr

/*
 * Handle physical dial / button events while lab_mode == 1.
 * r0 = widget, r1 = settings, r2 = tail, r3 = action (0=prev, 1=next, 2=OK, 3=Right, 4=Back)
 */
.thumb_func
lab_handle_key:
    push {r4, r5, r6, r7, lr}
    movs r4, r0                /* widget */
    movs r5, r1                /* settings */
    movs r6, r2                /* tail */
    movs r7, r3                /* action */
    cmp r7, #4
    bne lhk_not_back
    /* Back: exit edit mode if editing, else return to Shelf. */
    ldrb r0, [r6, #14]
    cmp r0, #0
    beq lhk_exit_lab
    movs r0, #0
    strb r0, [r6, #14]
    b lhk_redraw
lhk_exit_lab:
    movs r0, #0
    str r0, [r6, #12]          /* lab_mode = 0, lab_cursor = 0, lab_editing = 0 */
    b lhk_redraw

lhk_not_back:
    cmp r7, #2
    bne lhk_not_ok
    /* OK: if on row 4 (RESET), reset recipe; else toggle lab_editing! */
    ldrb r0, [r6, #13]
    cmp r0, #4
    beq lhk_do_reset
    ldrb r1, [r6, #14]
    movs r2, #1
    eors r1, r2
    strb r1, [r6, #14]
    b lhk_redraw

lhk_not_ok:
    cmp r7, #3
    bne lhk_dial
    /* Right: quick +1 on selected slider, or reset on row 4. */
    ldrb r0, [r6, #13]
    cmp r0, #4
    beq lhk_do_reset
    movs r1, r0                /* row */
    movs r2, #1                /* delta = +1 */
    b lhk_do_delta

lhk_dial:
    /* Dial CCW (0) or CW (1): adjust value if lab_editing == 1, else move lab_cursor (0..4). */
    ldrb r0, [r6, #14]
    cmp r0, #0
    bne lhk_dial_edit
    ldrb r0, [r6, #13]
    cmp r7, #0
    bne lhk_dial_next
    cmp r0, #0
    bne lhk_dial_dec
    movs r0, #4
    b lhk_store_cur
lhk_dial_dec:
    subs r0, #1
    b lhk_store_cur
lhk_dial_next:
    adds r0, #1
    cmp r0, #5
    blo lhk_store_cur
    movs r0, #0
lhk_store_cur:
    strb r0, [r6, #13]
    b lhk_redraw

lhk_dial_edit:
    ldrb r1, [r6, #13]         /* row 0..3 */
    movs r2, #1
    cmp r7, #1
    beq lhk_do_delta
    rsbs r2, r2, #0            /* delta = -1 */
lhk_do_delta:
    movs r0, r5                /* settings */
    bl lab_apply_row
    cmp r0, #0
    beq lhk_done
    b lhk_save_redraw

lhk_do_reset:
    movs r0, r5
    bl lab_reset_recipe
    cmp r0, #0
    beq lhk_done
lhk_save_redraw:
    movs r0, r5
    bl save_films_asset
lhk_redraw:
    movs r0, r4
    ldr r3, =PANEL_REDRAW
    blx r3
lhk_done:
    pop {r4, r5, r6, r7, pc}

/*
 * Handle touch events while lab_mode == 1.
 * r0 = widget, r1 = settings, r2 = tail, r3 = touch_event
 */
.thumb_func
lab_handle_touch:
    push {r4, r5, r6, r7, lr}
    movs r4, r0                /* widget */
    movs r5, r1                /* settings */
    movs r6, r2                /* tail */
    ldr r0, [r3, #4]           /* phase */
    cmp r0, #2                 /* act on finger release */
    bne lht_done
    ldr r1, [r3, #0x24]        /* x */
    ldr r2, [r3, #0x28]        /* y */

    /* 1. < BACK button (x=140..260, y < 48 — outside Nikon's x=0..134 left rail!) */
    cmp r2, #48
    bhs lht_chk_reset
    cmp r1, #140
    blo lht_done
    movs r0, #130
    lsls r0, r0, #1            /* 260 */
    cmp r1, r0
    bhi lht_done
    movs r0, #0
    str r0, [r6, #12]          /* lab_mode = 0, lab_cursor = 0, lab_editing = 0 */
    b lhk_redraw

lht_chk_reset:
    /* 2. RESET RECIPE button (x=260..460, y=360..420) */
    movs r0, #180
    lsls r0, r0, #1            /* 360 */
    cmp r2, r0
    blo lht_chk_rows
    movs r0, #210
    lsls r0, r0, #1            /* 420 */
    cmp r2, r0
    bhi lht_done
    movs r0, #130
    lsls r0, r0, #1            /* 260 */
    cmp r1, r0
    blo lht_done
    movs r0, #230
    lsls r0, r0, #1            /* 460 */
    cmp r1, r0
    bhi lht_done
    movs r0, #4
    strb r0, [r6, #13]
    movs r0, #0
    strb r0, [r6, #14]
    b lhk_do_reset

lht_chk_rows:
    /* 3. Parameter rows 0..3 (y = 80..335, 64 px/row). */
    cmp r2, #80
    blo lht_done
    subs r2, #80
    lsrs r2, r2, #6            /* row 0..3 */
    cmp r2, #3
    bhi lht_done

    /* Check - button (x=240..324) or + button (x=536..620). */
    movs r3, #0
    cmp r1, #240
    blo lht_done
    ldr r0, =324
    cmp r1, r0
    bhi lht_chk_plus
    subs r3, #1                /* delta = -1 */
    b lht_apply
lht_chk_plus:
    ldr r0, =536
    cmp r1, r0
    blo lht_done
    movs r0, #155
    lsls r0, r0, #2            /* 620 */
    cmp r1, r0
    bhi lht_done
    movs r3, #1                /* delta = +1 */
lht_apply:
    strb r2, [r6, #13]         /* sync lab_cursor with tapped row */
    movs r0, #0
    strb r0, [r6, #14]
    movs r1, r2                /* row */
    movs r2, r3                /* delta */
    b lhk_do_delta
lht_done:
    pop {r4, r5, r6, r7, pc}

/*
 * Helper: apply delta (r2 = -1/+1) to row (r1 = 0..3) of focused film recipe in settings (r0).
 * Returns r0 = 1 if modified, 0 if out of range / invalid film.
 */
.thumb_func
lab_apply_row:
    push {r4, r5, lr}
    ldr r3, [r0, #60]          /* focused film */
    cmp r3, #4
    blo lar_no
    cmp r3, #11
    bhi lar_no
    subs r3, #4
    movs r4, #7
    muls r3, r4, r3
    ldr r4, =LAB_RECIPES_FROM_SETTINGS
    adds r4, r0, r4
    adds r4, #4
    adds r4, r4, r3            /* r4 = &recipe[style-4] */
    cmp r1, #0
    bne lar_r1
    ldrb r0, [r4]              /* contrast (0x7d..0x83) */
    adds r0, r0, r2
    cmp r0, #0x7d
    blt lar_no
    cmp r0, #0x83
    bgt lar_no
    strb r0, [r4]
    b lar_yes
lar_r1:
    cmp r1, #1
    bne lar_r2
    ldrb r0, [r4, #2]          /* saturation (0x7d..0x83) */
    adds r0, r0, r2
    cmp r0, #0x7d
    blt lar_no
    cmp r0, #0x83
    bgt lar_no
    strb r0, [r4, #2]
    b lar_yes
lar_r2:
    movs r3, #4                /* ab */
    cmp r1, #2
    beq lar_wb
    movs r3, #5                /* gm */
lar_wb:
    ldrsb r0, [r4, r3]
    adds r0, r0, r2
    cmp r0, #6
    bgt lar_no
    movs r5, #6
    rsbs r5, r5, #0
    cmp r0, r5
    blt lar_no
    strb r0, [r4, r3]
lar_yes:
    movs r0, #1
    pop {r4, r5, pc}
lar_no:
    movs r0, #0
    pop {r4, r5, pc}

/*
 * Helper: restore 7 factory default bytes for focused film in settings (r0).
 * Returns r0 = 1 on success, 0 if invalid film.
 */
.thumb_func
lab_reset_recipe:
    push {r4, lr}
    ldr r1, [r0, #60]
    cmp r1, #4
    blo lrr_no
    cmp r1, #11
    bhi lrr_no
    subs r1, #4
    movs r2, #7
    muls r1, r2, r1
    ldr r2, =LAB_RECIPES_FROM_SETTINGS
    adds r2, r0, r2
    adds r2, #4
    adds r2, r2, r1            /* dst = &recipe[style-4] */
    adr r3, lab_defaults
    adds r3, r3, r1            /* src = &lab_defaults[style-4] */
    movs r4, #0
lrr_lp:
    ldrb r0, [r3, r4]
    strb r0, [r2, r4]
    adds r4, #1
    cmp r4, #7
    blo lrr_lp
    movs r0, #1
    pop {r4, pc}
lrr_no:
    movs r0, #0
    pop {r4, pc}

/*
 * Recompute J5F2 header + FNV-1a checksum and persist 64 bytes to /sd0/J5FILM/DATA/FILMS.BIN.
 * r0 = settings
 */
.thumb_func
save_films_asset:
    push {r4, r5, r6, r7, lr}
    sub sp, #8
    movs r4, r0                /* settings */
    ldr r1, =LAB_RECIPES_FROM_SETTINGS
    adds r5, r4, r1            /* r5 = recipes_base (64 B) */
    ldr r0, =0x3246354a        /* "J5F2" */
    str r0, [r5]
    movs r0, r5
    movs r1, #60
    ldr r2, =0x811c9dc5
    ldr r3, =0x01000193
sfa_hash:
    ldrb r6, [r0]
    eors r2, r6
    muls r2, r3, r2
    adds r0, #1
    subs r1, #1
    bne sfa_hash
    str r2, [r5, #60]
    movs r0, #1
    strb r0, [r4, #21]         /* page2_loaded = 1 */

    movs r0, #0
    str r0, [sp]
    str r0, [sp, #4]
    mov r0, sp
    adr r1, lab_films_file
    ldr r2, =0x301             /* O_WRONLY | O_CREAT | O_TRUNC */
    ldr r3, =0x000827b9        /* File open (0x2808) */
    blx r3
    ldr r1, =0xf0000000
    cmp r0, r1
    bne sfa_done
    mov r0, sp
    movs r1, r5
    movs r2, #64
    ldr r3, =0x00082821        /* File write (0x2870) */
    blx r3
    mov r0, sp
    ldr r3, =0x000827fd        /* File close (0x284c) */
    blx r3
sfa_done:
    add sp, #8
    pop {r4, r5, r6, r7, pc}

.ltorg
.balign 4
lab_films_file:
    .asciz "/sd0/J5FILM/DATA/FILMS.BIN"
.balign 4
lab_defaults:
    .byte 0x80, 0x80, 0x80, 0x80, 0, 0, 0      /* 05 CineStill 800T */
    .byte 0x80, 0x80, 0x80, 0x80, 0, 0, 0      /* 06 Velvia 50 */
    .byte 0x83, 0x80, 0x80, 0x80, 0, 0, 1      /* 07 Tri-X 400 */
    .byte 0x7f, 0x81, 0x80, 0x80, 0, 0, 1      /* 08 Ilford HP5 */
    .byte 0x80, 0x80, 0x80, 0x80, 0, 0, 0      /* 09 Portra 400 */
    .byte 0x80, 0x80, 0x80, 0x80, 0, 0, 0      /* 10 Gold 200 */
    .byte 0x82, 0x7f, 0x80, 0x80, 0, 0, 1      /* 11 Acros 100 */
    .byte 0x80, 0x80, 0x80, 0x80, 0, 0, 0      /* 12 Ektar 100 */
.balign 4
