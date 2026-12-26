.balign 4
.thumb_func
initialize_card_shelf:
    push {r4, r5, r6, r7, lr}
    sub sp, #12
    movs r4, r0
    /* On Setup Menu (node 3), restore STATE.BIN BEFORE stock 0x39b798 renders Film10 label! */
    ldrh r0, [r4, #0x38]
    cmp r0, #3
    bne skip_pre_load
    ldr r6, =0x8092e988
    ldr r6, [r6]
    cmp r6, #0
    beq skip_pre_load
    ldr r1, =0x00fe6fe4
    cmp r6, r1
    beq skip_pre_load
    movs r1, #0x32
    lsls r1, r1, #8
    adds r7, r6, r1
    ldrb r0, [r7, #23]
    cmp r0, #0xff
    beq skip_pre_load
    movs r0, r7
    ldr r1, =STATE_LOAD
    blx r1
skip_pre_load:
    movs r0, r4
    ldr r7, =0x0041b749         /* Stock Display-page initializer (0x39b798). */
    blx r7
    movs r5, r0
    ldr r6, =0x8092e988
    ldr r6, [r6]
    cmp r6, #0
    beq card_shelf_bail
    ldr r1, =0x00fe6fe4
    cmp r6, r1
    beq card_shelf_bail
    movs r1, #0x32
    lsls r1, r1, #8
    adds r7, r6, r1             /* Settings block for initial cursor sync. */
    str r7, [sp, #8]
    ldr r1, =SHELF_TAIL
    adds r6, r6, r1
    movs r0, #0
    strb r0, [r6, #6]           /* Clear panel_active for non-Film Display pages. */
    ldrh r0, [r4, #0x38]
    movs r1, #166
    lsls r1, r1, #1             /* 332: Film Display native node. */
    cmp r0, r1
    beq shelf_is_film_node
card_shelf_bail:
    b card_shelf_return
shelf_is_film_node:
    movs r0, #0
    str r0, [r7, #52]
    str r0, [r7, #56]
    str r0, [r6]               /* Invalidate any earlier file before a retry. */
    str r0, [r6, #4]           /* Clear pending tap, cursor, panel_active, page. */
    str r0, [sp]
    str r0, [sp, #4]           /* Stock file object's handle starts empty. */
    mov r0, sp
    adr r1, shelf_file
    movs r2, #0                /* Same read flags as the stock JPEG tables. */
    ldr r7, =0x000827b9        /* File open (0x2808). */
    blx r7
    ldr r1, =0xf0000000
    cmp r0, r1
    bne card_shelf_return
    mov r0, sp
    movs r1, r6
    adds r1, #8
    ldr r2, =SHELF_BYTES+1
    ldr r7, =0x0008284f        /* Read into bounded clone buffer (0x289e). */
    blx r7
    movs r4, r0
    mov r0, sp
    ldr r7, =0x000827fd        /* Close (0x284c). */
    blx r7
    ldr r3, =SHELF_BYTES
    cmp r4, r3
    bne card_shelf_return
    movs r0, r6
    adds r0, #8
    ldr r1, =0x3853354a         /* J5S8: tabbed 3-Page 12-Film + 4-level Grain + Date Stamp + Roll. */
    ldr r2, [r0]
    cmp r2, r1
    bne card_shelf_return
    ldr r1, =SHELF_RECT_COUNT
    ldr r2, [r0, #4]
    cmp r2, r1
    bne card_shelf_return
    ldr r2, [r0, #8]
    cmp r2, #16
    bne card_shelf_return
    ldr r1, =SHELF_PALETTE_OFFSET
    ldr r2, [r0, #12]
    cmp r2, r1
    bne card_shelf_return
    ldr r1, =SHELF_RECORD_OFFSET
    ldr r2, [r0, #16]
    cmp r2, r1
    bne card_shelf_return
    subs r3, #4               /* The final word is the file's checksum. */
    ldr r1, =0x01000193
    ldr r2, =0x811c9dc5
shelf_hash_loop:
    ldrb r4, [r0]
    eors r2, r4
    muls r2, r1, r2
    adds r0, #1
    subs r3, #1
    bne shelf_hash_loop
    ldr r0, [r0]
    cmp r2, r0
    bne card_shelf_return

    /* Bounds are compiled into the reader. The SD file supplies only data. */
    movs r0, r6
    adds r0, #28
    ldr r1, =SHELF_COORD_COUNT
    ldr r2, =0x44340000         /* 720.0, unsigned comparison rejects NaN and negatives. */
shelf_coordinate_loop:
    ldmia r0!, {r3}
    cmp r3, r2
    bhi card_shelf_return
    subs r1, #1
    bne shelf_coordinate_loop

    ldr r0, =SHELF_RECORD_OFFSET+12
    adds r0, r6, r0
    ldr r1, =SHELF_RECT_COUNT
    ldr r2, =SHELF_COORD_COUNT
shelf_record_loop:
    ldrb r3, [r0]
    cmp r3, #(mask_count-1)
    bls shelf_record_palette
    cmp r3, #255
    bne card_shelf_return
shelf_record_palette:
    ldrb r3, [r0, #1]
    cmp r3, #SHELF_PALETTE_COUNT
    bhs card_shelf_return
    ldrh r3, [r0, #2]
    cmp r3, r2
    bhs card_shelf_return
    ldrh r3, [r0, #4]
    cmp r3, r2
    bhs card_shelf_return
    ldrh r3, [r0, #6]
    cmp r3, r2
    bhs card_shelf_return
    ldrh r3, [r0, #8]
    cmp r3, r2
    bhs card_shelf_return
    adds r0, #10
    subs r1, #1
    bne shelf_record_loop
    ldr r0, [sp, #8]
    ldr r7, =STATE_LOAD
    blx r7                     /* Restore persisted style, grain, roll, shots, and FILMS.BIN. */
    ldr r7, [sp, #8]
    ldrb r0, [r7]              /* Start focus & page on the active film style (0..11). */
    cmp r0, #11
    bls shelf_init_cursor
    movs r0, #0
shelf_init_cursor:
    strb r0, [r6, #5]          /* cursor */
    lsrs r1, r0, #2
    strb r1, [r6, #7]          /* page (0, 1, or 2) */
    movs r0, #1
    strb r0, [r6, #6]          /* panel_active = 1 for full-width slide-in */
    ldr r0, =SHELF_READY
    str r0, [r6]
card_shelf_return:
    movs r0, r5
    add sp, #12
    pop {r4, r5, r6, r7, pc}
.ltorg
.balign 4
shelf_file:
    .asciz "/sd0/J5FILM/DATA/SHELF.BIN"
.balign 4
