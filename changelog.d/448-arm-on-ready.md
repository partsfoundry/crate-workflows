- `arm.yml` judges a bot's pull request again when it is marked ready. The scaffold's `arm` caller
  adds `ready_for_review` to its events. A pull request of our own app is armed then only when the
  app itself marked it ready. On an earlier release `arm.yml` does not check who did, so a caller
  adds the event only together with the pin of this release or a later one (#448).
