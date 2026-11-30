/* Append after the board (or slot) script so all flash load addresses,
   including initialized RAM, have already been assigned. */
SECTIONS
{
  ASSERT(tasuki_machine_block <= LENGTH(FLASH), "machine_check_flash_bytes exceeds the flash region")
  ASSERT(tasuki_machine_guard < _estack - _sstack, "machine_check_stack_guard_bytes exceeds available stack headroom")
  tasuki_machine_image = ORIGIN(FLASH);
  .machine_crc (READONLY) : ALIGN(4)
  {
    tasuki_machine_table = ABSOLUTE(.);
    LONG(0)
    . += tasuki_machine_tables * 4 * ((tasuki_machine_table - tasuki_machine_image
                                    + tasuki_machine_block - 1) / tasuki_machine_block) - 4;
  } > FLASH
}
