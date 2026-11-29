# Images are target objects: Meson builds them before invoking the programmer.
erase_args = get_option('bootloader') ? ['--erase-all'] : []
# By name, for app builds only. The app's project defines the run targets
# from these, so they carry the plain names in its build directory
# (docs/spec/apps.md: a run target defined inside a subproject is not
# reachable from the app's build directory).
programming_commands = {}
foreach backend : ['cubeprogrammer', 'openocd', 'plan']
  programming_target = backend == 'cubeprogrammer' ? 'flash' : 'flash-' + backend
  programming_commands += {programming_target:
    [python, files('../flash.py'), '--backend', backend,
     '--family', platform, '--openocd', get_option('openocd'),
     '--cubeprogrammer', get_option('cubeprogrammer'),
     '--serial', get_option('probe_serial')] + erase_args + firmware_images}
endforeach
