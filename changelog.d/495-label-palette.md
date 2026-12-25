- `label_palette` in `settings/repository-settings.json` decides every label's color;
  `script/check-settings` compares colors of both kinds and reports a live label the palette does
  not name, `script/lint` refuses a duplicate or malformed color or a color copy that differs, and
  `script/apply-settings <owner>/<name> --labels-only` repairs a repository's labels alone (#495).
