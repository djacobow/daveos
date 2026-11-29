
#include "boot/control.h"
#include "core/logging/log_format.hpp"
#include "core/logging/logger.hpp"
#include "core/platform/platform.hpp"
#include "layout.h"
#include "platform/stm32/families/stm32h5/crc32.h"
#include "platform/stm32/families/stm32h5/memory_map.h"
#include "platform/stm32/families/stm32h5/reliability.h"
#include TASUKI_CMSIS_HEADER
#include "target.hpp"  // the board's facts, including its log UART
#include "util/boot_version_stamp.h"

// The bootloader for every H5 board with an A/B layout, Tasuki's or an
// app's (docs/spec/apps.md#an-apps-own-board). It logs on the board's vcp
// console when that is USART1-3 (tools/target.py header), and is silent
// otherwise.

namespace {
  namespace core = tasuki::core;
  namespace boot = tasuki::boot;
  namespace h5 = tasuki::platform::stm32h5;
  volatile std::uint32_t milliseconds = 0;
  constexpr core::Time kNoImageDelay = 1000000;
  constexpr std::uint32_t kUartWaitBudget = 640000;

  class Runtime {
   public:
    core::Time now() const { return core::Time{milliseconds} * 1000; }

    bool in_interrupt() const { return __get_IPSR() != 0; }

    // Return a snapshot: nested callbacks replace the active context.
    // cppcheck-suppress returnByReference
    core::Context context() const { return context_; }

    void context(const core::Context& value) { context_ = value; }

    void notify() {}

    void enter() {
      mask_ = __get_PRIMASK();
      __disable_irq();
    }

    void leave() { __set_PRIMASK(mask_); }

   private:
    std::uint32_t mask_ = 0;
    core::Context context_{"boot", "main"};
  } runtime;

  void Uart(std::string_view text) {
#if defined(TARGET_BOOT_UART)
    for (char byte : text) {
      std::uint32_t budget = kUartWaitBudget;
      while (!(TARGET_BOOT_UART->ISR & USART_ISR_TXE_TXFNF) && --budget) {
        __NOP();
      }
      if (!budget) {
        return;
      }
      TARGET_BOOT_UART->TDR = static_cast<std::uint8_t>(byte);
    }
#else
    (void)text;
#endif
  }

  core::Subscriber sink{nullptr, [](void*, const core::LogRecord& record) {
                          core::LogPrefix prefix(record);
                          Uart(prefix.view());
                          Uart(record.message);
                          Uart("\r\n");
                        }};
  auto logger = core::make_logger<2, 128>(runtime, core::SubscriberList{sink});
  h5::Flash flash{&runtime,
                  [](void* p) { return static_cast<Runtime*>(p)->now(); }};
  tasuki::util::crc32::Service crc{h5::crc32_backend()};

  template <typename... Args>
  void Log(core::Level level, core::Format<Args...> format,
           const Args&... args) {
    logger.write(level, {},
                 core::make_format_args<Args...>(format, args...).view());
    logger.flush();
  }

  void Initialize() {
    SystemCoreClockUpdate();
    SysTick_Config(SystemCoreClock / 1000);
    __enable_irq();
#if defined(TARGET_BOOT_UART)
    constexpr std::uint32_t pin = TARGET_BOOT_UART_TX_PIN;
    auto* port = TARGET_BOOT_UART_TX_PORT;
    TARGET_BOOT_UART_TX_PORT_ENABLE();
    TARGET_BOOT_UART_ENABLE();
    (void)RCC->APB1LENR;
    // Establish the UART idle level before connecting its alternate function.
    // Selecting AF while the transmitter is disabled creates a false start bit.
    port->PUPDR = (port->PUPDR & ~(3u << (2 * pin))) | (1u << (2 * pin));
    port->AFR[pin / 8] = (port->AFR[pin / 8] & ~(15u << (4 * (pin % 8)))) |
                         (TARGET_BOOT_UART_TX_AF << (4 * (pin % 8)));
    TARGET_BOOT_UART->CR1 = 0;
    TARGET_BOOT_UART->PRESC = 0;
    TARGET_BOOT_UART->BRR = SystemCoreClock / 1000000;
    TARGET_BOOT_UART->CR1 = USART_CR1_TE | USART_CR1_UE;
    port->MODER = (port->MODER & ~(3u << (2 * pin))) | (2u << (2 * pin));
#endif
    SCB->SHCSR = SCB->SHCSR | SCB_SHCSR_MEMFAULTENA_Msk |
                 SCB_SHCSR_BUSFAULTENA_Msk | SCB_SHCSR_USGFAULTENA_Msk;
  }

