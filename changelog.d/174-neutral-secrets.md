- The release secrets are `SMELTER_APP_ID` and `SMELTER_PRIVATE_KEY` in every workflow that reads
  them (`arm.yml`, `arm-this-repository.yml`, `canary-adopt.yml`, `kani-bump.yml`,
  `release-weekly.yml`, `release.yml`), in the callers the scaffold ships, and in the two documents
  that name them. The names carry no organization, so one workflow text reads whichever
  organization's store it runs in, and each organization defines its own pair. A run that finds
  either name missing fails naming the secret and partsfoundry/crate-workflows#174, and nothing
  falls back to `NIFE_SMELTER_*`: that pair is dead here, and a fallback would let the rename rot
  (partsfoundry/crate-workflows#174).
