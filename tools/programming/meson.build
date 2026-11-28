# Images are target objects: Meson builds them before invoking the programmer.
erase_args = get_option('bootloader') ? ['--erase-all'] : []
# By name. DaveOS's own builds define the run targets here; an app build
# exports the commands and the app's project defines the targets, so they
# carry the plain names in its build directory (docs/design/apps.md: Meson
# does not resolve an alias_target to a run target inside a subproject).
programming_commands = {}
foreach backend : ['cubeprogrammer', 'openocd', 'plan']
  programming_target = backend == 'cubeprogrammer' ? 'flash' : 'flash-' + backend
  programming_commands += {programming_target:
    [python, files('../flash.py'), '--backend', backend,
     '--family', platform, '--openocd', get_option('openocd'),
     '--cubeprogrammer', get_option('cubeprogrammer'),
     '--serial', get_option('probe_serial')] + erase_args + firmware_images}
  if not app_mode
    run_target(programming_target, command: programming_commands[programming_target])
  endif
endforeach
