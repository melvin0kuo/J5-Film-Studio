.syntax unified
.arch armv5te
.thumb
.text
.balign 4
    b load_film_state
    b save_film_state
    b jpeg_grain_and_counter_hook
    b extended_film_controls_hook
    b liveview_boot_restore_hook
    b initialize_resource_root
    b clear_private_state

/*
 * 12-byte /sd0/J5FILM/STATE.BIN ("J5R2"):
 *   +0..3: "J5R2" (0x3252354a)
 *   +4: style (0..11)
 *   +5: grain (0..3: 0=OFF, 1=FINE, 2=MED, 3=HIGH)
 *   +6: roll  (0..3: 0=INF, 1=12, 2=24, 3=36)
 *   +7: shots (0..99)
 *   +8: date_stamp (0..1)
 *   +9: checksum = style ^ grain ^ roll ^ shots ^ date_stamp ^ 0x5a
 *   +10..11: 0
 * Also reads legacy "J5R1" (12B).
 * Settings layout at HEAP + 0x3200:
 *   +0: style (0..11)
 *   +1: grain (0..3)
 *   +3: roll  (0..3)
 *   +20: shots (0..99)
 *   +21: page2_loaded flag
 *   +22: date_stamp (0..1)
 */
.thumb_func
load_film_state:
    push {r4, r5, r6, r7, lr}
    sub sp, #24
    movs r4, r0
    bl take_state_io
    cmp r1, #0
    beq load_acquired
    b state_busy
