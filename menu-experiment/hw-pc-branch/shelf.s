.syntax unified
.arch armv5te
.thumb
.text
.balign 4
.ifdef CARD_ASSET
    b redraw_shelf
    b refresh_shelf
    b initialize_card_shelf
    b previous_shelf_card
    b next_shelf_card
    b apply_shelf_ok
    b leave_shelf
    b apply_shelf_right
    b shelf_touch
    b paint_shelf
    b is_shelf_ready
    b slide_damage_bounds
    b slide_transition_hook
    b touch_hittest_hook
.else
.global draw_shelf
.thumb_func
draw_shelf:
    b paint_shelf
    nop
.global shelf_full_width
.thumb_func
shelf_full_width:
    b full_width
    nop
.endif

/*
 * Returns r0 = 1 if the Film Panel (node 332) is active and ready.
 * On success, also returns:
 *   r1 = settings pointer (HEAP + 0x3200)
 *   r2 = panel cursor (0..11 films, 12 grain, 13 date, 14 roll)
 *   r3 = tail pointer (HEAP + SHELF_TAIL) [CARD_ASSET only]
 */
.thumb_func
is_shelf_ready:
    ldrh r1, [r0, #0x38]
    movs r2, #166
    lsls r2, r2, #1             /* 332: Film Display native node. */
    cmp r1, r2
    bne not_handled
.ifdef STAGE_UI
    ldr r3, =0x8092c9bc        /* vgWritePixels */
    ldr r3, [r3]
    cmp r3, #0
    beq not_handled
.else
    ldr r3, =0x8092c9c8
    ldr r3, [r3]
    cmp r3, #0
    beq not_handled
    ldr r3, =0x8092c978
    ldr r3, [r3]
    cmp r3, #0
    beq not_handled
.endif
    ldr r3, =0x8092e988
    ldr r3, [r3]
    cmp r3, #0
    beq not_handled
    ldr r1, =0x00fe6fe4
    cmp r3, r1
    beq not_handled
    movs r1, #0x32
    lsls r1, r1, #8
    adds r1, r3, r1             /* Private Film settings block (HEAP + 0x3200). */
.ifdef CARD_ASSET
    ldr r2, =SHELF_TAIL
    adds r3, r3, r2
    ldr r0, [r3]
    ldr r2, =SHELF_READY
    cmp r0, r2
    bne not_handled
    ldrb r2, [r3, #5]           /* Panel cursor (0..14). */
.else
    ldr r2, =0x274              /* Offline preview uses widget+0x274 as cursor. */
    ldrb r2, [r0, r2]
.endif
    cmp r2, #14
    bhi not_handled
    movs r0, #1
    bx lr
not_handled:
    movs r0, #0
    bx lr

.ifndef CARD_ASSET
.thumb_func
full_width:
    b is_shelf_ready
.endif

/* One byte per conditional layer; the SD reader validates the same mask bound. */
.equ mask_count, 84
/* sp+0..19 = draw arguments and paint, +20/+24 = coordinates/palette,
 * +28 = geometry, +32..115 = visibility, +116 = motion, +120 = last fill color. */
.thumb_func
paint_shelf:
    push {r4, r5, r6, r7, lr}
    sub sp, #128
    bl is_shelf_ready
    movs r4, r0
    cmp r4, #0
    bne paint_ready
    b return_to_menu
paint_ready:
.ifdef CARD_ASSET
    ldr r0, [r1, #52]
    str r0, [sp, #116]         /* Snapshot both offsets for this presentation. */
    ldrb r6, [r3, #7]          /* Page 0..2. */
.ifdef STAGE_UI
    ldr r0,[r3,#8]
    str r0,[sp,#28]
    movs r5,r2
    cmp r5,#12
    blo stage_has_focus
    ldr r5,[r1,#60]
stage_has_focus:
    movs r0,#3
    ands r5,r0
    lsls r5,r5,#3
    movs r0,#52
    ldrsh r0,[r1,r0]
    subs r5,r5,r0
    bpl stage_lower
    movs r5,#0
stage_lower:
    cmp r5,#24
    bls stage_upper
    movs r5,#24
stage_upper:
    str r6,[sp,#120]           /* page (0..2) */
    str r5,[sp,#124]           /* pos_q3 (0..24) */
    ldr r0,[r3,#12]            /* [7:0]=lab_mode, [15:8]=lab_cursor, [23:16]=lab_editing */
    lsls r5,r0,#24
    lsrs r5,r5,#24
    str r5,[sp,#4]             /* lab_mode */
    lsrs r0,r0,#8
    str r0,[sp,#12]            /* lab_state = (lab_editing << 8) | lab_cursor */
    ldr r0,[r1,#60]            /* focused film 0..11 */
    cmp r0,#4
    blo stage_no_recipe
    subs r0,#4
    movs r5,#7
    muls r0,r5,r0
    ldr r5,=RECIPES_FROM_SETTINGS
    adds r5,r1,r5
    adds r5,#4
    adds r0,r5,r0
    str r0,[sp,#8]             /* recipe_ptr for focused film 4..11 */
stage_no_recipe:
.else
    adds r3, #12               /* Skip READY (4), state (4), and J5S8 magic (4). */
    str r3, [sp, #28]
.endif
.else
    lsrs r6, r2, #2
    cmp r6, #2
    bls preview_page_ok
    ldrb r0, [r1]
    lsrs r6, r0, #2
preview_page_ok:
.endif
.ifndef STAGE_UI
    cmp r6, #2
    bls page_num_ok
    movs r6, #0
page_num_ok:
.endif
    add r5, sp, #32
    movs r0, #0
    movs r3, #(mask_count/4)
clear_layers:
    stmia r5!, {r0}
    subs r3, #1
    bne clear_layers
    add r5, sp, #32
    strb r4, [r5, r2]          /* Current cursor. */
    movs r0, r6
    adds r0, #50
    strb r4, [r5, r0]          /* Current tab (50..52). */
.ifdef STAGE_UI
    ldr r0, [sp, #4]           /* lab_mode */
    cmp r0, #0
    bne stage_lab_vis
    /* Shelf mode: mask 18 = bottom pills/hints, mask 16 = LAB button (for films 4..11). */
    strb r4, [r5, #18]
    ldr r0, [r1, #60]
    subs r0, #4
    cmp r0, #7
    bhi stage_shelf_vis_ok
    strb r4, [r5, #16]
stage_shelf_vis_ok:
    ldr r0, [sp, #124]         /* pos_q3 (0..24) */
    adds r0, #4
    lsrs r0, r0, #3            /* selected slot 0..3 */
    adds r0, #60
    strb r4, [r5, r0]          /* Active page dot & film title/brand/desc (60..63). */
    b stage_vis_cont
stage_lab_vis:
    /* Lab mode: only mask 17 (Darkroom Lab UI) + mask 72+style (IN CAMERA). */
    movs r0, #0
    strb r0, [r5, r2]          /* clear cursor highlight */
    movs r3, r6
    adds r3, #50
    strb r0, [r5, r3]          /* clear shelf tabs */
    strb r4, [r5, #17]         /* Darkroom Lab chrome */
    ldrb r0, [r1]
    cmp r0, #11
    bls lab_style_ok
    movs r0, #0
lab_style_ok:
    adds r0, #72
    strb r4, [r5, r0]          /* IN CAMERA */
    b stage_call_fb
stage_vis_cont:
.endif
    ldrb r0, [r1]              /* Active film style (0..11). */
    cmp r0, #11
    bls style_ok
    movs r0, #0
style_ok:
    movs r3, r0
    adds r3, #72
    strb r4, [r5, r3]          /* Loaded name remains visible on every page. */
.ifndef STAGE_UI
    lsrs r3, r0, #2
    cmp r3, r6
    bne mark_grain
    adds r0, #60
    strb r4, [r5, r0]          /* Underline only the loaded film's own card. */
.endif
mark_grain:
    movs r3, #3
.ifdef STAGE_UI
    ldrb r0, [r1, #2]          /* LUT strength (0..3 -> masks 53..56: 1.5x/2.0x/0.5x/1.0x). */
    ands r0, r3
    adds r0, #53
    strb r4, [r5, r0]
.endif
    ldrb r0, [r1, #1]          /* Grain strength (0..3). */
    ands r0, r3
    adds r0, #44
    strb r4, [r5, r0]

    ldrb r7, [r1, #3]          /* Roll mode (0..3), keep masked in r7 for ROLL FULL check. */
    ands r7, r3
    movs r0, r7
    adds r0, #40
    strb r4, [r5, r0]

    ldrb r0, [r1, #22]         /* Date stamp toggle (0..1); r4 is already 1! */
    ands r0, r4
    adds r0, #48
    strb r4, [r5, r0]

    ldrb r0, [r1, #20]         /* Shot counter (0..99). */
    cmp r0, #99
    bls shots_ok
    movs r0, #99
shots_ok:
.ifdef STAGE_UI
    /* Set mask 15 (ROLL FULL badge) when roll != 0 (1=12, 2=24, 3=36) and shots >= roll * 12. */
    cmp r7, #0
    beq roll_not_full
    lsls r3, r7, #3
    lsls r7, r7, #2
    adds r3, r3, r7            /* roll * 12 */
    cmp r0, r3
    blo roll_not_full
    strb r4, [r5, #15]
roll_not_full:
.endif
    movs r3, #0
div10_loop:
    cmp r0, #10
    blo div10_done
    subs r0, #10
    adds r3, #1
    b div10_loop
div10_done:
    adds r3, #20
    strb r4, [r5, r3]
    adds r0, #30
    strb r4, [r5, r0]

.ifdef STAGE_UI
stage_call_fb:
    ldr r0, [sp, #28]          /* stage_buf */
    mov r1, sp                 /* frame_sp */
    bl stage_render_fb
    movs r4, r0
    b return_to_menu
.else
    movs r4, r5                /* Callee-saved visibility table during native drawing. */
    add r0, sp, #8
    ldr r1, =0x003e4435        /* Paint constructor. */
    blx r1
    add r0, sp, #8
    ldr r1, =0x003e4445        /* Create fill and stroke paints. */
    blx r1
    ldr r0, [sp, #12]
    cmp r0, #0
    beq no_paint
.ifdef CARD_ASSET
    ldr r5, [sp, #28]
    ldr r6, =SHELF_RECT_COUNT
    movs r0, #16
.else
    adr r5, rectangles
    ldr r6, [r5]
    ldr r0, [r5, #4]
.endif
    adds r0, r5, r0
    str r0, [sp, #20]          /* Float coordinate table. */
.ifdef CARD_ASSET
    ldr r0, =SHELF_PALETTE_OFFSET
.else
    ldr r0, [r5, #8]
.endif
    adds r0, r5, r0
    str r0, [sp, #24]          /* RGBA palette. */
.ifdef CARD_ASSET
    ldr r0, =SHELF_RECORD_OFFSET
.else
    ldr r0, [r5, #12]
.endif
    adds r5, r5, r0
    movs r0, #255              /* No palette entry has been applied to this paint yet. */
    str r0, [sp, #120]
draw_next:
    ldrb r0, [r5]
    cmp r0, #255
    beq visible
    cmp r0, #mask_count
    bhs skip
    ldrb r0, [r4, r0]
    cmp r0, #0
    beq skip
visible:
    ldrb r0, [r5, #1]
    ldr r3, [sp, #120]
    cmp r0, r3
    beq fill_rectangle
    str r0, [sp, #120]
    lsls r0, r0, #2
    ldr r7, [sp, #24]
    adds r7, r7, r0
    ldrb r0, [r7, #3]          /* Alpha. */
    str r0, [sp]
    ldrb r1, [r7]
    ldrb r2, [r7, #1]
    ldrb r3, [r7, #2]
    add r0, sp, #8
    ldr r7, =0x003e49a5        /* Set the fill paint RGBA. */
    blx r7
fill_rectangle:
    ldr r7, [sp, #20]
    ldrh r0, [r5, #8]          /* Height and fill mode go on the stack. */
    lsls r0, r0, #2
    ldr r0, [r7, r0]
    str r0, [sp]
    movs r0, #2
    str r0, [sp, #4]
    ldrh r1, [r5, #2]
    ldrh r2, [r5, #4]
.ifdef CARD_ASSET
    ldr r0, [sp, #116]
    cmp r0, #0
    beq stationary
    ldr r3, =MOTION_COORDINATES
    blx r3
stationary:
.endif
    add r0, sp, #8
    lsls r1, r1, #2
    ldr r1, [r7, r1]
    lsls r2, r2, #2
    ldr r2, [r7, r2]
    ldrh r3, [r5, #6]
    lsls r3, r3, #2
    ldr r3, [r7, r3]
    ldr r7, =0x003e46b1        /* Stock filled-rectangle wrapper. */
    blx r7
skip:
    adds r5, #10
    subs r6, #1
    bne draw_next
.endif
.ifndef STAGE_UI
    movs r4, #1
    b finish
no_paint:
    movs r4, #0
finish:
    add r0, sp, #8
    ldr r1, =0x003e4461        /* Release paint and restore stock defaults. */
    blx r1
    add r0, sp, #8
    ldr r1, =0x003e443b        /* Paint-object destructor. */
    blx r1
.endif
return_to_menu:
    movs r0, r4
    add sp, #128
    pop {r4, r5, r6, r7, pc}
.ltorg
.balign 4
.ifndef CARD_ASSET
rectangles:
    .incbin "shelf-rectangles.bin"
.endif
