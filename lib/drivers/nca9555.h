#pragma once

// NXP NCA9555 16-bit I2C I/O expander. The binding describes the part for IO
// descriptions; the driver (drivers::Nca9555, deferred gpio pins) follows in
// IO phase 3a and will add its `driver:` entry here.

// clang-format off
/* daveos-io-binding/1
compatible: nxp/nca9555
description: NXP NCA9555 16-bit I2C I/O expander (two 8-bit ports), 400 kHz.
consumes:
  bus:
    interface: i2c
    # A2..A0 straps select 0x20..0x27.
    attachment: {address: {min: 0x20, max: 0x27}}
    # Register writes are a command byte plus up to two data bytes; reads use
    # a command write, repeated START, then up to two bytes.
    requires: {max_rate: 400 kHz, max_write: 3 bytes, max_read: 2 bytes, repeated_start: write_then_read_only}
  irq:
    interface: gpio-in
    optional: true
    without: [interrupt]
provides:
  gpio:
    interface: gpio
    count: 16           # P0.0-P0.7 are 0-7, P1.0-P1.7 are 8-15
    capabilities: {line: deferred, switchable: true, readback: true}
*/
// clang-format on
