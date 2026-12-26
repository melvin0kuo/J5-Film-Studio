.syntax unified
.arch armv5te
.thumb
.text
.balign 4
    b stage_load_shelf
    b toggle_top_setting

/*
 * Load active shelf (r0 = page 0..2, r1 = stage_buf) -> r0 = shelf_base (stage_buf + 0x7008) or 0.
 * Shelf cache lives at stage_buf + 0x7000:
 *   +0: cached_page (0..2, or 0xffffffff when empty)
 *   +4: cached_len
 *   +8..: 4 full 1x1 canisters + 4 crisp 2bpp text blocks (<= 0x1def0 B)
 * Zero SD reads during any horizontal swipe, drag, tap, or dial turn!
 */
.thumb_func
stage_load_shelf:
    push {r4, r5, r6, r7, lr}
    sub sp, #36                /* sp+0..7: handle, sp+8..31: path "/sd0/J5FILM/S/0.BIN" */
    movs r4, r1                /* stage_buf */
    movs r5, r0                /* page 0..2 */
    cmp r5, #2
    bhi shelf_fail
    movs r6, #0x80
    lsls r6, r6, #8            /* 0x8000 */
    adds r6, r4, r6            /* r6 = stage_buf + 0x8000 */
    ldr r0, [r6]               /* cached_page */
    cmp r0, r5
    beq shelf_ret_cached

    lsls r2, r5, #2
    adds r2, #4
    ldr r7, [r4, r2]           /* expected exact byte length of S/X.BIN */
    ldr r3, =0x1d3f0
    cmp r7, r3
    bhi shelf_fail

    /* Copy 20-byte template "/sd0/J5FILM/S/0.BIN\0" to sp+8 and patch digit at +14. */
    adr r0, shelf_path_tpl
    add r1, sp, #8
    movs r2, #5
shelf_copy_path:
    ldmia r0!, {r3}
    stmia r1!, {r3}
    subs r2, #1
    bne shelf_copy_path
    movs r0, r5
    adds r0, #'0'
    add r2, sp, #8
    strb r0, [r2, #14]

    movs r0, #0
    str r0, [sp]
    str r0, [sp, #4]
    mov r0, sp
    add r1, sp, #8
    movs r2, #0
    ldr r3, =0x000827b9        /* File open (0x2808) */
    blx r3
    movs r1, #0xf
    lsls r1, r1, #28           /* 0xf0000000 */
    cmp r0, r1
    bne shelf_fail

    mov r0, sp
    movs r1, r6
    adds r1, #8
    adds r2, r7, #1            /* read expected+1 to reject oversized files */
    ldr r3, =0x0008284f        /* File read (0x289e) */
    blx r3
    movs r4, r0
    mov r0, sp
    ldr r3, =0x000827fd        /* File close (0x284c) */
    blx r3
    cmp r4, r7
    bne shelf_fail
    str r5, [r6]               /* cached_page = page */
    str r7, [r6, #4]
shelf_ret_cached:
    movs r0, r6
    adds r0, #8
    b shelf_done
shelf_fail:
    movs r0, #0
shelf_done:
    add sp, #36
    pop {r4, r5, r6, r7, pc}

.ltorg
.balign 4
shelf_path_tpl:
    .asciz "/sd0/J5FILM/S/0.BIN"
.balign 4

/* Toggle FILM ON/OFF (r1=0) or cycle LUT strength 0..3 (r1=1) and save STATE.BIN. */
.thumb_func
toggle_top_setting:
    ldrb r2, [r0, #2]
    movs r3, #0x80
    cmp r1, #0
    bne tts_lut
    eors r2, r3
    b tts_st
tts_lut:
    movs r1, r2
    ands r2, r3
    adds r1, #1
    lsls r1, r1, #30
    lsrs r1, r1, #30
    orrs r2, r1
tts_st:
    strb r2, [r0, #2]
    ldr r3, =LAB_STATE_SAVE
    bx r3
.ltorg
