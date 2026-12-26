.balign 2
.thumb_func
redraw_shelf:
    movs r2, #0
    b shelf_frame
.thumb_func
refresh_shelf:
    movs r2, #0xd8
shelf_frame:
    push {r4, r5, r6, lr}
    movs r4, r0
    ldr r5, =0x002f67a9        /* Stock Display redraw (0x2767f8); +0xd8 = refresh. */
    adds r5, r5, r2
    bl is_shelf_ready
    cmp r0, #1
    bne stock_frame
    ldr r6, =0x003cde0f        /* Display service. */
    blx r6
    ldr r1, =0x003ce127        /* Prepare the current window. */
    blx r1
    blx r6
    adr r1, shelf_bounds
    ldr r2, =0x003ce127
    adds r2, #0x60             /* 0x003ce187: Invalidate the full LCD area. */
    blx r2
    movs r0, r4
    bl paint_shelf
    cmp r0, #1
    bne stock_frame
    blx r6
    movs r1, #1
    movs r2, #0
    ldr r3, =0x003cdf53        /* Finish presenting the frame. */
    blx r3
    pop {r4, r5, r6, pc}
stock_frame:
    movs r0, r4
    blx r5
    pop {r4, r5, r6, pc}

.thumb_func
previous_shelf_card:
    ldr r2, =0x002f72f1        /* Stock previous choice (0x277340). */
    movs r1, #0
    b move_shelf_choice
.thumb_func
next_shelf_card:
    ldr r2, =0x002f74d1        /* Stock next choice (0x277520). */
    movs r1, #1
move_shelf_choice:
    push {r4, r5, r6, lr}
    movs r4, r0
    movs r5, r2
    movs r6, r1
    bl is_shelf_ready
    cmp r0, #1
    bne stock_frame