  [[noreturn]] __attribute__((naked)) void Enter(std::uint32_t, std::uint32_t) {
    __asm volatile("msr msp, r0\n cpsie i\n bx r1\n");
  }

  [[noreturn]] void Jump(std::uint32_t address) {
    auto* vectors = reinterpret_cast<const std::uint32_t*>(address);
    auto stack = vectors[0], entry = vectors[1];
#if defined(TARGET_BOOT_UART)
    std::uint32_t budget = kUartWaitBudget;
    while (!(TARGET_BOOT_UART->ISR & USART_ISR_TC) && --budget) {
      __NOP();
    }
#endif
    __disable_irq();
    SysTick->CTRL = 0;
    SysTick->VAL = 0;
    SCB->ICSR = SCB_ICSR_PENDSTCLR_Msk | SCB_ICSR_PENDSVCLR_Msk;
    for (std::uint32_t i = 0; i <= (SCnSCB->ICTR & 15); ++i) {
      NVIC->ICER[i] = 0xffffffff;
      NVIC->ICPR[i] = 0xffffffff;
    }
#if defined(TARGET_BOOT_UART)
    TARGET_BOOT_UART->CR1 = 0;
#endif
    SCB->VTOR = address;
    __set_CONTROL(0);
    __set_BASEPRI(0);
    __set_FAULTMASK(0);
    __set_MSPLIM(0);
    __DSB();
    __ISB();
    Enter(stack, entry);
  }
}  // namespace

extern "C" void SysTick_Handler() { milliseconds = milliseconds + 1; }

extern "C" void NMI_Handler() {
  if (!h5::handle_flash_ecc()) {
    Tasuki_FaultCapture(nullptr, 0, 0);
  }
}

int main() {  // never mangled; the startup file calls it as main
  Initialize();
  const auto& version = tasuki::build::kBootloaderVersion;
  h5::set_fault_identity(version, 0);
  Log(core::Level::info, "Tasuki bootloader {}.{}", version.major,
      version.minor);
  if (version.build == tasuki::util::Version::kLocal) {
    Log(core::Level::info, "Build local; Git {}{}", version.commit,
        version.dirty ? " dirty" : "");
  } else {
    Log(core::Level::info, "Build {}; Git {}{}", version.build, version.commit,
        version.dirty ? " dirty" : "");
  }
  boot::Control control(flash.driver(), boot::kLayout, crc);
  auto selection = control.select();
  if (selection.status == core::Status::ok) {
    const auto address = boot::kLayout.slots[selection.slot];
    const auto* vectors = reinterpret_cast<const std::uint32_t*>(address);
    if (vectors[0] > h5::memory::kRamBase + 0x800 &&
        vectors[0] <= h5::memory::kRamEnd && !(vectors[0] & 7) &&
        (vectors[1] & 1) && (vectors[1] & ~1u) >= address &&
        (vectors[1] & ~1u) - address < selection.image.size) {
      Log(core::Level::info, "Boot slot {} ({}), CRC verified",
          static_cast<char>('A' + static_cast<int>(selection.slot)),
          selection.trial ? "trial" : "confirmed");
      Jump(address);
    }
    selection.status = core::Status::incompatible;
  }
  Log(core::Level::error, "No bootable image: {}; resetting",
      enum_name(selection.status));
  // Preserve any application failure record across fallback/no-image boots.
  tasuki::util::fault::Data previous;
  if (!tasuki::util::fault::read(h5::retained_fault(), previous)) {
    previous.kind = tasuki::util::fault::Kind::boot;
    previous.status = static_cast<std::uint32_t>(selection.status);
    previous.version = version;
    tasuki::util::fault::save(h5::retained_fault(), previous);
  }
  auto start = runtime.now();
  while (runtime.now() - start < kNoImageDelay) {
    __NOP();
  }
  h5::reset();
}