load_acquired:
    ldrb r2, [r4, #23]
    str r2, [sp, #20]
    movs r2, #0
    add r3, sp, #8
    movs r7, #12
    adr r1, state_file
    ldr r6, =0x0008284f        /* File read (0x289e). */
    bl io_open_xfer_close
    cmp r5, #12
    bne load_recipes
    movs r3, r4
    adds r3, #44
    ldrb r0, [r3, #1]
    cmp r0, #0
    bne state_done             /* An explicit edit arrived during the read. */
    ldr r0, [sp, #8]
    ldr r1, =0x3252354a
    movs r7, #1
    movs r2, #11
    cmp r0, r1
    beq parse_fields
    ldr r1, =0x3152354a
    cmp r0, r1
    bne load_recipes
    movs r7, #0
    movs r2, #7
parse_fields:
    add r3, sp, #12
    ldrb r0, [r3]
    cmp r0, r2
    bhi load_recipes
    ldrb r1, [r3, #1]          /* grain (0..3) */
    cmp r1, #3
    bhi load_recipes
    ldrb r2, [r3, #2]          /* roll (0..3) */
    cmp r2, #3
    bhi load_recipes
    ldrb r5, [r3, #3]          /* shots (0..99) */
    cmp r5, #99
    bhi load_recipes
    movs r6, #0
    cmp r7, #0
    bne parse_date
    ldrb r7, [r3, #4]          /* J5R1 checksum, no date field. */
    b check_state_sum
parse_date:
    ldrb r6, [r3, #4]          /* date_stamp (0..1) */
    cmp r6, #1
    bhi load_recipes
    ldrb r7, [r3, #5]          /* checksum */
    ldrb r3, [r3, #6]          /* byte +10: (film_off << 7) | (lut_level & 3) */
    lsls r3, r3, #25
    lsrs r3, r3, #27           /* bits [6:2] must be 0 */
    bne load_recipes
    add r3, sp, #12
    ldrb r3, [r3, #6]
    eors r7, r3
    strb r3, [r4, #2]
check_state_sum:
    eors r7, r0
    eors r7, r1
    eors r7, r2
    eors r7, r5
    eors r7, r6
    cmp r7, #0x5a
    bne load_recipes
    strb r0, [r4]
    strb r1, [r4, #1]
    strb r2, [r4, #3]
    strb r5, [r4, #20]
    strb r6, [r4, #22]
    movs r0, #0xff
    str r0, [sp, #20]
.ifdef STAGE_UI
    movs r0, r4
    ldr r3, =REW_LOAD_ROLLS
    blx r3
.endif

load_recipes:
    movs r0, #0
    strb r0, [r4, #21]
    ldr r1, =SHELF_RECIPES-0x3200
    adds r3, r4, r1
    movs r2, #0
    movs r7, #64
    adr r1, films_file
    ldr r6, =0x0008284f
    bl io_open_xfer_close
    movs r6, r3
    cmp r5, #64
    bne state_done
    ldr r0, [r6]
    ldr r1, =0x3246354a        /* "J5F2": 8 extended film recipes (styles 4..11) */
    cmp r0, r1
    bne state_done
    movs r0, r6
    movs r1, #60
    ldr r2, =0x811c9dc5
    ldr r3, =0x01000193
films_hash:
    ldrb r5, [r0]
    eors r2, r5
    muls r2, r3, r2
    adds r0, #1
    subs r1, #1
    bne films_hash
    ldr r0, [r6, #60]
    cmp r2, r0
    bne state_done
    movs r0, #1
    strb r0, [r4, #21]
state_done:
    ldr r0, [sp, #20]
    strb r0, [r4, #23]
    cmp r0, #0xff
    bne release_io_gate
state_unlock:
    movs r0, r4
    bl sync_menu_label
release_io_gate:
    movs r3, r4
    adds r3, #44
    movs r0, #0
    strb r0, [r3]
    ldrb r0, [r3, #1]
    cmp r0, #0
    beq state_busy
    movs r0, r4
    bl take_state_io
    cmp r1, #0
    bne state_busy
    b save_acquired            /* Flush the newest edit after an overlapping operation. */
state_busy:
    add sp, #24
    pop {r4, r5, r6, r7, pc}

/* Updates UTF-16LE "Film10 D0" at settings+24..41 -> "Film10 01".."Film10 12". */
.thumb_func
sync_menu_label:
    ldrb r1, [r0]
    cmp r1, #11
    bls sml_ok
    movs r1, #0
sml_ok:
    adds r1, #1                /* 1..12 */
    movs r2, #'0'
    cmp r1, #10
    blo sml_ones
    subs r1, #10
    movs r2, #'1'
sml_ones:
    adds r1, #'0'
    movs r3, r0
    adds r3, #38
    strb r2, [r3]              /* settings+38 = tens ('0' or '1') */
    strb r1, [r3, #2]          /* settings+40 = ones ('0'..'9') */
    bx lr

/* Called by the stock resource initializer, before shooting needs a style.
 * No file service is touched here. Re-entry must preserve a published clone. */
.thumb_func
initialize_resource_root:
    push {r4, lr}
    ldr r4, =0x8092e988
    ldr r0, [r4]
    cmp r0, #0
    bne root_bound
    ldr r0, =0x00fe6fe4         /* Original resource initializer's binding. */
    str r0, [r4]
root_bound:
    ldr r1, =0x00fe6fe4
    cmp r0, r1
    bne root_done
    ldr r3, =0x0011f4e5
    blx r3
.ifdef STAGE_UI
    ldr r0, [r4]
    ldr r3, =REW_LOAD_ROLLS
    adds r3, #12               /* rew_patch_shortcut_menu in REW_ARENA */
    blx r3
.endif
root_done:
    pop {r4, pc}

/* Film10 calls here while its clone is still private; r4=settings, r5=0. */
.thumb_func
clear_private_state:
    str r5, [r4]
    str r5, [r4, #4]
    str r5, [r4, #20]           /* Shots, recipes-valid, date, boot-ready. */
    str r5, [r4, #52]           /* Motion offsets are transient, never part of STATE.BIN. */
    str r5, [r4, #56]
    str r5, [r4, #60]           /* Clear lut_progress + lv_active. */
    str r5, [r4, #44]           /* State file I/O gate + pending. */
    movs r1, #1
    str r1, [r4, #48]           /* capture_armed = 1 (ready for first full-size JPEG). */
    ldr r1, =PANEL_TAIL_FROM_SETTINGS
    adds r1, r4, r1
    str r5, [r1]
    str r5, [r1, #4]
.ifdef STAGE_UI
    str r5, [r1, #8]           /* Lazy atlas allocation. */
.endif
    bx lr

/* Single ARM926 core. SWPB acquires the private byte without waiting or
 * holding a scheduler lock during file I/O. r0=settings, r1=old gate. */
.thumb_func
take_state_io:
    movs r3, r0
    adds r3, #44
    movs r1, #1
    .balign 4
    bx pc
    nop
.arm
    swpb r2, r1, [r3]
    mov r1, r2
    bx lr
.thumb

/* Return a pointer only when a complete state is available. A failed read
 * remains retryable on the next shooting event, including the first JPEG. */
.thumb_func
shooting_settings:
    push {r4, lr}
    ldr r0, =0x8092e988
    ldr r0, [r0]
    cmp r0, #0
    beq shooting_done
    ldr r1, =0x00fe6fe4
    cmp r0, r1
    beq shooting_unready
    movs r1, #0x32
    lsls r1, r1, #8
    adds r4, r0, r1
    ldrb r1, [r4, #23]
    cmp r1, #0xff
    beq shooting_ready
    movs r0, r4
    bl load_film_state
    ldrb r1, [r4, #23]
    cmp r1, #0xff
    bne shooting_unready
shooting_ready:
    movs r0, r4
    pop {r4, pc}
shooting_unready:
    movs r0, #0
shooting_done:
    pop {r4, pc}

.thumb_func
liveview_boot_restore_hook:
    push {r0, r1, r2, lr}
    ldr r0, =0x8092e988
    ldr r0, [r0]
    ldr r1, =0x00fe6fe4
    cmp r0, r1
    bne lv_read
    bl initialize_resource_root /* Retry an early allocator failure on the GUI thread. */
lv_read:
    bl shooting_settings
    cmp r0, #0
    beq lv_done
    movs r1, #1
    str r1, [r0, #48]           /* Re-arm capture_armed when returning to LiveView! */
    ldr r2, =PANEL_TAIL_FROM_SETTINGS
    adds r2, r0, r2
    movs r3, #0
    strb r3, [r2, #6]           /* Always clear panel_active = 0 outside Film Shelf! */
    movs r3, r0
    adds r3, #44
    strb r1, [r3, #17]          /* [settings + 61] = lv_active = 1 (LiveView Corner HUD). */
    ldrb r1, [r3, #1]
    cmp r1, #0
    beq lv_done
    bl save_film_state          /* Flush deferred STATE.BIN write on GUI thread. */
lv_done:
    pop {r0, r1, r2, r3}
    mov lr, r3
    ldr r3, =0x00392c1f
    bx r3

.thumb_func
save_film_state:
    push {r4, r5, r6, r7, lr}
    sub sp, #24
    movs r4, r0
    movs r3, r0
    adds r3, #44
    movs r1, #1
    strb r1, [r3, #1]
    bl take_state_io
    cmp r1, #0
    bne state_busy
save_acquired:
    movs r1, #0
    strb r1, [r3, #1]
    ldr r0, =0x3252354a        /* "J5R2" */
    str r0, [sp, #8]
    ldrb r0, [r4]              /* style */
    ldrb r1, [r4, #1]          /* grain */
    ldrb r2, [r4, #3]          /* roll */
    ldrb r5, [r4, #20]         /* shots */
    ldrb r6, [r4, #22]         /* date_stamp */
    add r3, sp, #12
    strb r0, [r3]
    strb r1, [r3, #1]
    strb r2, [r3, #2]
    strb r5, [r3, #3]
    strb r6, [r3, #4]
    eors r0, r1
    eors r0, r2
    eors r0, r5
    eors r0, r6
    ldrb r1, [r4, #2]          /* (film_off << 7) | (lut_level & 3) */
    movs r2, #0x83
    ands r1, r2
    eors r0, r1
    movs r2, #0x5a
    eors r0, r2
    strb r0, [r3, #5]
    strh r1, [r3, #6]          /* +10: (film_off<<7)|lut_level, +11: 0 */
    ldr r2, =0x301
    add r3, sp, #8
    movs r7, #12
    adr r1, state_file
    ldr r6, =0x00082821
    bl io_open_xfer_close
    cmp r5, #12
    beq save_ok
    movs r3, r4
    adds r3, #44
    movs r0, #1
    strb r0, [r3, #1]           /* Retry on GUI thread if FAT was busy during capture. */
    movs r0, #0
    strb r0, [r3]
    b state_busy
save_ok:
.ifdef STAGE_UI
    movs r0, r4
    ldr r3, =REW_SAVE_ROLLS
    blx r3
.endif
    movs r0, #0xff
    strb r0, [r4, #23]
save_return:
    b state_unlock

.thumb_func
io_open_xfer_close:
    push {r3, lr}
    movs r5, #0
    str r5, [sp, #8]
    str r5, [sp, #12]
    add r0, sp, #8
    ldr r3, =0x000827b9
    blx r3
    ldr r1, =0xf0000000
    cmp r0, r1
    bne io_ret
    add r0, sp, #8
    ldr r1, [sp]
    movs r2, r7
    blx r6
    movs r5, r0
    add r0, sp, #8
    ldr r3, =0x000827fd
    blx r3
io_ret:
    pop {r3, pc}
.ltorg
.balign 4
state_file:
    .asciz "/sd0/J5FILM/STATE.BIN"
.balign 4
films_file:
    .asciz "/sd0/J5FILM/DATA/FILMS.BIN"
.balign 4

/*
 * Hook for IENUJPEG::vtable[0] (file 0x15cf584, stock 0x00080d59):
 * Intercepts ALL full-size JPEG encodes (>=2000x1200) across live capture, RAW+JPEG,
 * and retouch: increments shot counter, applies 4-level YUV422 grain, draws
 * quartz-orange 7-segment Date Stamp ('YY MM DD), and cleans ARM926EJ-S D-cache.
 * Args: r0 = IENUJPEG* svc, r1 = id, r2 = JpegJob* (where [r2+0x0c] = desc).
 */
.thumb_func
jpeg_grain_and_counter_hook:
    push {r0, r1, r2, r3, r4, r5, r6, r7, lr}
    sub sp, #16                /* sp+0: yuv_buf, sp+4: width, sp+8: height, sp+12: dirty */
    cmp r2, #0
    beq jpeg_bail
    ldr r1, [r2, #0x0c]        /* r1 = 0x44-byte IENUJPEG descriptor */
    cmp r1, #0
    beq jpeg_bail
    ldr r4, [r1]               /* YUV422 source pointer */
    cmp r4, #0
    beq jpeg_bail
    ldr r5, [r1, #0x0c]        /* width */
    ldr r6, [r1, #0x10]        /* height */
    movs r2, #125
    lsls r2, r2, #4            /* 2000: full-size only (skip 1616x1080 MPO -> fixes high-ISO slicing & double date!) */
    cmp r5, r2
    blo jpeg_bail
    lsls r2, r2, #1            /* 4000 */
    cmp r6, r2
    bhi jpeg_bail
    movs r2, #150
    lsls r2, r2, #3            /* 1200 */
    cmp r6, r2
    blo jpeg_bail
    movs r2, #188
    lsls r2, r2, #5            /* 6016 */
    cmp r5, r2
    bhi jpeg_bail
    str r4, [sp]
    str r5, [sp, #4]
    str r6, [sp, #8]
    movs r0, #0
    str r0, [sp, #12]          /* dirty = 0 */

    bl shooting_settings
    movs r7, r0
    bne jpeg_boot_ready
jpeg_bail:
    b jpeg_exit_early
jpeg_boot_ready:
    /* 0. Master FILM OFF bypass (bit 7 of settings[2]): 0ms instant stock Nikon JPEG! */
    ldrb r0, [r7, #2]
    lsls r0, r0, #24
    bmi jpeg_bail

    /* 1. Full-size JPEG (>=2000x1200): gate shot counter on capture_armed so RAW+JPG counts +1. */
    ldr r0, [r7, #48]
    cmp r0, #0
    beq skip_shot_inc          /* Already counted shot on Call #1; still apply LUT+Grain to standalone .JPG! */
    movs r0, #0
    str r0, [r7, #48]          /* Disarm shot counter until next LiveView or Picture Control frame. */
    ldrb r2, [r7, #3]
    movs r3, #3
    ands r2, r3
    adr r3, roll_limits
    ldrb r2, [r3, r2]
    ldrb r3, [r7, #20]
    cmp r3, r2
    bhs skip_shot_inc
    adds r3, #1
    strb r3, [r7, #20]
    movs r0, r7
    bl save_film_state
skip_shot_inc:
.ifdef STAGE_UI
    /* 1b. Fused 1.5 KB L1-locked M-Film LUT + 100% 2x1 clumped film grain!
     * Args: r0 = yuv_buf, r1 = byte_len (aligned), r2 = scratch_buf, r3 = (grain_mask << 8) | style */
    ldr r1, [sp, #4]
    ldr r2, [sp, #8]
    muls r1, r2, r1
    lsls r1, r1, #1            /* r1 = byte_len (width*height*2, 4B aligned for even dims) */
    ldr r0, =QUARTZ_SCRATCH_OFFSET-0x3200
    adds r2, r7, r0            /* r2 = scratch_buf */
    movs r6, r2                /* Keep scratch_buf in r6 for Date Stamp! */
    movs r3, #0
    ldrb r0, [r7, #1]          /* grain (0..3) */
    subs r0, #1
    cmp r0, #2
    bhi mf_gm_ok
    movs r3, #8
    lsls r3, r3, r0
    subs r3, #1                /* 7, 15, 31 */
mf_gm_ok:
    lsls r3, r3, #8
    ldrb r0, [r7]              /* style (0..11) */
    orrs r3, r0
    ldrb r0, [r7, #2]          /* lut_level (0..3) */
    lsls r0, r0, #30
    lsrs r0, r0, #30
    lsls r2, r0, #1
    adds r0, r0, r2            /* 3 * lut_level */
    lsls r0, r0, #17           /* (6 * lut_level) << 16  (>>16 <<8 = lut_level * 0x600!) */
    orrs r3, r0
    movs r2, r6                /* r2 = scratch_buf */
    movs r0, r4                /* yuv_buf */
    ldr r5, =LUT_APPLY_ADDR
    blx r5
    str r0, [sp, #12]          /* dirty = 0 or 1 */
.else
    /* 2. Legacy sparse grain (non-STAGE_UI builds only). */
    ldrb r2, [r7, #1]
    cmp r2, #0
    beq check_date_stamp
    cmp r2, #3
    bhi check_date_stamp
    movs r0, #1
    str r0, [sp, #12]          /* dirty = 1 */
    subs r6, r2, #1            /* shift: 0=FINE (+-7), 1=MED (+-14), 2=HIGH (+-28) */
    ldr r5, [sp, #4]
    ldr r0, [sp, #8]
    muls r5, r0, r5
    lsls r5, r5, #1            /* total bytes = width * height * 2 */
    subs r5, #16
    adds r5, r4, r5            /* end pointer */
    ldrb r3, [r7, #20]
    ldr r2, =0x9e3779b9
    muls r3, r2, r3
    eors r3, r4
    eors r3, r2
    cmp r3, #0
    bne grain_init_mask
    movs r3, #1
grain_init_mask:
    movs r2, #7
grain_loop:
    lsls r0, r3, #13
    eors r3, r0
    lsrs r0, r3, #17
    eors r3, r0
    lsls r0, r3, #5
    eors r3, r0
    /* Pixel A at [r4] */
    movs r0, r3
    lsrs r1, r3, #3
    ands r0, r2
    ands r1, r2
    subs r0, r0, r1            /* -7..+7 */
    lsls r0, r0, r6            /* << shift */
    ldrb r1, [r4]
    adds r0, r0, r1
    bpl gp0_hi
    movs r0, #0
gp0_hi:
    cmp r0, #255
    bls gp0_st
    movs r0, #255
gp0_st:
    strb r0, [r4]
    /* Pixel B at [r4 + 4] (same 32B L1 cache line -> 0 extra DRAM cost!) */
    lsrs r0, r3, #6
    lsrs r1, r3, #9
    ands r0, r2
    ands r1, r2
    subs r0, r0, r1
    lsls r0, r0, r6
    ldrb r1, [r4, #4]
    adds r0, r0, r1
    bpl gp1_hi
    movs r0, #0
gp1_hi:
    cmp r0, #255
    bls gp1_st
    movs r0, #255
gp1_st:
    strb r0, [r4, #4]
    /* Cache-line-skipping random even stride: 64 + (r3 & 0x7e) = 64..190B (avg 128B -> 1/4 DRAM lines!) */
    movs r0, #0x7e
    lsrs r1, r3, #12
    ands r1, r0
    adds r1, #64
    adds r4, r4, r1
    cmp r4, r5
    blo grain_loop
.endif

check_date_stamp:
    ldrb r0, [r7, #22]
    cmp r0, #1
    bne check_cache_clean
    str r0, [sp, #12]          /* dirty = 1 */
    movs r3, r6                /* r3 = scratch_buf */
    ldr r0, [sp]               /* yuv_buf */
    ldr r1, [sp, #4]           /* width */
    ldr r2, [sp, #8]           /* height */
    ldr r4, =QUARTZ_STAMP_ADDR
    blx r4

check_cache_clean:
    ldr r0, [sp, #12]
    cmp r0, #0
    beq jpeg_exit_early
    ldr r7, =0x000800e8        /* ARM-mode clean_dcache (file 0x138). */
    blx r7

jpeg_exit_early:
    add sp, #16
    pop {r0, r1, r2, r3, r4, r5, r6, r7}
    pop {r3}
    mov lr, r3
    ldr r3, =0x00080d59        /* Stock IENUJPEG::vtable[0] (file 0x000da8). */
    bx r3

/*
 * Hook for 0x51cfc (replacing bl #0x367558): Page-2 color/B&W recipes.
 */
.thumb_func
extended_film_controls_hook:
    push {r0, r1, r2, r3, r4, lr}
    bl shooting_settings
    movs r1, r0
    beq ext_stock
    movs r0, #1
    str r0, [r1, #48]          /* Re-arm capture_armed for ALL 12 styles on every new frame! */
    /* Master FILM OFF bypass (bit 7 of settings[2]): return pure stock Nikon Picture Control! */
    ldrb r0, [r1, #2]
    lsls r0, r0, #24
    bmi page2_replay
    ldrb r2, [r1]
    cmp r2, #4
    blo ext_stock
    cmp r2, #11
    bhi ext_stock
    ldr r3, [r7, #44]
    ldr r4, =0x015a0df0
    cmp r3, r4
    bne ext_stock
    movs r3, #32
    ldrb r3, [r7, r3]
    cmp r3, #0
    bne ext_stock
    subs r2, #4
    movs r3, #7
    muls r2, r3, r2
    ldrb r3, [r1, #21]
    cmp r3, #1
    bne use_builtin_recipes
    ldr r3, =SHELF_RECIPES+4-0x3200
    adds r4, r1, r3
    adds r4, r4, r2
    b apply_page2_recipe
use_builtin_recipes:
    adr r4, page2_defaults
    adds r4, r4, r2
apply_page2_recipe:
    /* Byte +6 mode: 0=STD, 1=MONO, 2=VIVID, 3=PORTRAIT, 4=LANDSCAPE. */
    movs r1, r7
    adds r1, #0x20
    ldrb r0, [r4, #6]
    cmp r0, #4
    bls mode_ok
    movs r0, #0
mode_ok:
    lsls r2, r0, #2
    adr r3, pc_tables
    ldr r2, [r3, r2]
    str r2, [r7, #44]          /* Swap native Nikon 3D Picture Control table! */
    cmp r0, #1
    bne page2_color
    movs r0, #1
    strb r0, [r1]              /* bIsMonochrome = 1 */
    movs r0, #0x80
    strb r0, [r1, #7]          /* FilterEffect = 0x80 (OFF) */
    strb r0, [r1, #8]          /* ToningType = 0x80 (B&W, zero tint!) */
    movs r0, #0x84
    strb r0, [r1, #9]          /* ToningLevel = 0x84 (Nikon B&W default) */
page2_color:
    movs r0, #0x80
    strb r0, [r1, #2]          /* Sharpness = 0 (soft analog optics, remove harsh digital oversharpening!) */
    ldrb r0, [r4, #0]
    strb r0, [r1, #3]
    ldrb r0, [r4, #1]
    strb r0, [r1, #4]
    ldrb r0, [r4, #2]
    strb r0, [r1, #5]
    ldrb r0, [r4, #3]
    strb r0, [r1, #6]
    ldrb r0, [r7, #0x14]
    cmp r0, #6
    bhi page2_replay
    movs r2, #4
    bl ext_adjust_wb
    movs r2, #5
    bl ext_adjust_wb
page2_replay:
    pop {r0, r1, r2, r3, r4}
    pop {r0}
    mov lr, r0
    ldr r0, [r5]
    movs r2, r7
    bx lr
ext_stock:
    pop {r0, r1, r2, r3, r4}
    pop {r0}
    mov lr, r0
    push {r3}
    ldr r3, =0x003e7509
    mov ip, r3
    pop {r3}
    bx ip
.thumb_func
ext_adjust_wb:
    ldrsb r0, [r4, r2]
    cmp r0, #0
    beq ext_wb_done
    adds r2, #0x18
    ldrsb r1, [r7, r2]
    cmp r1, #6
    bgt ext_wb_done
    movs r3, #6
    rsbs r3, r3, #0
    cmp r1, r3
    blt ext_wb_done
    adds r1, r1, r0
    cmp r1, #6
    ble ext_wb_lo
    movs r1, #6
ext_wb_lo:
    cmp r1, r3
    bge ext_wb_st
    movs r1, r3
ext_wb_st:
    strb r1, [r7, r2]
ext_wb_done:
    bx lr

.ltorg
.balign 4
roll_limits:
    .byte 99, 12, 24, 36
.balign 4
pc_tables:
    .word 0x015a0df0           /* 0: STANDARD */
    .word 0x015ade1c           /* 1: MONOCHROME */
    .word 0x015a98b8           /* 2: VIVID */
    .word 0x015b2380           /* 3: PORTRAIT */
    .word 0x015b68e4           /* 4: LANDSCAPE */
.balign 4
page2_defaults:
    /* contrast(0x80+d), brightness(0x80+d), sat(0x80+d), hue(0x80+d), ab, gm, mode */
    .byte 0x80, 0x80, 0x80, 0x80, 0, 0, 0      /* 05 CineStill 800T: neutral NEF + 05.LUT */
    .byte 0x80, 0x80, 0x80, 0x80, 0, 0, 0      /* 06 Velvia 50: neutral NEF + 06.LUT */
    .byte 0x83, 0x80, 0x80, 0x80, 0, 0, 1      /* 07 Tri-X 400: native MONOCHROME table, punchy B&W */
    .byte 0x7f, 0x81, 0x80, 0x80, 0, 0, 1      /* 08 Ilford HP5: native MONOCHROME table, soft B&W */
    .byte 0x80, 0x80, 0x80, 0x80, 0, 0, 0      /* 09 Portra 400: neutral NEF + 09.LUT */
    .byte 0x80, 0x80, 0x80, 0x80, 0, 0, 0      /* 10 Gold 200: neutral NEF + 10.LUT */
    .byte 0x82, 0x7f, 0x80, 0x80, 0, 0, 1      /* 11 Acros 100: native MONOCHROME, deep blacks & micro-contrast */
    .byte 0x80, 0x80, 0x80, 0x80, 0, 0, 0      /* 12 Ektar 100: neutral NEF + 12.LUT */
.balign 4
