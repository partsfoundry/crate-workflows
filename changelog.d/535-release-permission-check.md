- `check / supply-chain` checks the permissions of a caller's `release.yml`. A caller that grants
  less than the pinned release workflow asks for fails its pull request. The failure names the
  file, the job and the missing permission, such as `actions: write`. Before, the release run
  ended in `startup_failure` with no job and no message (#535, partsfoundry/file_allocation_table#98, partsfoundry/generational_table#62, partsfoundry/jh7110_entropy#74, partsfoundry/jh7110_pci_express#32, partsfoundry/memory_address_kinds#25, partsfoundry/pci_configuration_space#87).
