- `helpers/falsify.py --record` keeps the stored patch's prose head when the text it is given has
  none of its own, as a bare `git diff -U3` has. The recorder read its patch text as the whole
  patch, so a bare diff recorded a patch that began at `Region:` and dropped the lines that say
  why the weakness is there. The patch still applied and still turned its harness red, so no gate
  caught it. A text that carries a head, or a stored patch with none, records as before, and the
  recorder never invents a head (#335).
