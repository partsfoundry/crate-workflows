- The changelog fold's prose cap judges the file it is about to write, not the file as it stood. A
  released section that would take `CHANGELOG.md` over the cap, or within 10 per cent of it, moves
  to `CHANGELOG-archive.md`. Sections move oldest first, and the fold stops as soon as the live
  file fits. The fold creates that page at the first crossing and appends to it after that. The top
  of `CHANGELOG.md` links the page, so a reader looking for an old release is told where it is. The
  page is a history, so it carries no word cap. Its sentences are judged as the live file's are,
  and a finding names the file it is in. `apply` prints each file's words before and after, and the
  changelog pull request stages the page it writes. A section is never cut to fit and the cap is
  not raised (#325, ruled 2026-12-15 UTC).
