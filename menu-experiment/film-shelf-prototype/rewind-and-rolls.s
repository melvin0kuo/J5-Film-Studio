.syntax unified
.arch armv5te
.thumb
.text
.balign 4
    b rolls_load
    b rolls_save
    b switch_film_roll
    b run_rewind_anim
    b rew_toggle_top
    b rew_shortcut_open_film
    b rew_patch_shortcut_menu

/*
 * =========================================================================
 * Entry 0 (REW_ARENA + 0): Load per-film 12-roll shot counters from
 * /sd0/J5FILM/ROLLS.BIN (16 B: "J5C1" + 12 bytes shots_per_film[0..11])
 * into [settings + 80..91]. Backwards-compatible: if missing/corrupt,
 * zeros all 12 slots and seeds shots_per_film[active_style] = settings[20].
 * Arg: r0 = settings (HEAP + 0x3200)
 * =========================================================================
 */
.thumb_func
rolls_load:
    push {r4, r5, r6, r7, lr}
    sub sp, #28                /* +0..7: handle, +8..23: 16B file buf */
    movs r4, r0
    /* Default: zero settings[80..91] and seed active style from settings[20] */
    movs r5, r4
    adds r5, #80
    movs r1, #0
    str r1, [r5]
    str r1, [r5, #4]
    str r1, [r5, #8]
    ldrb r2, [r4]              /* active style 0..11 */
    cmp r2, #11
    bhi rl_try_open
    ldrb r3, [r4, #20]         /* active shots */
    strb r3, [r5, r2]
rl_try_open:
    movs r1, #0
    str r1, [sp]
    str r1, [sp, #4]
    mov r0, sp
    adr r1, rolls_file
    movs r2, #0                /* O_RDONLY */
    ldr r3, =0x000827b9        /* File open */
    blx r3
    ldr r1, =0xf0000000
    cmp r0, r1
    bne rl_done
    mov r0, sp
    add r1, sp, #8
    movs r2, #16
    ldr r3, =0x0008284f        /* File read */
    blx r3
    movs r6, r0
    mov r0, sp
    ldr r3, =0x000827fd        /* File close */
    blx r3
    cmp r6, #16
    bne rl_done
    ldr r0, [sp, #8]
    ldr r1, =0x3143354a        /* "J5C1" */
    cmp r0, r1
    bne rl_done
    /* Validate all 12 counts <= 99 and copy to settings[80..91] */
    add r1, sp, #12
    movs r2, #0
rl_cp:
    ldrb r0, [r1, r2]
    cmp r0, #99
    bls rl_cp_ok
    movs r0, #99
rl_cp_ok:
    strb r0, [r5, r2]
    adds r2, #1
    cmp r2, #12
    blo rl_cp
    /* Keep active style in sync with STATE.BIN's shots */
    ldrb r2, [r4]
    cmp r2, #11
    bhi rl_done
    ldrb r0, [r4, #20]
    strb r0, [r5, r2]
rl_done:
    add sp, #28
    pop {r4, r5, r6, r7, pc}

/*
 * =========================================================================
 * Entry 1 (REW_ARENA + 2): Save 12-roll shot counters to /sd0/J5FILM/ROLLS.BIN.
 * Arg: r0 = settings (HEAP + 0x3200)
 * =========================================================================
 */
.thumb_func
rolls_save:
    push {r4, r5, r6, r7, lr}
    sub sp, #28                /* +0..7: handle, +8..23: 16B file buf */
    movs r4, r0
    movs r5, r4
    adds r5, #80
    /* Sync active film's current shots into shots_per_film[style] */
    ldrb r2, [r4]
    cmp r2, #11
    bhi rs_pack
    ldrb r0, [r4, #20]
    strb r0, [r5, r2]
rs_pack:
    ldr r0, =0x3143354a        /* "J5C1" */
    str r0, [sp, #8]
    add r1, sp, #12
    movs r2, #0
rs_cp:
    ldrb r0, [r5, r2]
    strb r0, [r1, r2]
    adds r2, #1
    cmp r2, #12
    blo rs_cp
    movs r0, #0
    str r0, [sp]
    str r0, [sp, #4]
    mov r0, sp
    adr r1, rolls_file
    ldr r2, =0x301             /* O_WRONLY | O_CREAT | O_TRUNC */
    ldr r3, =0x000827b9
    blx r3
    ldr r1, =0xf0000000
    cmp r0, r1
    bne rs_done
    mov r0, sp
    add r1, sp, #8
    movs r2, #16
    ldr r3, =0x00082821        /* File write */
    blx r3
    mov r0, sp
    ldr r3, =0x000827fd        /* File close */
    blx r3
rs_done:
    add sp, #28
    pop {r4, r5, r6, r7, pc}

/*
 * =========================================================================
 * Entry 2 (REW_ARENA + 4): Switch active film while PRESERVING each film's
 * independent shot count! If selecting the ALREADY-ACTIVE film when its roll
 * is FULL (shots >= roll_limit), automatically triggers the Rewind animation!
 * Args: r0 = settings, r1 = new_style (0..11)
 * =========================================================================
 */
.thumb_func
switch_film_roll:
    push {r4, r5, lr}
    movs r4, r0                /* settings */
    movs r5, r4
    adds r5, #80               /* shots_per_film[0..11] */
    ldrb r2, [r4]              /* old_style */
    cmp r2, r1
    beq sfr_same_film
    /* Save old film's shots, switch to new film, restore new film's saved shots! */
    cmp r2, #11
    bhi sfr_set_new
    ldrb r3, [r4, #20]
    strb r3, [r5, r2]
sfr_set_new:
    strb r1, [r4]
    ldrb r3, [r5, r1]
    cmp r3, #99
    bls sfr_sh_ok
    movs r3, #0
sfr_sh_ok:
    strb r3, [r4, #20]
    pop {r4, r5, pc}

sfr_same_film:
    /* Pressing OK on the already-active film when ROLL FULL -> rewind! */
    ldrb r2, [r4, #3]          /* roll (0=INF, 1=12, 2=24, 3=36) */
    movs r3, #3
    ands r2, r3
    beq sfr_done               /* INF roll is never full */
    adr r3, rew_limits
    ldrb r2, [r3, r2]
    ldrb r3, [r4, #20]
    cmp r3, r2
    blo sfr_done
    movs r0, r4
    bl run_rewind_anim
sfr_done:
    pop {r4, r5, pc}

/*
 * =========================================================================
 * Entry 3 (REW_ARENA + 6): Smooth Animated Film Rewind!
 * Plays a cinema rewind animation directly on the live hardware LCD OSD
 * (FB0 & FB1, 1920-px stride, safe 128B stack frame + clean_dcache):
 *   - 320x84 centered dark charcoal modal with warm amber 2px border
 *   - Animated amber film-spool bar smoothly rewinding RIGHT -> LEFT (100% -> 0%)
 *   - Moving sprocket teeth along top & bottom of the film strip!
 * Then resets ONLY the active film's shot count to 0 (preserving all other 11
 * films' saved shot counts!) and saves STATE.BIN + ROLLS.BIN.
 * Arg: r0 = settings
 * =========================================================================
 */
.thumb_func
run_rewind_anim:
    push {r4, r5, r6, r7, lr}
    sub sp, #144               /* +0..111: buf_array (112B), +112: stride_bytes, +116: settings,
                                  +120: cur_step, +124: max_step, +128: fill_w, +132: fb0, +136: fb1 */
    str r0, [sp, #116]

    /* Check GuiCtx initialized flag; if not initialized (Unicorn), skip visual delay & just reset! */
    ldr r1, =0x80920e9c
    ldr r1, [r1]
    lsls r1, r1, #31
    bne rwa_has_gui
rwa_bail:
    b rwa_reset
rwa_has_gui:

    /* Read real HW OSD stride ([GuiCtx + 0x1a] << 2 = 7,680 B/row) */
    ldr r0, =0x80bd0cf0
    movs r1, #0x1a
    ldrsh r1, [r0, r1]
    ldr r2, =720
    cmp r1, r2
    bge rwa_str_ok
    ldr r1, =1920
rwa_str_ok:
    lsls r1, r1, #2
    str r1, [sp, #112]

    /* Query FB0 & FB1 via DisplayController->vtable[+0x5c](ctrl, 0x10, buf_array) */
    movs r1, #0
    str r1, [sp, #4]
    str r1, [sp, #8]
    ldr r4, =0x8091e864
    ldr r4, [r4]
    cmp r4, #0
    beq rwa_bail
    ldr r1, [r4]
    cmp r1, #0
    beq rwa_bail
    ldr r3, [r1, #0x5c]
    movs r0, r4
    movs r1, #0x10
    mov r2, sp
    blx r3

    /* Normalize FB0 & FB1 addresses */
    ldr r0, [sp, #4]
    bl rwa_norm_fb
    str r0, [sp, #132]
    ldr r0, [sp, #8]
    bl rwa_norm_fb
    str r0, [sp, #136]

    /* Determine animation steps: max(shots, 12), clamped <= 36 */
    ldr r4, [sp, #116]
    ldrb r0, [r4, #20]
    cmp r0, #12
    bhs rwa_st_lo
    movs r0, #12
rwa_st_lo:
    cmp r0, #36
    bls rwa_st_ok
    movs r0, #36
rwa_st_ok:
    str r0, [sp, #124]         /* max_step */
    str r0, [sp, #120]         /* cur_step = max_step -> 0 */

rwa_frame_loop:
    /* fill_w = (cur_step * 256) / max_step -> smooth right-to-left shrink! */
    ldr r0, [sp, #120]
    lsls r0, r0, #8
    ldr r1, [sp, #124]
    movs r2, #0
rwa_div:
    cmp r0, r1
    blo rwa_div_done
    subs r0, r0, r1
    adds r2, #1
    b rwa_div
rwa_div_done:
    str r2, [sp, #128]         /* fill_w (0..256) */

    /* Draw 320x84 rewind cinema modal at (x=200, y=198..281) into FB0 & FB1 */
    movs r4, #0
rwa_buf_lp:
    cmp r4, #0
    bne rwa_b1
    ldr r7, [sp, #132]
    b rwa_b_chk
rwa_b1:
    ldr r7, [sp, #136]
rwa_b_chk:
    cmp r7, #0
    beq rwa_next_buf

    ldr r1, [sp, #112]         /* stride_bytes */
    movs r2, #198
    muls r1, r2, r1
    adds r7, r7, r1
    ldr r2, =800               /* x = 200 * 4 */
    adds r7, r7, r2

    movs r6, #0                /* row = 0..83 */
rwa_row_lp:
    movs r0, r7
    movs r1, #0                /* x = 0..319 */
rwa_px_lp:
    /* 2px warm amber outer border */
    cmp r6, #2
    blo rwa_col_amber
    cmp r6, #82
    bhs rwa_col_amber
    cmp r1, #2
    blo rwa_col_amber
    ldr r3, =318
    cmp r1, r3
    bhs rwa_col_amber

    /* Animated 35mm film sprocket holes along rows 10..17 and 66..73! */
    cmp r6, #10
    blo rwa_chk_bar
    cmp r6, #18
    blo rwa_sprocket
    cmp r6, #66
    blo rwa_chk_bar
    cmp r6, #74
    bhs rwa_col_bg
rwa_sprocket:
    /* Moving sprocket phase: ((x + cur_step * 6) & 31) < 14 -> bright amber tooth */
    ldr r2, [sp, #120]
    lsls r3, r2, #2
    lsls r2, r2, #1
    adds r2, r2, r3            /* cur_step * 6 */
    adds r2, r2, r1
    movs r3, #31
    ands r2, r3
    cmp r2, #14
    blo rwa_col_sprocket
    b rwa_col_bg

rwa_chk_bar:
    /* Center rewind progress bar: rows 32..51 (20 px tall), x = 32..287 (256 px wide) */
    cmp r6, #32
    blo rwa_col_bg
    cmp r6, #52
    bhs rwa_col_bg
    cmp r1, #32
    blo rwa_col_bg
    ldr r3, =288
    cmp r1, r3
    bhs rwa_col_bg
    movs r2, r1
    subs r2, #32               /* bx = 0..255 */
    ldr r3, [sp, #128]         /* fill_w */
    cmp r2, r3
    bhs rwa_col_track
    ldr r2, =0xfff6ab11        /* warm amber film strip */
    cmp r6, #35
    bhi rwa_store
    ldr r2, =0xffffd870        /* specular top glow */
    b rwa_store

rwa_col_sprocket:
    ldr r2, =0xff9c7018        /* warm gold film sprocket holes */
    b rwa_store
rwa_col_amber:
    ldr r2, =0xfff6ab11
    b rwa_store
rwa_col_track:
    ldr r2, =0xff26262e
    b rwa_store
rwa_col_bg:
    ldr r2, =0xff121216
rwa_store:
    str r2, [r0]
    adds r0, #4
    adds r1, #1
    ldr r3, =320
    cmp r1, r3
    blo rwa_px_lp

    ldr r1, [sp, #112]
    adds r7, r7, r1
    adds r6, #1
    cmp r6, #84
    blo rwa_row_lp

rwa_next_buf:
    adds r4, #1
    cmp r4, #2
    blo rwa_buf_lp

    ldr r3, =0x000800e8        /* clean_dcache: flush animation frame to LCD! */
    blx r3

    /* Smooth ~45ms pacing loop on 200 MHz ARM926EJ-S */
    ldr r0, =600000
rwa_delay:
    subs r0, #1
    bne rwa_delay

    ldr r0, [sp, #120]
    cmp r0, #0
    beq rwa_reset
    subs r0, #1
    str r0, [sp, #120]
    b rwa_frame_loop

rwa_reset:
    /* Reset ONLY the active film's shot counter to 0 (preserving all other 11 canisters!) */
    ldr r4, [sp, #116]
    movs r0, #0
    strb r0, [r4, #20]
    ldrb r1, [r4]
    cmp r1, #11
    bhi rwa_done
    movs r2, r4
    adds r2, #80
    strb r0, [r2, r1]
rwa_done:
    add sp, #144
    pop {r4, r5, r6, r7, pc}

.thumb_func
rwa_norm_fb:
    cmp r0, #0
    beq rwa_nf_ret
    lsrs r1, r0, #28
    cmp r1, #4
    bhs rwa_nf_ret
    movs r1, #8
    lsls r1, r1, #28
    orrs r0, r1
rwa_nf_ret:
    bx lr

/* Toggle FILM ON/OFF (r1=0), cycle LUT 0..3 (r1=1), or Rewind active roll (r1=2), then save. */
.thumb_func
rew_toggle_top:
    cmp r1, #2
    beq rtt_rew
    ldrb r2, [r0, #2]
    movs r3, #0x80
    cmp r1, #0
    bne rtt_lut
    eors r2, r3
    b rtt_st
rtt_lut:
    movs r1, r2
    ands r2, r3
    adds r1, #1
    lsls r1, r1, #30
    lsrs r1, r1, #30
    orrs r2, r1
rtt_st:
    strb r2, [r0, #2]
    ldr r3, =REW_STATE_SAVE
    bx r3
rtt_rew:
    push {r4, lr}
    movs r4, r0
    bl run_rewind_anim
    movs r0, r4
    ldr r3, =REW_STATE_SAVE
    blx r3
    pop {r4, pc}

/*
 * Entry 5 (REW_ARENA + 10): Hook at 0x3ef446 (file 0x36f496, replacing bl #0x28dbae).
 * Args from 0x3ef3fa: r0 = caller_sp + 4 (so [r0 - 4] = assigned val 0..8), r1 = key, r2 = r4.
 * Always calls stock 0x28dbae first; if enabled (r0 != 0) AND val == 7 ("Film10"), sets
 * open_film_direct = 1 at tail+15, posts native MENU (7, 3), and returns 0 so 0x3ef3fa exits cleanly!
 */
.thumb_func
rew_shortcut_open_film:
    push {r4, lr}
    subs r4, r0, #4            /* r4 = &val ([caller_sp]) */
    ldr r3, =0x0028dbaf        /* Stock enable check (0x28dbae) */
    blx r3
    cmp r0, #0
    beq rsof_pass              /* Disabled/busy -> return 0 */
    ldr r1, [r4]               /* assigned val (0..8) */
    cmp r1, #7
    bne rsof_pass              /* Not Film10 -> return stock r0 untouched! */
    sub sp, #0x34
    ldr r0, =0x8092e988
    ldr r0, [r0]
    cmp r0, #0
    beq rsof_done
    ldr r1, =0x00fe6fe4
    cmp r0, r1
    beq rsof_done
    ldr r1, =0x1032c           /* SHELF_TAIL */
    adds r0, r0, r1
    movs r1, #1
    strb r1, [r0, #15]         /* open_film_direct = 1 at tail+15 */
    movs r2, #3                /* MENU screen ID */
    movs r1, #7                /* UI transition event */
    mov r0, sp
    ldr r3, =0x003fa989        /* create UI transition event */
    blx r3
    mov r0, sp
    ldr r3, =0x004d0773        /* post UI event */
    blx r3
    mov r0, sp
    ldr r3, =0x003fa99b        /* destroy UI event */
    blx r3
rsof_done:
    add sp, #0x34
    movs r0, #0                /* Return 0 so 0x3ef44c branches cleanly to exit! */
rsof_pass:
    pop {r4, pc}

/*
 * Entry 6 (REW_ARENA + 12): Append "Film10" (cap=0x3b6, val=7) as 8th option to BOTH:
 *   - XCQi Custom Delete button menu (HEAP + 0x1e90, key=0xad)
 *   - Stock Nikon Assign Fn button menu (HEAP + 0x1d40, key=0xa4)
 * Arg: r0 = HEAP (from [0x8092e988])
 */
.thumb_func
rew_patch_shortcut_menu:
    push {r4, r5, r6, lr}
    cmp r0, #0
    beq rpsm_ret
    ldr r1, =0x00fe6fe4
    cmp r0, r1
    beq rpsm_ret
    movs r4, r0                /* r4 = HEAP */
    ldr r5, =0x3280
    adds r5, r4, r5            /* r5 = HEAP + 0x3280 (96B option array) */
    /* Copy 7 stock Fn/Delete options (84 B = 21 words) from 0x00fe6ec4 */
    ldr r1, =0x00fe6ec4
    movs r2, r5
    movs r3, #21
rpsm_cp:
    ldmia r1!, {r6}
    stmia r2!, {r6}
    subs r3, #1
    bne rpsm_cp
    /* Append 8th option: cap=0x03b6 ("Film10"), val_w=0x0107 (val=7), sub=0xffff, 0xffff, 0, 0 */
    ldr r6, =0x010703b6
    str r6, [r2]
    movs r6, #0
    mvns r6, r6                /* 0xffffffff */
    str r6, [r2, #4]
    movs r6, #0
    str r6, [r2, #8]
    /* Update Delete button node (HEAP + 0x1e90) and Fn button node (HEAP + 0x1d40): count=8, ptr=r5 */
    movs r6, #8
    ldr r1, =0x1e90
    adds r1, r4, r1
    strb r6, [r1, #17]
    str r5, [r1, #20]
    ldr r1, =0x1d40
    adds r1, r4, r1
    strb r6, [r1, #17]
    str r5, [r1, #20]
rpsm_ret:
    pop {r4, r5, r6, pc}

.ltorg
.balign 4
rew_limits:
    .byte 99, 12, 24, 36
.balign 4
rolls_file:
    .asciz "/sd0/J5FILM/ROLLS.BIN"
.balign 4
