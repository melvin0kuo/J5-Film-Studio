.balign 4
.thumb_func
initialize_card_shelf:
    push {r4, r5, r6, r7, lr}
    sub sp, #12
    movs r4, r0
    ldr r6, =0x8092e988
    ldr r6, [r6]
    cmp r6, #0
    beq call_stock_init
    ldr r1, =0x00fe6fe4
    cmp r6, r1
    beq call_stock_init
    movs r1, #0x32
    lsls r1, r1, #8
    adds r7, r6, r1             /* Settings block for initial cursor sync (kept in r7!). */
    ldr r1, =SHELF_TAIL
    adds r6, r6, r1
    movs r0, #0
    strb r0, [r6, #6]           /* Clear panel_active for non-Film Display pages. */
    movs r1, #166
    lsls r1, r1, #1             /* 332: Film Display native node. */
    ldrb r2, [r6, #15]          /* Shortcut open_film_direct flag at tail+15? */
    cmp r2, #0
    beq sl_read_node
    strb r0, [r6, #15]          /* Consume one-shot shortcut flag (r0 is 0). */
    strh r1, [r4, #0x38]        /* Redirect Menu Display straight to FILM_NODE 332! */
    b sl_is_film
sl_read_node:
    ldrh r0, [r4, #0x38]
    /* On Setup Menu (node 3), restore STATE.BIN BEFORE stock 0x39b798 renders Film10 label! */
    cmp r0, #3
    bne check_film_node
    ldrb r0, [r7, #23]
    cmp r0, #0xff
    beq call_stock_init
    movs r0, r7
    ldr r1, =STATE_LOAD
    blx r1
    b call_stock_init
check_film_node:
    cmp r0, r1
    bne call_stock_init
sl_is_film:
    /*
     * Load SHELF.BIN and set SHELF_READY + panel_active = 1 BEFORE calling stock
     * 0x39b798 so the VERY FIRST entry's initial render/slide draws M-Film instead
     * of falling back to the stock menu!
     */
    movs r0, #0
    str r0, [r7, #52]
    str r0, [r7, #56]
    str r0, [r6, #4]
    str r0, [r6, #12]           /* lab_mode = 0, lab_cursor = 0, lab_editing = 0 */
    ldr r1, [r6]
    ldr r2, =SHELF_READY
    cmp r1, r2
    beq stage_loaded            /* Immutable, validated LCD artwork, cached until shutdown. */
    str r0, [sp]
    str r0, [sp, #4]            /* Stock file object's handle starts empty. */
    mov r0, sp
    adr r1, shelf_file
    movs r2, #0                 /* Same read flags as the stock JPEG tables. */
    ldr r3, =0x000827b9         /* File open (0x2808). */
    blx r3
    movs r1, #0xf
    lsls r1, r1, #28            /* 0xf0000000 */
    cmp r0, r1
    bne call_stock_init
    mov r0, sp
    movs r1, r6
    ldr r3, =MOTION_COORDINATES
    blx r3
    cmp r0, #1
    bne call_stock_init
stage_loaded:
    movs r0, r7
    ldr r3, =STATE_LOAD
    blx r3                      /* Restore persisted style, grain, roll, shots, and FILMS.BIN. */
    ldrb r0, [r7]               /* Start focus & page on the active film style (0..11). */
    cmp r0, #11
    bls shelf_init_cursor
    movs r0, #0
shelf_init_cursor:
    str r0, [r7, #60]
    strb r0, [r6, #5]           /* cursor */
    lsrs r1, r0, #2
    strb r1, [r6, #7]           /* page (0, 1, or 2) */
    movs r0, #1
    strb r0, [r6, #6]           /* panel_active = 1 for full-width slide-in */
    ldr r0, =SHELF_READY
    str r0, [r6]
call_stock_init:
    movs r0, r4
    ldr r7, =0x0041b749         /* Stock Display-page initializer (0x39b798). */
    blx r7
    add sp, #12
    pop {r4, r5, r6, r7, pc}
.ltorg
.balign 4
shelf_file:
    .asciz "/sd0/J5FILM/DATA/SHELF.BIN"
.balign 4
