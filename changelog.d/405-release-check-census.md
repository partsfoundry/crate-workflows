- A release that adds or tightens a check that can refuse a caller's code censuses every caller
  before it publishes. `helpers/check_census.py` (provisional name) lists every repository whose
  workflows call the check's template workflow, runs the check over each caller's main, and files
  or updates one `triaged` issue per refused caller listing the refused names. Its `--notes-file`
  writes the release-notes links, and `docs/release-path.md` states the step. The ordinals check's
  census covered 45 caller repositories (48 crate manifests) and refused four:
  https://github.com/nifeos/capability_manifest_note/issues/2,
  https://github.com/nifeos/domain_name_resolution_contract/issues/2,
  https://github.com/partsfoundry/designware_ethernet_quality_of_service/issues/62,
  https://github.com/partsfoundry/ethernet_link_state/issues/16. The five callers #405 names and
  nifeos/moho_abi, with the five issues filed when v34 shipped, now pass with their rename issues
  closed: https://github.com/partsfoundry/e1000e_ethernet/issues/92,
  https://github.com/partsfoundry/extensible_host_controller_interface/issues/73,
  https://github.com/partsfoundry/pci_configuration_space/issues/66,
  https://github.com/partsfoundry/static_elf/issues/39,
  https://github.com/partsfoundry/generational_table/issues/58,
  https://github.com/nifeos/moho_abi/issues/91,
  https://github.com/partsfoundry/jh7110_clock_and_reset_devices/issues/22,
  https://github.com/partsfoundry/intrusive_queue/issues/35,
  https://github.com/partsfoundry/designware_mobile_storage/issues/97,
  https://github.com/partsfoundry/jh7110_audio_output/issues/21,
  https://github.com/partsfoundry/jh7110_watchdog/issues/23. (#405)
