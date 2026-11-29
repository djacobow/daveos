# build-config.json: what the app build contains (board, features and their
# sources, fixture facts) and every artifact's path by name. Exported as
# app_build_config; the app's project copies it to the top of its build
# directory at configure time, where tools and the HIL harness read it
# (docs/spec/apps.md#what-tasuki-builds). Included from both the host and the
# STM32 recipes in ../meson.build, once app_artifacts is complete.
app_build_values = configuration_data()
app_build_values.set('BOARD', board)
# An app's own board's directory (absolute); empty for a Tasuki board.
app_build_values.set('BOARD_DIRECTORY', board_is_app ? board_directory : '')
app_build_values.set('BOOTLOADER', get_option('bootloader') ? 'true' : 'false')
app_build_values.set('LOGGING', get_option('logging') ? 'true' : 'false')
app_build_values.set('FEATURES', features.length() > 0 ? '"' + '", "'.join(features) + '"' : '')
app_feature_sources = []
foreach name : features
  app_feature_sources += ['"' + name + '": "' + feature_sources.get(name, '') + '"']
endforeach
app_build_values.set('FEATURE_SOURCES', ', '.join(app_feature_sources))
app_build_values.set('FIXTURE', fixture)
app_build_values.set('FIXTURE_HAS',
  fixture_has.length() > 0 ? '"' + '", "'.join(fixture_has) + '"' : '')
app_build_values.set('APP', app_name)
app_artifact_lines = []
foreach name, path : app_artifacts
  app_artifact_lines += ['"' + name + '": "' + path + '"']
endforeach
app_build_values.set('ARTIFACTS', ',\n    '.join(app_artifact_lines))
app_build_config = configure_file(input: 'build-config.json.in', output: 'build-config.json',
  configuration: app_build_values)
