.syntax unified
.thumb

/* Called immediately after loading MSP, before any stack-using calls.
 * No data/BSS dependencies; also covers constructors and initialization.
 * Each core/image paints only its own linked stack, never retained RAM. */
.section .text.tasuki_stack_paint,"ax",%progbits
.global tasuki_stack_paint
.type tasuki_stack_paint, %function
.thumb_func
tasuki_stack_paint:
  ldr r0, =_sstack
  ldr r1, =_estack
  ldr r2, =0xa5a5a5a5
1:
  cmp r0, r1
  bhs 2f
  str r2, [r0]
  adds r0, r0, #4   /* no post-indexed store on ARMv6-M */
  b 1b
2:
  bx lr
.size tasuki_stack_paint, .-tasuki_stack_paint