.ifdef STAGE_UI
    ldrb r0, [r3, #12]
    cmp r0, #0
    beq shelf_move_card
    movs r0, r4
    movs r2, r3
    movs r3, r6                /* 0 = prev/CCW, 1 = next/CW */
    b call_lab_key
shelf_move_card:
.endif
    cmp r6, #0
    bne move_next
    cmp r2, #0
    bne move_dec
    movs r2, #14
    b store_cursor
move_dec:
    subs r2, #1
    b store_cursor
move_next:
    adds r2, #1
    cmp r2, #15
    blo store_cursor
    movs r2, #0
store_cursor:
    movs r0, #0
    strb r0, [r3, #4]           /* A dial event cancels an unfinished touch. */
    ldrb r3, [r3, #7]
    cmp r2, #11
    bhi keep_page
    lsrs r3, r2, #2
keep_page:
    movs r0, r4
    ldr r6, =MOTION_SELECT
    blx r6
    pop {r4, r5, r6, pc}

.thumb_func
leave_shelf:
    push {r4, r5, r6, lr}
    movs r4, r0
    ldr r5, =0x002f76c9        /* 0x002f76c9 + 0xc8 = 0x002f7791 (Stock Left/Back). */
    adds r5, #0xc8
    bl is_shelf_ready
    cmp r0, #1
    bne stock_frame
.ifdef STAGE_UI
    ldrb r0, [r3, #12]         /* If in Darkroom Lab mode, Back exits edit mode or returns to Shelf! */
    cmp r0, #0
    beq leave_to_setup
    movs r0, r4
    movs r2, r3
    movs r3, #4                /* 4 = Back / Left */
    b call_lab_key
leave_to_setup:
.endif
    movs r0, #0
    strb r0, [r3, #6]          /* Clear panel_active before returning to Setup. */
    b stock_frame

.thumb_func
apply_shelf_ok:
    movs r2, #0
    movs r1, #2
    b apply_shelf_confirm
.thumb_func
apply_shelf_right:
    movs r2, #0x80
    lsls r2, r2, #1            /* +0x100 = 0x002f77c9 (Stock Display Right). */
    movs r1, #3
apply_shelf_confirm:
    push {r4, r5, r6, lr}
    movs r4, r0
    ldr r5, =0x002f76c9        /* Stock Display OK handler (0x277718). */
    adds r5, r5, r2
    movs r6, r1
    bl is_shelf_ready
    cmp r0, #1
    bne stock_frame
.ifdef STAGE_UI
    ldrb r0, [r3, #12]
    cmp r0, #0
    beq confirm_shelf_item
    movs r0, r4
    movs r2, r3
    movs r3, r6                /* 2 = OK, 3 = Right */
call_lab_key:
    ldr r6, =LAB_KEY
    blx r6
    pop {r4, r5, r6, pc}
confirm_shelf_item:
.endif
    movs r5, #0
    strb r5, [r3, #4]
    str r5, [r1, #52]
    movs r0, r4
    bl apply_panel_selection
    pop {r4, r5, r6, pc}

/* r0 = widget, r1 = settings, r2 = cursor (0..11 film, 12 grain, 13 date, 14 roll). */
.thumb_func
apply_panel_selection:
    push {r4, r5, lr}
    movs r4, r0
    movs r5, r1
    cmp r2, #12
    blo apply_film
    cmp r2, #13
    beq toggle_date
    subs r2, #11               /* 12 -> 1 (grain), 14 -> 3 (roll) */
cycle_mod4:
    ldrb r3, [r1, r2]
    adds r3, #1
    lsls r3, r3, #30
    lsrs r3, r3, #30
    strb r3, [r1, r2]
    b apply_persist
toggle_date:
    ldrb r3, [r1, #22]
    movs r2, #1
    eors r3, r2
    strb r3, [r1, #22]         /* 0=OFF, 1=ON */
    b apply_persist
apply_film:
.ifdef STAGE_UI
    movs r0, r1
    movs r1, r2
    ldr r3, =REW_SWITCH_FILM   /* Preserve per-film shots (and auto-rewind if active roll is full!) */
    blx r3
.else
    ldrb r3, [r1]
    cmp r3, r2
    beq skip_roll_reset
    movs r3, #0
    strb r3, [r1, #20]         /* Loading a different film resets shots to 0. */
skip_roll_reset:
    strb r2, [r1]              /* Store active film style (0..11). */
.endif
apply_persist:
    movs r0, r5
    ldr r3, =STATE_SAVE
    blx r3
    movs r0, r4
    bl redraw_shelf
    pop {r4, r5, pc}

.thumb_func
shelf_touch:
    push {r0, r1, r2, r3, r4, r5, r6, lr}
    bl is_shelf_ready
    cmp r0, #1
    beq touch_is_ready
    b stock_touch
touch_is_ready:
    movs r4, r3                /* tail pointer (+4 tap, +5 cursor, +6 active, +7 page, +12 lab_mode). */
    movs r5, r1                /* settings pointer. */
.ifdef STAGE_UI
    ldrb r0, [r4, #12]
    cmp r0, #0
    beq shelf_not_lab
    ldr r0, [sp]
    movs r2, r4
    ldr r3, [sp, #12]
    ldr r6, =LAB_TOUCH
    blx r6
    b touch_return
shelf_not_lab:
    /* Top bar taps (y < 38): x=92..175 REW, x=176..299 FILM, x=300..411 LAB, x=412..527 LUT. */
    ldr r3, [sp, #12]
    ldr r0, [r3, #4]
    cmp r0, #2
    bne shelf_check_motion
    ldr r0, [r3, #0x28]
    cmp r0, #38
    bhs shelf_check_motion
    ldr r0, [r3, #0x24]
    subs r0, #92
    blo shelf_check_motion
    movs r1, #2                /* 2 = REW (Rewind active roll!) */
    cmp r0, #84                /* x < 176 */
    blo shelf_tap_top
    subs r0, #84               /* r0 = x - 176 */
    movs r1, #0                /* 0 = FILM ON/OFF */
    cmp r0, #124               /* x < 300 */
    blo shelf_tap_top
    subs r0, #124              /* r0 = x - 300 */
    cmp r0, #112               /* x < 412 */
    blo shelf_tap_lab
    movs r1, #1                /* 1 = LUT strength */
    cmp r0, #228               /* x < 528 */
    bhs shelf_check_motion
shelf_tap_top:
    movs r0, r5
    ldr r6, =REW_SWITCH_FILM
    adds r6, #4                /* rew_toggle_top in REW_ARENA */
    blx r6
    b shelf_top_redraw
shelf_tap_lab:
    ldr r0, [r5, #60]
    subs r0, #4
    cmp r0, #7
    bhi shelf_check_motion
    movs r0, #1
    str r0, [r4, #12]          /* lab_mode = 1, lab_cursor = 0, lab_editing = 0 */
    str r1, [r5, #52]          /* r1 is already 0! */
shelf_top_redraw:
    ldr r0, [sp]
    bl redraw_shelf
    b touch_return
shelf_check_motion:
    movs r1, r5
.endif
    ldr r0, [sp]
    movs r2, r4
    ldr r3, [sp, #12]
    ldr r6, =MOTION_TOUCH
    blx r6
    cmp r0, #0
    bne touch_return
    ldr r3, [sp, #12]
    ldr r2, [r3, #4]
    cmp r2, #3
    beq touch_return
    /* Tabs have distinct down/up IDs 8, 9 and 10. Unsigned bounds also reject negative x. */
    ldr r0, [r3, #0x28]
    subs r0, #TABS_Y
    cmp r0, #TABS_HEIGHT
    bhs check_cards
    ldr r0, [r3, #0x24]
    ldr r1, =TABS_X
    subs r0, r0, r1
    .if TAB_WIDTH != 128
    .error "Tab hit-testing expects a 128-unit stride"
    .endif
    lsrs r1, r0, #7
    cmp r1, #2
    bhi cancel_tap
    adds r1, #8
    b hit_target
check_cards:
.ifdef STAGE_UI
    ldr r0,[r3,#0x28]
    subs r0,#68
    cmp r0,#225
    bhs check_bottom_pills
    ldr r0,[r3,#0x24]
    subs r0,#64
    blo cancel_tap
    movs r1,#1
stage_hit_slot:
    subs r0,#196
    blo hit_target
    adds r1,#1
    cmp r1,#3
    bls stage_hit_slot
    b cancel_tap
.else
    ldr r0, [r3, #0x28]
    subs r0, #CARD_Y
    cmp r0, #CARD_HEIGHT
    bhs check_bottom_pills
    ldr r0, [r3, #0x24]
    subs r0, #CARD_X
    movs r1, #1
hit_next:
    cmp r0, #CARD_WIDTH
    blo hit_target
    subs r0, #CARD_STEP
    adds r1, #1
    cmp r1, #CARD_COUNT
    bls hit_next
    b cancel_tap
.endif
check_bottom_pills:
    ldr r0, [r3, #0x28]
    ldr r1, =GRAIN_Y
    subs r0, r0, r1
    cmp r0, #GRAIN_HEIGHT
    bhs cancel_tap
    /* Three equally spaced bottom controls, with non-interactive gutters. */
    .if DATE_X-GRAIN_X != ROLL_X-DATE_X || DATE_WIDTH != GRAIN_WIDTH || ROLL_WIDTH != GRAIN_WIDTH
    .error "Bottom controls must share their size and spacing"
    .endif
    ldr r0, [r3, #0x24]
    subs r0, #GRAIN_X
    movs r1, #5
bottom_hit_next:
    cmp r0, #GRAIN_WIDTH
    blo hit_target
    subs r0, #(DATE_X-GRAIN_X)
    adds r1, #1
    cmp r1, #7
    bls bottom_hit_next
    b cancel_tap
hit_target:
    cmp r2, #1
    beq latch_tap
    ldrb r0, [r4, #4]
    cmp r0, r1
    bne cancel_tap
    movs r0, #0
    strb r0, [r4, #4]
    cmp r1, #8
    bhs select_tab
    cmp r1, #5
    bhs bottom_pill_tap
.ifdef STAGE_UI
    ldr r2,[r5,#60]
    cmp r1,#2
    beq commit_touch_cursor
    blo stage_tap_previous
    movs r0,#3
    ands r0,r2
    cmp r0,#3
    beq touch_return
    adds r2,#1
    b stage_tap_side
stage_tap_previous:
    movs r0,#3
    tst r0,r2
    beq touch_return
    subs r2,#1
stage_tap_side:
    ldrb r3,[r4,#7]
    b touch_browse
.else
    /* Card 1..4 on current page -> cursor = page*4 + (target - 1). */
    ldrb r2, [r4, #7]
    lsls r2, r2, #2
    adds r2, r2, r1
    subs r2, #1
    ldrb r0, [r4, #5]
    cmp r0, r2
    beq commit_touch_cursor
    ldrb r3, [r4, #7]
    b touch_browse
.endif
bottom_pill_tap:
    adds r2, r1, #7            /* target 5->12 (Grain), 6->13 (Date), 7->14 (Roll). */
commit_touch_cursor:
    strb r2, [r4, #5]
    ldr r0, [sp]               /* widget */
    movs r1, r5                /* settings */
    bl apply_panel_selection
    b touch_return
select_tab:
    subs r1, #8
    ldrb r0, [r4, #7]
    cmp r0, r1
    beq touch_return           /* Already here: keep both focus and screen. */
    movs r3, r1
    ldrb r2, [r5]
    lsrs r0, r2, #2
    cmp r0, r3
    beq touch_browse
    lsls r2, r3, #2
touch_browse:
    ldr r0, [sp]
    movs r1, r5
    ldr r6, =MOTION_SELECT
    blx r6
    b touch_return
latch_tap:
    strb r1, [r4, #4]
    b touch_return
cancel_tap:
    movs r0, #0
    strb r0, [r4, #4]
touch_return:
    pop {r0, r1, r2, r3, r4, r5, r6, pc}
stock_touch:
    ldr r4, [sp, #28]
    mov lr, r4
    ldr r4, =0x002f7aa9
    str r4, [sp, #28]
    pop {r0, r1, r2, r3, r4, r5, r6, pc}

.thumb_func
is_panel_active:
    ldr r2, =0x8092e988
    ldr r2, [r2]
    cmp r2, #0
    beq panel_inactive
    ldr r3, =0x00fe6fe4
    cmp r2, r3
    beq panel_inactive
    ldr r3, =SHELF_TAIL
    adds r2, r2, r3
    ldr r3, [r2]
    ldr r0, =SHELF_READY
    cmp r3, r0
    bne panel_inactive
    ldrb r3, [r2, #6]
    cmp r3, #1
    bne panel_inactive
    movs r0, #1
    bx lr
panel_inactive:
    movs r0, #0
    bx lr

.thumb_func
slide_damage_bounds:
    push {r0, r1, r2, r3, lr}
    bl is_panel_active
    cmp r0, #1
    bne slide_damage_stock
    ldr r1, [sp, #4]
    movs r3, #0
    strh r3, [r1]              /* clip.left = 0 instead of 134! */
slide_damage_stock:
    pop {r0, r1, r2, r3}
    ldr r2, =0x003ce187        /* Stock damage_bounds (0x34e1d6). */
    blx r2
    pop {pc}

.thumb_func
slide_transition_hook:
    push {r0, r1, r2, r3, lr}
    bl is_panel_active
    cmp r0, #1
    bne slide_run_stock
    ldr r0, [sp]
    movs r3, #0
    strh r3, [r0, #4]          /* dst.left = 0 (was 148). */
    strh r3, [r0, #12]         /* src.left = 0. */
    str r3, [r0, #0x24]        /* end_x = 0 (was 148). */
slide_run_stock:
    pop {r0, r1, r2, r3}
    ldr r2, =0x003b1d17        /* Stock slide runner (0x331d66). */
    blx r2
    pop {pc}

/*
 * Hook WindowManager::dispatchEvent hit-test at 0x003f06b4 (file 0x370704).
 * When Film Panel is active (Shelf or Darkroom Lab) and touch x < 148, return 0
 * so Nikon's left-rail Menu buttons NEVER steal focus or trigger, and the touch
 * is routed directly to shelf_touch!
 */
.thumb_func
touch_hittest_hook:
    push {r0, r1, r2, r3, lr}
    ldrh r0, [r3]              /* touch x from &pt (r3) */
    cmp r0, #148
    bhs thh_stock
    bl is_panel_active
    cmp r0, #1
    bne thh_stock
    pop {r0, r1, r2, r3}
    movs r0, #0
    pop {pc}
thh_stock:
    pop {r0, r1, r2, r3}
    pop {r1}                   /* original lr; sp is now 100% restored */
    mov lr, r1
    add r1, sp, #8             /* exact original instruction at 0x3f06b4 */
    bx r7                      /* tail-call r7 with exact stack & regs */

.ltorg
.balign 4
shelf_bounds:
    .short 0, 0, 720, 480
