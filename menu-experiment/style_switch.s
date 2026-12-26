.syntax unified
.arch armv5te
.thumb
.text

.macro load_settings dst, tmp
.ifdef PACKAGE_LAYOUT
    ldr \dst, =0x8092e988
    ldr \dst, [\dst]
    cmp \dst, #0
    beq 2f
    ldr \tmp, =0xfe6fe4
    cmp \dst, \tmp
    beq 1f
    ldr \tmp, =0x3200
    adds \dst, \dst, \tmp
    b 2f
1:
    movs \dst, #0
2:
.else
    ldr \dst, =0x400e0000
.endif
.endm

/* The private UTF-16 title starts at +24. Its final digit is at +40. */
.equ capture_title, 24
.equ capture_digit, 40
.macro reset_capture_status settings, property, scratch
.ifdef PACKAGE_LAYOUT
    cmp \property, #0
    bne 3f
    movs \scratch, #'0'
    adds \settings, #capture_digit
    strb \scratch, [\settings]
3:
.endif
.endm

.global get_style
.thumb_func
get_style:
    load_settings r0, r1
    cmp r0, #0
    beq 1f
    ldrb r0, [r0]
1:
    bx lr

.global get_grain
.thumb_func
get_grain:
    load_settings r0, r1
    cmp r0, #0
    beq 1f
    ldrb r0, [r0, #1]
1:
    bx lr

.global set_style
.thumb_func
set_style:
    cmp r0, #3
    bhi invalid_value
    load_settings r1, r2
    cmp r1, #0
    beq invalid_value
    strb r0, [r1]
    movs r0, #1
    bx lr

.global set_grain
.thumb_func
set_grain:
    cmp r0, #1
    bhi invalid_value
    load_settings r1, r2
    cmp r1, #0
    beq invalid_value
    strb r0, [r1, #1]
    movs r0, #1
    bx lr
invalid_value:
    movs r0, #0
    bx lr

/* Candidate menu property handlers. In the model these receive only new keys. */
.global menu_get
.thumb_func
menu_get:
    pop {r3}
    push {r4}
    ldr r4, =0x445
    subs r4, r1, r4
    cmp r4, #2
    bhi old_get
    pop {r4}
    b do_get
old_get:
    ldr r4, =0x0011f941
    mov ip, r4
    pop {r4}
    bx ip
do_get:
    cmp r2, #4
    blo invalid_property
    cmp r3, #0
    beq invalid_property
    ldr r0, =0x445
    subs r1, r1, r0
    cmp r1, #2
    bhi invalid_property
    load_settings r0, r2
    cmp r0, #0
    beq 1f
    ldrb r0, [r0, r1]
1:
    str r0, [r3]
    b valid_property

.global menu_set
.thumb_func
menu_set:
    pop {r3}
    push {r4}
    ldr r4, =0x445
    subs r4, r1, r4
    cmp r4, #2
    bhi old_set
    pop {r4}
    b do_set
old_set:
    ldr r4, =0x0011f79d
    mov ip, r4
    pop {r4}
    bx ip
do_set:
    cmp r2, #0
    beq invalid_property
    ldr r0, =0x445
    subs r1, r1, r0
    cmp r1, #2
    bhi invalid_property
    ldr r0, [r2]
    movs r3, #3
    cmp r1, #0
    beq 1f
    movs r3, #1
1:
    cmp r0, r3
    bhi invalid_property
    load_settings r2, r3
    cmp r2, #0
    beq invalid_property
    strb r0, [r2, r1]
    reset_capture_status r2, r1, r3
valid_property:
    movs r0, #15
    lsls r0, r0, #28
    bx lr
invalid_property:
    movs r0, #15
    lsls r0, r0, #28
    adds r0, #2
    bx lr

/* Capture snapshot: r0 native table, r1 monochrome. */
.global select_table
.thumb_func
select_table:
.Lselect_table:
    cmp r1, #0
    bne stock_table
    ldr r1, =0x015a0df0
    cmp r0, r1
    bne stock_table
    load_settings r2, r1
    cmp r2, #0
    beq stock_table
    ldrb r1, [r2]
    subs r1, #1
    cmp r1, #2
    bhi stock_table
    lsls r1, r1, #2
    adds r2, #8
    ldr r0, [r2, r1]
stock_table:
    bx lr

/* A buffer address and the captured style share one aligned word. */
.macro curve_slot index, buffer, scratch
    lsrs \index, \buffer, #4
    lsrs \scratch, \buffer, #12
    eors \index, \scratch
    movs \scratch, #15
    ands \index, \scratch
    lsls \index, \index, #2
    adds \index, #64
.endm

/* The tone descriptor starts 0x1e6 bytes after this native output pointer. */
.thumb_func
remember_curve:
    push {r4}
    movs r0, r6
    adds r0, #0xff
    adds r0, #0xe7
    curve_slot r3, r0, r4
    orrs r0, r2
    str r0, [r1, r3]
    pop {r4}
    bx lr

/* Apply native Picture Control parameters to the private normalized copy. */
.global apply_film_controls
.thumb_func
apply_film_controls:
    pop {r3}                    /* Register saved by trampoline. */
    push {r1, r3, r4, lr}
    ldr r0, [r7, #44]
    movs r1, #32
    ldrb r1, [r7, r1]
    bl .Lselect_table
    load_settings r1, r3
    cmp r1, #0
    beq replay_controls
    movs r3, r1
    adds r3, #8
    ldr r2, [r3]
    adr r4, .Lpicture_controls
    cmp r0, r2
    beq write_picture_controls
    ldr r2, [r3, #4]
    adds r4, #8
    cmp r0, r2
    beq write_picture_controls
    ldr r2, [r3, #8]
    adds r4, #8
    cmp r0, r2
    beq write_picture_controls
    movs r2, #0
    bl remember_curve
    b replay_controls
write_picture_controls:
    adr r2, .Lpicture_controls
    subs r2, r4, r2
    lsrs r2, r2, #3
    adds r2, #1
    bl remember_curve
.ifdef PACKAGE_LAYOUT
    adds r1, #capture_digit
    ldrb r0, [r1]
    cmp r0, #'5'
    beq retain_curve_status
    movs r0, #'4'
    strb r0, [r1]
retain_curve_status:
.endif
    movs r1, r7
    adds r1, #0x20
    ldr r0, [r4]
    strb r0, [r1, #3]          /* Contrast. */
    lsrs r0, r0, #8
    strb r0, [r1, #4]          /* Brightness. */
    lsrs r0, r0, #8
    strb r0, [r1, #5]          /* Saturation. */
    lsrs r0, r0, #8
    strb r0, [r1, #6]          /* Hue. */
    ldrb r0, [r7, #0x14]
    cmp r0, #6                 /* Keep custom and special WB modes intact. */
    bhi replay_controls
    movs r2, #4                 /* AB delta and FineTuneAB at 0x1c. */
    bl adjust_white_balance
    movs r2, #5                 /* GM delta and FineTuneGM at 0x1d. */
    bl adjust_white_balance
replay_controls:
    pop {r1, r3, r4}
    pop {r0}
    mov lr, r0
    ldr r0, [r5]
    movs r2, r7
    bx lr

.thumb_func
adjust_white_balance:
    ldrsb r0, [r4, r2]
    cmp r0, #0
    beq white_balance_done
    adds r2, #0x18
    ldrsb r1, [r7, r2]
    cmp r1, #6
    bgt white_balance_done
    movs r3, #6
    rsbs r3, r3, #0
    cmp r1, r3
    blt white_balance_done
    adds r1, r1, r0
    cmp r1, #6
    ble clamp_white_balance_low
    movs r1, #6
clamp_white_balance_low:
    cmp r1, r3
    bge store_white_balance
    movs r1, r3
store_white_balance:
    strb r1, [r7, r2]
white_balance_done:
    bx lr

.global invalidate_curves
.thumb_func
invalidate_curves:
    pop {r3}
    push {r2, r3, r6, lr}
    ldr r0, [r1]
    load_settings r3, r6
    cmp r3, #0
    beq replay_curve
    ldr r6, =0x015a0df0
    cmp r0, r6
    bne compare_curve
    ldr r2, [r1, #4]
    curve_slot r6, r2, r0
    ldr r6, [r3, r6]
    lsrs r0, r6, #2
    lsls r0, r0, #2
    cmp r0, r2
    bne restore_stock_curve
    movs r0, #3
    ands r6, r0
    beq restore_stock_curve
    lsls r6, r6, #2
    adds r6, #4
    ldr r0, [r3, r6]
.ifdef PACKAGE_LAYOUT
    adds r3, #capture_digit
    movs r6, #'5'
    strb r6, [r3]
    subs r3, #capture_digit
.endif
    b compare_curve
restore_stock_curve:
    ldr r0, [r1]
compare_curve:
    ldr r6, [r3, #4]
    cmp r0, r6
    beq replay_curve
    str r0, [r3, #4]
    ldr r3, =0x80b0291c
    movs r6, #1
    strb r6, [r3]
replay_curve:
    str r0, [r4, #12]
    pop {r2, r3, r6, pc}

/* r0 first luma byte, r1 pixel count, r2 byte step (1 or 2), r3 seed.
 * The caller must own the span and know its layout. No camera hook yet. */
.ifndef PACKAGE_LAYOUT
.global grain_luma_row
.thumb_func
grain_luma_row:
    push {r4, r5, r6, lr}
    load_settings r4, r5
    cmp r4, #0
    beq grain_done
    ldrb r4, [r4, #1]
    cmp r4, #1
    bne grain_done
    cmp r1, #0
    beq grain_done
    cmp r2, #1
    beq grain_seed
    cmp r2, #2
    bne grain_done
grain_seed:
    cmp r3, #0
    bne grain_pixel
    movs r3, #1
grain_pixel:
    lsls r4, r3, #13
    eors r3, r4
    lsrs r4, r3, #17
    eors r3, r4
    lsls r4, r3, #5
    eors r3, r4
    movs r6, #3
    movs r4, r3
    lsrs r5, r3, #2
    ands r4, r6
    ands r5, r6
    subs r4, r4, r5
    ldrb r5, [r0]
    adds r4, r4, r5
    bpl grain_upper
    movs r4, #0
grain_upper:
    cmp r4, #255
    bls grain_write
    movs r4, #255
grain_write:
    strb r4, [r0]
    adds r0, r0, r2
    subs r1, #1
    bne grain_pixel
grain_done:
    movs r0, r3
    pop {r4, r5, r6, pc}
.endif

.ltorg

.balign 4
/* Four unsigned Picture Control levels followed by signed AB and GM deltas. */
.global picture_controls
.type picture_controls, %object
picture_controls:
.Lpicture_controls:
    .incbin "style-data/film-picture-controls.dat"

.balign 4
.equ page_node, 329*24
.equ relocated_setup, 0x3000
.equ relocated_page, 0x30f0
.equ first_choices, 0x3108
.equ film_node, 332
.equ film_caption, 0x3b6

/* Run after the existing clone is built, before its pointer is published. */
.global extend_menu
.thumb_func
extend_menu:
    pop {r3}
    ldr r1, [sp, #0x38]          /* Original constructor's clone. */
    push {r0, r1, r4, r5, r6, r7, lr}
    movs r4, r1
    ldr r7, =page_node
    adds r7, r4, r7
    ldr r1, [r4, #0x5c]
    ldr r0, =relocated_setup
    adds r0, r0, r4
    str r0, [r4, #0x5c]
    movs r2, #228
    bl copy_bytes
    movs r1, r0
    subs r1, #12
    movs r2, #12
    bl copy_bytes
    subs r0, #12
    ldr r1, =film_caption
    strh r1, [r0]
    movs r1, #0x2e           /* Film uses its own native factory slot. */
    strb r1, [r0, #2]
    ldr r1, =film_node
    strh r1, [r0, #6]
    movs r0, #20
    movs r1, #0x59
    strb r0, [r4, r1]

    /* The native Display class has space for four rows. Keep Custom's
     * original rows and give Film its own instance of that class. */
    movs r0, r7
    adds r0, #72              /* Node 332, three records after 329. */
    movs r1, r7
    movs r2, #24
    bl copy_bytes
    subs r0, #24
    ldr r1, =film_caption
    strh r1, [r0]
    movs r1, #0x2e
    strh r1, [r0, #4]
    ldr r1, =0x447
    str r1, [r0, #8]
    movs r1, #2
    strb r1, [r0, #0x11]
    ldr r5, =relocated_page
    adds r5, r5, r4
    str r5, [r0, #0x14]
    movs r6, #0
menu_row_loop:
    movs r0, #24
    muls r0, r6, r0
    adds r0, #24
    adds r0, r7, r0
    movs r1, r7
    subs r1, #48
    movs r2, #24
    bl copy_bytes
    subs r0, #24
    ldr r1, first_caption
    adds r1, r1, r6
    strh r1, [r0]
    ldr r2, =0x445
    adds r2, r2, r6
    str r2, [r0, #8]
    ldr r1, =film_node
    strh r1, [r0, #6]
    movs r2, #4
    lsrs r2, r6
    strb r2, [r0, #0x11]
    ldr r1, =first_choices
    movs r2, #48
    muls r2, r6, r2
    adds r1, r1, r2
    adds r1, r1, r4
    str r1, [r0, #0x14]
    movs r0, #12
    muls r0, r6, r0
    adds r0, r0, r5
    ldr r1, [r7, #0x14]
    adds r1, #24
    movs r2, #12
    bl copy_bytes
    subs r0, #12
    ldr r1, first_caption
    adds r1, r1, r6
    cmp r6, #0
    bne use_grain_row_caption
    adds r1, #7             /* Dynamic text for the Film page's style row. */
use_grain_row_caption:
    strh r1, [r0]
    strb r6, [r0, #2]
    ldr r1, first_node
    adds r1, r1, r6
    strh r1, [r0, #6]
    adds r6, #1
    cmp r6, #2
    blo menu_row_loop
    movs r0, r7
    subs r0, #48
    ldr r1, [r0, #0x14]
    ldr r0, =first_choices
    adds r0, r0, r4
    adds r0, #48
    movs r2, #24
    bl copy_bytes
    movs r6, #0
menu_choice_loop:
    ldr r0, =first_choices
    adds r0, r0, r4
    movs r2, #12
    muls r2, r6, r2
    adds r0, r0, r2
    movs r1, r7
    subs r1, #48
    ldr r1, [r1, #0x14]
    adds r1, #12
    movs r2, #12
    bl copy_bytes
    subs r0, #12
    ldr r1, first_caption
    adds r1, #2
    adds r1, r1, r6
    strh r1, [r0]
    movs r1, #0
    mvns r1, r1
    strh r1, [r0, #4]       /* This field takes an icon, not a text ID. */
    strb r6, [r0, #2]
    adds r6, #1
    cmp r6, #4
    blo menu_choice_loop
.ifdef PACKAGE_LAYOUT
    ldr r0, =0x3200
    adds r0, r0, r4
    bl initialize_style_tables
.endif
    pop {r0, r1, r4, r5, r6, r7}
    pop {r2}
    str r1, [r0]                /* Publish the extended clone. */
    bx r2

copy_bytes:
    ldrb r3, [r1]
    strb r3, [r0]
    adds r1, #1
    adds r0, #1
    subs r2, #1
    bne copy_bytes
    bx lr
.ltorg

.ifdef PACKAGE_LAYOUT
/* r0 is the private block within the clone. The upstream menu heap is the
 * only allocation. Initialize all state before publishing its pointer. */
initialize_style_tables:
    push {r4, r5, r6, r7, lr}
    sub sp, #4
    movs r4, r0
    movs r5, #0
    str r5, [r4]
    str r5, [r4, #4]
    adds r0, #capture_title
    adr r1, capture_title_text
    movs r2, #20
    bl copy_bytes
    movs r0, r4
    movs r1, r4
    adds r1, #64
    movs r2, #16
clear_curve_snapshots:
    stmia r1!, {r5}
    subs r2, #1
    bne clear_curve_snapshots
    adds r4, #8
    movs r5, r0
    adds r5, #0x80
    adds r5, #0x80
    adr r6, .Ltone_segments
    movs r7, #3
table_copy_loop:
    stmia r4!, {r5}
    movs r0, r5
    ldr r1, =0x015a0df0
    ldr r2, =0x4564
    ldr r3, =0x0029e114
    blx r3
    movs r0, r5
    movs r1, r6
    bl shape_table
    ldr r0, =0x4564
    adds r5, r5, r0
    adds r6, #32
    subs r7, #1
    bne table_copy_loop
    add sp, #4
    pop {r4, r5, r6, r7, pc}

shape_table:
    push {r4, r5, r6, lr}
    ldr r4, =0x336
    adds r4, r4, r0
    movs r5, r1
    movs r6, #4
shape_table_loop:
    movs r0, r4
    movs r1, r5
    bl shape_curve
    movs r0, #1
    lsls r0, r0, #12
    adds r4, r4, r0
    subs r6, #1
    bne shape_table_loop
    pop {r4, r5, r6, pc}

/* Four monotone cubic segments on the native 13-bit curve.
 * Keep eight fractional bits between the multiply/add stages. */
shape_curve:
    push {r4, r5, r6, r7, lr}
    movs r4, r0
    movs r5, r1
    movs r7, #1
    lsls r7, r7, #11
    movs r6, #128
shape_curve_loop:
    ldrh r0, [r4]
    lsrs r1, r0, #11
    lsls r2, r1, #11
    subs r0, r0, r2
    lsls r1, r1, #3
    adds r3, r5, r1
    ldrh r1, [r3]
    lsls r1, r1, #16
    asrs r1, r1, #8
    muls r1, r0, r1
    asrs r1, r1, #11
    ldrh r2, [r3, #2]
    lsls r2, r2, #16
    asrs r2, r2, #8
    adds r1, r1, r2
    muls r1, r0, r1
    asrs r1, r1, #11
    ldrh r2, [r3, #4]
    lsls r2, r2, #8
    adds r1, r1, r2
    muls r1, r0, r1
    asrs r1, r1, #11
    adds r1, r1, r6
    asrs r1, r1, #8
    ldrh r0, [r3, #6]
    adds r0, r0, r1
    strh r0, [r4]
    adds r4, #2
    subs r7, #1
    bne shape_curve_loop
    pop {r4, r5, r6, r7, pc}
.ltorg
.balign 4
.global tone_segments
.type tone_segments, %object
tone_segments:
.Ltone_segments:
    .incbin "style-data/film-tone-segments.dat"
.endif

.global bind_film_display
.thumb_func
bind_film_display:
    pop {r3}
    push {r1, r2}
    ldrh r1, [r0, #0x38]
    ldr r2, =film_node
    cmp r1, r2
    bne resume_display
    ldr r1, =0x8092e988
    ldr r1, [r1]
    ldr r2, =0x229c
    adds r1, r1, r2
    str r1, [r0]
resume_display:
    ldr r1, =0x0008032d   /* Existing XCQi Display initialization wrapper. */
    mov ip, r1
    pop {r1, r2}
    bx ip
.ltorg

.global film_title
.thumb_func
film_title:
    pop {r3}
    push {r2}
    ldr r2, [r4, #0x34]
    cmp r2, #0
    beq legacy_title
    ldrh r2, [r2, #0x38]
    ldr r1, first_node
    subs r2, r2, r1
    cmp r2, #2
    bhi legacy_title
    ldr r1, first_caption
    cmp r2, #2
    blo assign_title
    adds r2, #4
assign_title:
    adds r1, r1, r2
    movs r0, r4
    pop {r2}
    bx lr
legacy_title:
    ldr r2, =0x0011fe5d
    mov ip, r2
    pop {r2}
    bx ip
.ltorg

.global film_ok
.thumb_func
film_ok:
    ldr r3, =0x002f76c9
    b confirm_film_choice
.global film_touch
.thumb_func
film_touch:
    ldr r3, =0x002f78a7
confirm_film_choice:
    push {r4, r5, r6, lr}
    ldrh r4, [r0, #0x38]
    ldr r5, first_node
    subs r5, r4, r5
    cmp r5, #1
    bhi confirm_legacy
    movs r6, r0
    load_settings r0, r1
    cmp r0, #0
    beq confirm_done
    ldr r1, =0x274
    ldrb r1, [r6, r1]
    ldr r2, =0x8092e988
    ldr r2, [r2]
    movs r3, #24
    muls r4, r3, r4
    adds r2, r2, r4
    ldrb r4, [r2, #0x11]
    cmp r1, r4
    bhs confirm_done
    movs r3, #12
    muls r1, r3, r1
    ldr r2, [r2, #0x14]
    adds r2, r2, r1
    ldrb r1, [r2, #2]
    strb r1, [r0, r5]
    reset_capture_status r0, r5, r3
    movs r0, r6
    movs r1, #3
    movs r2, #0
    ldr r3, =0x002f707b    /* 0x2770ca + load delta, Thumb. */
confirm_legacy:
    mov ip, r3
    pop {r4, r5, r6}
    pop {r3}
    mov lr, r3
    bx ip
confirm_done:
    pop {r4, r5, r6, pc}
.ltorg

.global ui_film_read
.thumb_func
ui_film_read:
    pop {r3}
    push {r4}
    ldr r4, =0x445
    subs r4, r1, r4
    cmp r4, #2
    bhi ui_legacy_read
    pop {r4}
    b do_get
ui_legacy_read:
    ldr r4, =0x003c5555   /* Native UI reader 0x3455a4, Thumb. */
    mov ip, r4
    pop {r4}
    bx ip
.ltorg

.global caption_text
.thumb_func
caption_text:
    pop {r3}
    push {r4}
    ldr r4, first_caption
    subs r4, r0, r4
    cmp r4, #7
    beq ribbon_text
.ifdef PACKAGE_LAYOUT
    cmp r4, #6
    beq capture_status_text
.endif
    cmp r4, #6
    bhi fallback_text
    lsls r4, r4, #5
    adr r0, captions
    adds r0, r0, r4
    pop {r4}
    bx lr
.ifdef PACKAGE_LAYOUT
capture_status_text:
    load_settings r0, r4
    cmp r0, #0
    beq capture_status_initial
    adds r0, #capture_title
    pop {r4}
    bx lr
capture_status_initial:
    adr r0, capture_title_text
    pop {r4}
    bx lr
.endif
ribbon_text:
    pop {r4}
    b style_ribbon
fallback_text:
    ldr r4, upstream_caption_text
    mov ip, r4
    pop {r4}
    bx ip

.global caption_meta
.thumb_func
caption_meta:
    pop {r3}
    push {r4}
    ldr r4, first_caption
    subs r4, r0, r4
    cmp r4, #7
    beq ribbon_meta
    cmp r4, #6
    bhi fallback_meta
    adr r0, caption_lengths
    ldrb r0, [r0, r4]
    lsls r0, r0, #10
    pop {r4}
    bx lr
ribbon_meta:
    push {lr}
    bl style_ribbon
    lsls r0, r1, #10
    pop {r1}
    pop {r4}
    bx r1
fallback_meta:
    ldr r4, upstream_caption_meta
    mov ip, r4
    pop {r4}
    bx ip

/* Returns the style's UTF-16 label and its character count. */
style_ribbon:
    load_settings r0, r1
    cmp r0, #0
    beq ribbon_original
    ldrb r0, [r0]
    cmp r0, #3
    bls ribbon_lookup
ribbon_original:
    movs r0, #0
ribbon_lookup:
    adr r1, ribbon_lengths
    ldrb r1, [r1, r0]
    movs r2, #40
    muls r0, r2, r0
    adr r2, style_ribbons
    adds r0, r2, r0
    bx lr
.ltorg

.balign 4
first_node:
    .word 330
first_caption:
    .word 0x3b0
upstream_caption_text:
    .word 0x0011fa7d
upstream_caption_meta:
    .word 0x0011f86d
.balign 4
caption_lengths:
.ifdef PACKAGE_LAYOUT
    .byte 10, 5, 8, 9, 11, 10, 9
.else
    .byte 10, 5, 8, 9, 11, 10, 4
.endif
.balign 4
captions:
    .short 'F','i','l','m',' ','s','t','y','l','e',0
    .zero 10
    .short 'G','r','a','i','n',0
    .zero 20
    .short 'O','r','i','g','i','n','a','l',0
    .zero 14
    .short 'F','u','J','i',' ','S','o','f','t',0
    .zero 12
    .short 'L','e','i','c','a',' ','V','i','v','i','d',0
    .zero 8
    .short 'K','o','d','a','k',' ','W','a','r','m',0
    .zero 10
capture_title_text:
.ifdef PACKAGE_LAYOUT
    .short 'F','i','l','m','1','0',' ','D','0',0
    .zero 12
.else
    .short 'F','i','l','m',0
    .zero 22
.endif
.balign 4
ribbon_lengths:
    .byte 15, 16, 18, 17
style_ribbons:
    .short 'S','t','y','l','e',':',' ','O','r','i','g','i','n','a','l',0
    .zero 8
    .short 'S','t','y','l','e',':',' ','F','u','J','i',' ','S','o','f','t',0
    .zero 6
    .short 'S','t','y','l','e',':',' ','L','e','i','c','a',' ','V','i','v','i','d',0
    .zero 2
    .short 'S','t','y','l','e',':',' ','K','o','d','a','k',' ','W','a','r','m',0
    .zero 4
