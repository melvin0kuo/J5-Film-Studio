.syntax unified
.arch armv5te
.thumb
.text
.balign 4
    b transition_to
    b browse_gesture
    b shifted_indices

/* r0 widget, r1 settings, r2 new cursor, r3 new page. */
.thumb_func
transition_to:
    push {r4, r5, r6, r7, lr}
    sub sp, #4
    movs r4, r0
    movs r5, r1
.ifdef STAGE_UI
    ldr r6,=TAIL_FROM_SETTINGS
    adds r6,r1,r6
    ldrb r0,[r6,#7]
    ldr r1,[r5,#60]
    strb r3,[r6,#7]
    strb r2,[r6,#5]
    cmp r2,#12
    bhs stage_keep_focus
    str r2,[r5,#60]
stage_keep_focus:
    adds r5,#52
    movs r7,#0
    ldrsh r6,[r5,r7]
    str r7,[r5]
    cmp r0,r3
    bne stage_drop
    cmp r2,#12
    bhs stage_settle
    subs r2,r2,r1
    beq stage_settle
    lsls r2,r2,#3
    adds r6,r6,r2
    b stage_ease
stage_drop:
    movs r6,#12
    cmp r3,r0
    bhi stage_vertical
    rsbs r6,r6,#0
stage_vertical:
    adds r5,#2
stage_ease:
    /* Close half the remaining gap per presentation and settle as soon as |gap| <= 1 (3-4 smooth frames). */
    asrs r2,r6,#31
    subs r6,r6,r2
    asrs r6,r6,#1
    adds r0,r6,#1
    cmp r0,#2
    bls stage_settle
    strh r6,[r5]
    bl present_frame
    b stage_ease
stage_settle:
    strh r7,[r5]
.else
    adds r5, #52              /* two signed halfwords: horizontal and vertical shift */
    ldr r6, =TAIL_FROM_SETTINGS
    adds r6, r1, r6
    ldrb r0, [r6, #7]
    ldrb r1, [r6, #5]
    strb r3, [r6, #7]
    strb r2, [r6, #5]
    movs r7, #0
    str r7, [r5]
    cmp r3, r0
    beq within_page
    movs r6, #10
    movs r7, #3
    adds r5, #2
    cmp r3, r0
    b switch_direction
within_page:
    cmp r1, #12
    bhs final_frame
    cmp r2, #12
    bhs final_frame
    cmp r2, r1
    beq final_frame
    movs r6, #16
    movs r7, #4
    cmp r2, r1
switch_direction:
    bhi run_frames
    rsbs r6, r6, #0
    rsbs r7, r7, #0
run_frames:
    strh r6, [r5]
    bl present_frame
    strh r7, [r5]
    bl present_frame
    movs r0, #0
    strh r0, [r5]
.endif
final_frame:
    bl present_frame
    add sp, #4
    pop {r4, r5, r6, r7, pc}
.thumb_func
present_frame:
    movs r0, r4
    ldr r3, =PANEL_REDRAW
    bx r3

/* r0 widget, r1 settings, r2 tail, r3 Nikon touch event. Returns 1 when
 * consumed. The lexical hit test handles ordinary taps when this returns 0.
 * +48/+50 start x/y, +52/+54 paint offset, +56 tap slop exceeded.
 * tail+4 1..4 card, 5..10 control, 11 two-finger Home, 12 cancelled. */
.thumb_func
browse_gesture:
    push {r4, r5, r6, r7, lr}
    sub sp, #4
    str r0, [sp]
    movs r4, r1
    movs r5, r2
    movs r6, r3
    ldr r7, [r6, #4]
    cmp r7, #4
    beq cancel_early
    cmp r7, #5
    beq cancel_early
    cmp r7, #1
    blo finish_early
    cmp r7, #3
    bhi finish_early
    ldrb r1, [r5, #4]
    ldr r0, [r6, #0x44]
    cmp r0, #2
    bhi cancel_early
    cmp r1, #12
    bne check_two
    cmp r7, #1
    bne finish_early
check_two:
    cmp r0, #2
    bne single_finger
    movs r0, #11
    strb r0, [r5, #4]
    b restore_offset
single_finger:
    cmp r1, #11
    bne check_start
    cmp r7, #1
    beq check_start
    cmp r7, #2
    bne finish_early
    cmp r0, #0
    bne finish_early
    ldrb r2, [r4]
    lsrs r3, r2, #2
    b navigate
cancel_early:
    b gesture_cancel
finish_early:
    b gesture_finish
check_start:
    ldr r0, [r6, #0x24]
    ldr r2, [r6, #0x28]
    movs r3, #45
    lsls r3, r3, #4
    cmp r0, r3
    .ifdef STAGE_UI
    bhs cancel_early
    .else
    bhs gesture_cancel
    .endif
    movs r3, #240
    lsls r3, r3, #1
    cmp r2, r3
    .ifdef STAGE_UI
    bhs cancel_early
    .else
    bhs gesture_cancel
    .endif
.ifdef STAGE_UI
    cmp r7, #1
    bne check_displacement
    strh r0, [r4, #48]
    strh r2, [r4, #50]
    movs r0, #0
    str r0, [r4, #56]
    ldr r1, [r4, #52]          /* Restart cleanly if the previous contact lost its release. */
    cmp r1, #0
    beq new_pass_tap
    str r0, [r4, #52]
    ldr r0, [sp]
    ldr r1, =PANEL_REDRAW
    blx r1
new_pass_tap:
    b pass_tap
check_displacement:
    cmp r1, #1
    blo gesture_finish
    ldrh r1, [r4, #48]
    subs r0, r0, r1             /* dx */
    ldrh r1, [r4, #50]
    subs r2, r2, r1             /* dy */
    movs r1, r0
    bpl abs_x
    rsbs r1, r1, #0
abs_x:
    movs r6, r2
    bpl abs_y
    rsbs r6, r6, #0
abs_y:
    cmp r1, #12
    bhi was_dragged
    cmp r6, #12
    bhi was_dragged
    ldr r0, [r4, #56]
    cmp r0, #0
    beq pass_tap
    b no_swipe
.else
    movs r3, r4
    adds r3, #48
    cmp r7, #1
    bne check_displacement
    strh r0, [r3]
    strh r2, [r3, #2]
    movs r0, #0
    strb r0, [r3, #8]
    ldr r1, [r3, #4]           /* Restart cleanly if the previous contact lost its release. */
    cmp r1, #0
    beq pass_tap
    str r0, [r3, #4]
    ldr r0, [sp]
    ldr r1, =PANEL_REDRAW
    blx r1
    b pass_tap
check_displacement:
    cmp r1, #1
    blo gesture_finish
    ldrh r1, [r3]
    subs r0, r0, r1             /* dx */
    ldrh r1, [r3, #2]
    subs r2, r2, r1             /* dy */
    movs r1, r0
    bpl abs_x
    rsbs r1, r1, #0
abs_x:
    movs r6, r2
    bpl abs_y
    rsbs r6, r6, #0
abs_y:
    cmp r1, #12
    bhi was_dragged
    cmp r6, #12
    bhi was_dragged
    ldrb r0, [r3, #8]
    cmp r0, #0
    beq pass_tap
    b no_swipe
.endif
was_dragged:
    ldrb r3, [r5, #4]
    cmp r3, #4
    bhi gesture_cancel
    movs r3, #1
.ifdef STAGE_UI
    str r3,[r4,#56]            /* Private word, cleared once per contact. */
.else
    mov ip, r0
    movs r0, r4
    adds r0, #56
    strb r3, [r0]
    mov r0, ip
.endif
    cmp r7, #2                  /* Only release changes the selection. */
    bne drag_preview
    cmp r1, r6
    blo vertical_swipe
    lsls r6, r6, #1
    cmp r1, r6
    blo gesture_cancel
    cmp r1, #44
    blo gesture_cancel
    ldrb r2, [r5, #5]
    cmp r2, #11
    bls horizontal_step
    ldrb r2, [r5, #7]          /* Wheel was on a footer control. */
    lsls r2, r2, #2
horizontal_step:
    cmp r0, #0
    bpl prev_film
    adds r2, #1
    cmp r2, #11
    bhi gesture_cancel
    b film_page
prev_film:
    subs r2, #1
    bcc gesture_cancel
film_page:
    lsrs r3, r2, #2
    b navigate
vertical_swipe:
    lsls r1, r1, #1
    cmp r6, r1
    blo gesture_cancel
    cmp r6, #44
    blo gesture_cancel
    ldrb r3, [r5, #7]
    cmp r2, #0
    bpl prev_page
    adds r3, #1
    cmp r3, #2
    bhi gesture_cancel
    b page_cursor
prev_page:
    subs r3, #1
    bcc gesture_cancel
page_cursor:
    ldrb r2, [r4]
    lsrs r0, r2, #2
    cmp r0, r3
    beq navigate
    lsls r2, r3, #2
navigate:
    movs r0, #0
    strb r0, [r5, #4]
    ldr r0, [sp]
    movs r1, r4
    bl transition_to
    b gesture_finish
drag_preview:
    /* Present only when crossing a displacement band, not on every move event. */
    cmp r1, r6
    blo preview_vertical
    lsls r6, r6, #1
    cmp r1, r6
    blo restore_offset
.ifdef STAGE_UI
    /* One pose every 24 LCD units. Keep the absolute rotation of both cans. */
    adds r1,#12
    movs r2,#0
stage_drag_step:
    cmp r1,#24
    blo stage_drag_sign
    subs r1,#24
    adds r2,#1
    cmp r2,#8
    blo stage_drag_step
stage_drag_sign:
    cmp r0,#0
    bpl positive_x
    rsbs r2,r2,#0
.else
    movs r2, #4
    cmp r1, #44
    blo preview_x_sign
    movs r2, #16
preview_x_sign:
    cmp r0, #0
    bpl positive_x
    rsbs r2, r2, #0
.endif
positive_x:
    lsls r2, r2, #16
    lsrs r2, r2, #16
    b update_offset
preview_vertical:
    lsls r1, r1, #1
    cmp r6, r1
    blo restore_offset
    movs r0, #3
    cmp r6, #44
    blo preview_y_sign
    movs r0, #10
preview_y_sign:
    cmp r2, #0
    bpl positive_y
    rsbs r0, r0, #0
positive_y:
    lsls r2, r0, #16
    b update_offset
no_swipe:
    cmp r7, #2
    bne restore_offset
gesture_cancel:
    movs r0, #12
    strb r0, [r5, #4]
restore_offset:
    movs r2, #0
update_offset:
    ldr r1, [r4, #52]
    cmp r2, r1
    beq gesture_finish
    str r2, [r4, #52]
    ldr r0, [sp]
    ldr r3, =PANEL_REDRAW
    blx r3
gesture_finish:
    movs r0, #1
    b gesture_return
pass_tap:
    movs r0, #0
gesture_return:
    add sp, #4
    pop {r4, r5, r6, r7, pc}
.thumb_func
shifted_indices:
.ifdef STAGE_UI
    /* Read only into a dedicated UI allocation and retain it for later Film opens.
     * r0 open file, r1 tail. File length and the compiled digest must both match. */
    push {r3,r4,r5,r6,r7,lr}
    movs r4,r0
    movs r5,r1
    ldr r6,=SHELF_BYTES
    ldr r1,[r5,#8]
    cmp r1,#0
    bne stage_read
    movs r0,#0x2c
    lsls r0,r0,#12             /* 0x2c000 = 176 KB (hardware-proven reliable on J5!) */
    ldr r3,=0x8082edb8
    blx r3
    str r0,[r5,#8]
    movs r1,r0
    beq stage_close_file
stage_read:
    movs r0,r4
    adds r2,r6,#1
    ldr r3,=0x0008284f
    blx r3
stage_close_file:
    movs r7,r0
    movs r0,r4
    ldr r3,=0x000827fd
    blx r3
    cmp r7,r6
    bne stage_read_fail
    ldr r0,[r5,#8]
    ldr r3,=0x811c9dc5
    ldr r2,=0x01000193
stage_read_hash:
    ldrb r1,[r0]
    eors r3,r1
    muls r3,r2,r3
    adds r0,#1
    subs r6,#1
    bne stage_read_hash
    ldr r0,=STAGE_HASH
    cmp r3,r0
    bne stage_read_fail
    ldr r0,[r5,#8]
    movs r1,#0x80
    lsls r1,r1,#8
    mvns r6,r6                 /* 0xffffffff = empty shelf cache */
    str r6,[r0,r1]
    movs r0,#1
    pop {r3,r4,r5,r6,r7,pc}
stage_read_fail:
    movs r0,#0
    pop {r3,r4,r5,r6,r7,pc}
.else
    /* r0 = packed dx/dy, r1/r2 = integer coordinate indices. */
    cmp r2, #121
    blo coord_done
    ldr r3, =374
    cmp r2, r3
    bhs coord_done
    asrs r3, r0, #16
    beq shift_cans
    adds r2, r2, r3            /* Page change: the shelf drops from above/below. */
    bx lr
shift_cans:
    cmp r2, #164
    blo coord_done
    ldr r3, =302
    cmp r2, r3
    bhs coord_done
    lsls r0, r0, #16
    asrs r0, r0, #16
    adds r0, r1, r0
    ldr r3, =720
    cmp r0, r3
    bhi coord_done
    movs r1, r0
coord_done:
    bx lr
.endif
.ltorg
