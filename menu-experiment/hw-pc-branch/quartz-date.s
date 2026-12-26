.syntax unified
.arch armv5te
.thumb
.text
.balign 4

/*
 * Authentic 35mm Optical Gaussian Halation Quartz Date Back ('YY MM DD).
 * Renders slim 7-segment digits into a 320x64 mask, runs 2-pass 5-tap separable
 * box blur (true smooth Gaussian optical PSF), and exposes warm red-orange halation
 * + glowing amber-gold LED filament core onto Nikon EXPEED YVYU buffers.
 *
 * Args: r0 = yuv_buf, r1 = width, r2 = height, r3 = scratch_buf (40 KB: 0xA000 bytes).
 */
.thumb_func
draw_quartz_date_stamp:
    push {r4, r5, r6, r7, lr}
    sub sp, #40                /* sp+0..7: RTC, sp+8..14: 7 chars, sp+15: scale,
                                * sp+16: buf, sp+20: stride, sp+24: x0, sp+28: y0,
                                * sp+32: bufA, sp+36: bufB */
    str r0, [sp, #16]
    lsls r4, r1, #1
    str r4, [sp, #20]          /* stride = width * 2 */
    str r3, [sp, #32]          /* bufA (16 KB = 0x4000, 256x64) */
    movs r4, #0x40
    lsls r4, r4, #8
    adds r4, r3, r4
    str r4, [sp, #36]          /* bufB = bufA + 0x4000 */
    movs r4, r1                /* width */
    movs r5, r2                /* height */

    /* 1. Read camera RTC: ClockService (0x32d81a) -> vtable[+0x18](svc, sp). */
    movs r0, #0
    str r0, [sp]
    str r0, [sp, #4]
    ldr r3, =0x003ad7cb        /* 0x32d81a + 0x7ffb0 + 1 */
    blx r3
    cmp r0, #0
    bne q_rtc_ok
    b q_done
q_rtc_ok:
    ldr r2, [r0]
    ldr r2, [r2, #0x18]
    mov r1, sp
    blx r2

    /* 2. Build 7-char list at sp+8: ', Y1, Y0, M1, M0, D1, D0 */
    mov r6, sp
    movs r0, #10               /* glyph 10 = compact apostrophe ' */
    strb r0, [r6, #8]
    ldrb r0, [r6, #0]
    bl q_split_digits
    strb r1, [r6, #9]
    strb r0, [r6, #10]
    ldrb r0, [r6, #1]
    bl q_split_digits
    strb r1, [r6, #11]
    strb r0, [r6, #12]
    ldrb r0, [r6, #2]
    bl q_split_digits
    strb r1, [r6, #13]
    strb r0, [r6, #14]

    /* Scale & bottom-right anchor: 2x for full-size (>=2496px), 1x for screennail. */
    movs r0, #0
    movs r1, #156
    lsls r1, r1, #4            /* 2496 */
    cmp r4, r1
    blo q_scale_ok
    movs r0, #1
q_scale_ok:
    strb r0, [r6, #15]         /* scale_shift = 0 or 1 */
    movs r1, #144
    lsls r1, r1, #1            /* 288 */
    lsls r1, r1, r0
    subs r4, r4, r1
    lsrs r4, r4, #1
    lsls r4, r4, #1            /* even x0 */
    str r4, [sp, #24]
    movs r1, #96
    lsls r1, r1, r0
    subs r5, r5, r1
    str r5, [sp, #28]          /* y0 */

    /* 3. Zero 32 KB scratch (bufA + bufB = 0x8000 bytes). */
    ldr r0, [sp, #32]
    movs r1, #0x80
    lsls r1, r1, #8            /* 0x8000 bytes */
    movs r2, #0
q_zero_loop:
    str r2, [r0]
    adds r0, #4
    subs r1, #4
    bne q_zero_loop

    /* 4. Rasterize slim 7-segment glyphs into bufA (256x64). */
    movs r4, #10               /* cx */
    movs r7, #0                /* char index 0..6 */
q_char_loop:
    mov r0, sp
    adds r0, #8
    ldrb r6, [r0, r7]          /* glyph 0..10 */
    push {r6, r7}              /* sp+0=glyph, sp+4=idx; frame now at sp+8 */
    adr r1, q_glyphs
    ldrb r6, [r1, r6]
    movs r7, #0                /* seg 0..7 */
q_seg_loop:
    movs r0, #1
    lsls r0, r0, r7
    tst r6, r0
    beq q_seg_skip
    adr r1, q_rects
    lsls r2, r7, #2
    adds r1, r1, r2            /* [dx, dy, w, h] */
    ldrb r0, [r1, #0]
    adds r0, r0, r4            /* x = cx + dx */
    ldr r2, [sp]               /* glyph */
    cmp r2, #1
    bne q_no_s1
    subs r0, #10               /* tighten '1' */
q_no_s1:
    ldrb r2, [r1, #1]
    adds r2, #10               /* y = 10 + dy */
    ldrb r3, [r1, #2]          /* w */
    ldrb r1, [r1, #3]          /* h */
    /* Fill w x h with 255 in bufA (stride 256). */
    push {r4, r5, r6, r7}      /* +16B -> frame at sp+24 */
    add r7, sp, #24
    ldr r4, [r7, #32]          /* bufA */
    movs r5, #128
    lsls r5, r5, #1            /* 256 */
    lsls r2, r2, #8
    adds r4, r4, r2
    adds r4, r4, r0            /* row ptr */
    movs r6, #255
q_mr:
    movs r0, #0
q_mc:
    strb r6, [r4, r0]
    adds r0, #1
    cmp r0, r3
    blo q_mc
    adds r4, r4, r5
    subs r1, #1
    bne q_mr
    pop {r4, r5, r6, r7}
q_seg_skip:
    adds r7, #1
    cmp r7, #8
    blo q_seg_loop
    pop {r6, r7}
    movs r0, #28
    cmp r6, #10
    bne q_c1
    movs r0, #16
    b q_cadd
q_c1:
    cmp r6, #1
    bne q_cadd
    movs r0, #18
q_cadd:
    adds r4, r4, r0
    cmp r7, #2
    beq q_gap
    cmp r7, #4
    bne q_cnext
q_gap:
    adds r4, #12
q_cnext:
    adds r7, #1
    cmp r7, #7
    blo q_char_loop

    /* 5. Two passes of 5-tap separable box blur -> silky Gaussian optical PSF! */
    ldr r0, [sp, #32]          /* bufA */
    ldr r1, [sp, #36]          /* bufB */
    bl q_blur5_h
    ldr r0, [sp, #36]
    ldr r1, [sp, #32]
    bl q_blur5_v
    ldr r0, [sp, #32]
    ldr r1, [sp, #36]
    bl q_blur5_h
    ldr r0, [sp, #36]
    ldr r1, [sp, #32]
    bl q_blur5_v

    /* 6. Composite bufA (320x64) onto YVYU photo with film-emulsion exposure curve. */
    mov r0, sp
    ldrb r0, [r0, #15]         /* scale_shift (0 or 1) */
    cmp r0, #0
    beq q_comp_1x

    /* --- 2x composite (full-size >=2496px): each mask px -> 2x2 YVYU (2 words) --- */
    ldr r4, [sp, #32]          /* mask ptr */
    ldr r5, [sp, #28]          /* y0 */
    ldr r6, [sp, #20]          /* stride */
    muls r5, r6, r5
    ldr r0, [sp, #16]          /* yuv_buf */
    adds r5, r0, r5
    ldr r0, [sp, #24]          /* x0 */
    lsls r0, r0, #1
    adds r5, r5, r0            /* yuv row start ptr */
    movs r7, #64               /* my count */
q_2x_row:
    movs r6, #0                /* mx = 0..319 */
q_2x_col:
    ldrb r0, [r4, r6]          /* a = 0..255 */
    cmp r0, #0
    beq q_2x_skip
    lsls r1, r6, #2            /* mx * 4 bytes (2 YVYU pixels) */
    adds r1, r5, r1            /* dst row 0 */
    bl q_expose_word
    ldr r2, [sp, #20]          /* stride */
    adds r1, r1, r2            /* dst row 1 */
    ldrb r0, [r4, r6]
    bl q_expose_word
q_2x_skip:
    adds r6, #1
    movs r0, #128
    lsls r0, r0, #1            /* 256 */
    cmp r6, r0
    blo q_2x_col
    adds r4, r4, r0            /* next mask row (+256) */
    ldr r0, [sp, #20]
    lsls r0, r0, #1            /* +2*stride */
    adds r5, r5, r0
    subs r7, #1
    bne q_2x_row
    b q_done

    /* --- 1x composite (screennail <2496px): pair of mask px -> 1 YVYU word --- */
q_comp_1x:
    ldr r4, [sp, #32]
    ldr r5, [sp, #28]
    ldr r6, [sp, #20]
    muls r5, r6, r5
    ldr r0, [sp, #16]
    adds r5, r0, r5
    ldr r0, [sp, #24]
    lsls r0, r0, #1
    adds r5, r5, r0
    movs r7, #64
q_1x_row:
    movs r6, #0
q_1x_col:
    ldrb r0, [r4, r6]
    adds r1, r6, #1
    ldrb r2, [r4, r1]
    adds r0, r0, r2
    lsrs r0, r0, #1            /* avg alpha of 2px pair */
    cmp r0, #0
    beq q_1x_skip
    lsls r1, r6, #1            /* mx * 2 bytes */
    adds r1, r5, r1
    bl q_expose_word
q_1x_skip:
    adds r6, #2
    movs r0, #128
    lsls r0, r0, #1            /* 256 */
    cmp r6, r0
    blo q_1x_col
    adds r4, r4, r0
    ldr r0, [sp, #20]
    adds r5, r5, r0
    subs r7, #1
    bne q_1x_row

q_done:
    add sp, #40
    pop {r4, r5, r6, r7, pc}

/*
 * Expose one 4-byte YVYU macropixel at [r1] with Gaussian alpha r0 (1..255).
 * Non-linear film emulsion curve:
 *   ha = min(255, a << 1)        -> red-orange halation (Y=200, V=244, U=62)
 *   ca = max(0, (a - 96) << 1)   -> hot amber-gold core (Y=242, V=206, U=54)
 * Preserves r1, r4, r5, r6, r7.
 */
.thumb_func
q_expose_word:
    push {r1, r4, r5, r6, r7, lr}
    lsls r4, r0, #1            /* ha */
    cmp r4, #255
    bls q_ha_ok
    movs r4, #255
q_ha_ok:
    movs r5, #0                /* ca */
    cmp r0, #96
    bls q_ca_ok
    movs r5, r0
    subs r5, #96
    lsls r5, r5, #1
    cmp r5, #255
    bls q_ca_ok
    movs r5, #255
q_ca_ok:
    movs r6, r1                /* dst ptr */
    /* Channel 0: Y0 (halo=200, core=242) */
    ldrb r0, [r6, #0]
    movs r2, #200
    movs r3, #242
    bl q_blend_ch
    strb r0, [r6, #0]
    /* Channel 1: V (halo=244, core=206) */
    ldrb r0, [r6, #1]
    movs r2, #244
    movs r3, #206
    bl q_blend_ch
    strb r0, [r6, #1]
    /* Channel 2: Y1 (halo=200, core=242) */
    ldrb r0, [r6, #2]
    movs r2, #200
    movs r3, #242
    bl q_blend_ch
    strb r0, [r6, #2]
    /* Channel 3: U (halo=62, core=54) */
    ldrb r0, [r6, #3]
    movs r2, #62
    movs r3, #54
    bl q_blend_ch
    strb r0, [r6, #3]
    pop {r1, r4, r5, r6, r7, pc}

/* r0=bg, r2=halo_tgt, r3=core_tgt, r4=ha, r5=ca -> r0=exposed byte */
.thumb_func
q_blend_ch:
    subs r2, r2, r0
    muls r2, r4, r2
    asrs r2, r2, #8
    adds r0, r0, r2
    cmp r5, #0
    beq q_bc_ret
    subs r3, r3, r0
    muls r3, r5, r3
    asrs r3, r3, #8
    adds r0, r0, r3
q_bc_ret:
    bx lr

/* 5-tap horizontal box blur (320x64): r0=src, r1=dst */
.thumb_func
q_blur5_h:
    push {r4, r5, r6, r7, lr}
    movs r7, #64               /* rows */
    movs r6, #51               /* 51/256 ~= 1/5 */
q_bh_row:
    movs r2, #2                /* x = 2..317 */
q_bh_col:
    subs r3, r2, #2
    ldrb r4, [r0, r3]
    subs r3, r2, #1
    ldrb r5, [r0, r3]
    adds r4, r4, r5
    ldrb r5, [r0, r2]
    adds r4, r4, r5
    adds r3, r2, #1
    ldrb r5, [r0, r3]
    adds r4, r4, r5
    adds r3, r2, #2
    ldrb r5, [r0, r3]
    adds r4, r4, r5
    muls r4, r6, r4
    lsrs r4, r4, #8
    strb r4, [r1, r2]
    adds r2, #1
    movs r3, #254
    cmp r2, r3
    blo q_bh_col
    movs r3, #128
    lsls r3, r3, #1            /* 256 */
    adds r0, r0, r3
    adds r1, r1, r3
    subs r7, #1
    bne q_bh_row
    pop {r4, r5, r6, r7, pc}

/* 5-tap vertical box blur (256x64): r0=src, r1=dst */
.thumb_func
q_blur5_v:
    push {r4, r5, r6, r7, lr}
    movs r6, #128
    lsls r6, r6, #1            /* stride = 256 */
    adds r1, r1, r6
    adds r1, r1, r6            /* dst starts at row 2 */
    movs r7, #60               /* rows 2..61 */
q_bv_row:
    movs r2, #0
q_bv_col:
    adds r3, r0, r2            /* ptr at (y-2, x) */
    ldrb r4, [r3]
    adds r3, r3, r6
    ldrb r5, [r3]
    adds r4, r4, r5
    adds r3, r3, r6
    ldrb r5, [r3]
    adds r4, r4, r5
    adds r3, r3, r6
    ldrb r5, [r3]
    adds r4, r4, r5
    adds r3, r3, r6
    ldrb r5, [r3]
    adds r4, r4, r5
    movs r5, #51
    muls r4, r5, r4
    lsrs r4, r4, #8
    strb r4, [r1, r2]
    adds r2, #1
    cmp r2, r6
    blo q_bv_col
    adds r0, r0, r6
    adds r1, r1, r6
    subs r7, #1
    bne q_bv_row
    pop {r4, r5, r6, r7, pc}

/* r0 = val (0..99) -> r1 = tens, r0 = ones. */
.thumb_func
q_split_digits:
    cmp r0, #99
    bls q_sp_ok
    movs r0, #99
q_sp_ok:
    movs r1, #0
q_sp_loop:
    cmp r0, #10
    blo q_sp_ret
    subs r0, #10
    adds r1, #1
    b q_sp_loop
q_sp_ret:
    bx lr

.ltorg
.balign 4
q_glyphs:
    /* bit0=a, 1=b, 2=c, 3=d, 4=e, 5=f, 6=g, 7=apostrophe */
    .byte 0x3f, 0x06, 0x5b, 0x4f, 0x66, 0x6d, 0x7d, 0x07, 0x7f, 0x6f, 0x80, 0x00
.balign 4
q_rects:
    /* Slim gapped 7-segment quartz LED geometry (20x40 cell, fits 256x64!) */
    .byte 4,  0,  12, 4        /* a: top */
    .byte 16, 4,  4,  14       /* b: top-right */
    .byte 16, 22, 4,  14       /* c: bot-right */
    .byte 4,  36, 12, 4        /* d: bottom */
    .byte 0,  22, 4,  14       /* e: bot-left */
    .byte 0,  4,  4,  14       /* f: top-left */
    .byte 4,  18, 12, 4        /* g: middle */
    .byte 4,  2,  4,  12       /* 7: compact apostrophe ' */
.balign 4
