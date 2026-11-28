#pragma once

#include <stdbool.h>
#include <stdint.h>
#ifdef __cplusplus
extern "C" {
#endif
bool UsbDeviceInit(void);
void UsbDeviceInterrupt(void);
void UsbDeviceStop(void);
bool UsbDeviceReady(void);
// Call with interrupts masked; storage survives through UsbTransmitComplete.
bool UsbDeviceTransmit(const uint8_t* bytes, uint32_t size);
// Task context, any time: re-arm reception if UsbReceive paused it. Masks
// interrupts briefly; does nothing unless reception is paused.
void UsbDeviceResumeReceive(void);
// Application callbacks, invoked in USB interrupt context. UsbReceive returns
// whether the application can take another full packet; when it cannot, the
// device stops accepting OUT data (the host is NAKed, not dropped) until
// UsbDeviceResumeReceive().
bool UsbReceive(const uint8_t* bytes, uint32_t size);
void UsbTransmitComplete(void);
// Called after TX hardware releases its buffers, on close/reset/disconnect.
void UsbSessionReset(void);
#ifdef __cplusplus
}
#endif
