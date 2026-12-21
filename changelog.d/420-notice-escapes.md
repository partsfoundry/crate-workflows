- `script/check-settings` and `script/apply-settings` escape `%`, `\r` and `\n` as `%25`, `%0D`
  and `%0A` in every `::notice::` line so a multi-line error cannot split the annotation (#420).
