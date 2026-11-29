otp_lib = static_library('tasuki-otp', ['record.cpp', 'store.cpp', 'flash.cpp'], dependencies: core_dep)
otp_dep = declare_dependency(link_with: otp_lib, dependencies: core_dep)
meson.override_dependency('tasuki-otp', otp_dep)
