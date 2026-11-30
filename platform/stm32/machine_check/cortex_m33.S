.syntax unified
.cpu cortex-m33
.fpu fpv5-sp-d16
.thumb

/* Two simultaneously loaded, register-specific, complementary patterns.
 * Read them all back before borrowing any tested register for comparison.
 * SP and PC remain in use. No arithmetic is performed on the FP values. */
.section .rodata.tasuki_machine_patterns,"a",%progbits
.balign 4
.Lpatterns:
.irp mask, 0, 0xffffffff
.set regnr, 0
.rept 46
.word ((0x55555555 + regnr * 0x9e3779b9) ^ \mask) & 0xffffffff
.set regnr, regnr + 1
.endr
.endr

.section .text.tasuki_machine_registers,"ax",%progbits
.global tasuki_machine_registers
.type tasuki_machine_registers,%function
.thumb_func
tasuki_machine_registers:
  push {r4-r12, lr}
  mrs r1, primask
  cpsid i
  mrs r2, control
  push {r1,r2}
  ldr r1, =0xe000ef34     /* FPCCR.LSPACT: inspect before any FP instruction */
  ldr r1, [r1]
  tst r1, #1
  bne .Ldefer
  vpush {s0-s31}
  sub sp, #192            /* 46 readbacks, expected pointer, passes remaining */
  ldr r0, =.Lpatterns
  movs r1, #2
.Lpass:
  strd r0, r1, [sp, #184]
  add r1, r0, #56
  vldmia r1, {s0-s31}
  ldmia r0, {r0-r12,lr}
  stmia sp, {r0-r12,lr}
  add r1, sp, #56
  vstmia r1, {s0-s31}
  ldr r0, [sp, #184]
  mov r1, sp
  movs r2, #46
.Lcompare:
  ldr r3, [r0], #4
  ldr r4, [r1], #4
  cmp r3, r4
  bne .Lfail
  subs r2, #1
  bne .Lcompare
  ldr r1, [sp, #188]
  subs r1, #1
  bne .Lpass
  movs r0, #0
  b .Lrestore_fp
.Lfail:
  movs r0, #1
.Lrestore_fp:
  add sp, #192
  vpop {s0-s31}
  b .Lrestore
.Ldefer:
  movs r0, #2
.Lrestore:
  pop {r1,r2}
  msr control, r2
  isb
  msr primask, r1
  pop {r4-r12,pc}
.size tasuki_machine_registers, .-tasuki_machine_registers
