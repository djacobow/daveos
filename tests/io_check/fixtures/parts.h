#pragma once

// Test-only bindings for tests/io_check; no C++ behind them.

// clang-format off
/* daveos-io-binding/1
compatible: test/bridge
properties:
  i2c_rate: {type: frequency, default: 100 kHz}
consumes:
  bus: {interface: spi, attachment: {mode: {enum: [0, 3]}}}
provides:
  i2c:
    interface: i2c
    capabilities: {rate: $i2c_rate, max_write: 32 bytes, max_read: 32 bytes, repeated_start: write_then_read_only, probe: true}
  gpio:
    interface: gpio
    count: 6
    capabilities: {line: deferred, switchable: true}
*/
// clang-format on

// clang-format off
/* daveos-io-binding/1
compatible: test/norate
consumes:
  bus: {interface: spi}
provides:
  i2c: {interface: i2c, capabilities: {max_write: 255 bytes, max_read: 255 bytes}}
*/
// clang-format on

// clang-format off
/* daveos-io-binding/1
compatible: test/eeprom
consumes:
  bus: {interface: i2c, span: 8, attachment: {address: {min: 0x50, max: 0x50}}}
*/
// clang-format on

// clang-format off
/* daveos-io-binding/1
compatible: test/loop
consumes:
  up: {interface: i2c}
provides:
  down: {interface: i2c, capabilities: {rate: 100 kHz}}
*/
// clang-format on

// clang-format off
/* daveos-io-binding/1
compatible: test/floating
*/
// clang-format on

// clang-format off
/* daveos-io-binding/1
compatible: test/sensor
consumes:
  bus: {interface: i2c, attachment: {address: {min: 0x40, max: 0x47}}}
  irq: {interface: gpio-in, optional: true, shared: true, without: [interrupt]}
  alert: {interface: gpio-in, optional: true, without: [alert]}
*/
// clang-format on

// clang-format off
/* daveos-io-binding/1
compatible: test/led
consumes:
  line: {interface: gpio-out}
*/
// clang-format on

// clang-format off
/* daveos-io-binding/1
compatible: test/mcu
resources: {pins: [PA0-PA3], instances: [I2C1]}
provides:
  gpio: {interface: gpio, names: [PA0-PA3], capabilities: {line: immediate}}
*/
// clang-format on
