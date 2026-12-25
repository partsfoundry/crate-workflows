- `check.yml` gains the job `tests (32-bit)`, which runs the crate's tests on
  `i686-unknown-linux-musl`. A crate that supports only 64-bit targets sets `test-32-bit: false`
  with its reason. The job is not a required check, and a red one stops a release (#488).
  The census of the callers ran it over 51 manifests in 47 repositories and refused 14:
  https://github.com/nifeos/caretaker_start_conventions/issues/14,
  https://github.com/nifeos/ext4/issues/36,
  https://github.com/nifeos/file_system_fixture/issues/23,
  https://github.com/nifeos/measured_boot/issues/14,
  https://github.com/nifeos/memory_region_heap/issues/15,
  https://github.com/nifeos/moho_abi/issues/107,
  https://github.com/nifeos/subtree_scope/issues/41,
  https://github.com/nifeos/user_mode_runtime/issues/37,
  https://github.com/partsfoundry/capability_table/issues/54,
  https://github.com/partsfoundry/domain_name_stub_resolver/issues/47,
  https://github.com/partsfoundry/generational_table/issues/60,
  https://github.com/partsfoundry/page_frames/issues/12,
  https://github.com/partsfoundry/rsext4/issues/252,
  https://github.com/partsfoundry/static_elf/issues/66.
