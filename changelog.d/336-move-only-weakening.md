- `helpers/falsify.py --record --weakening` accepts a move-only weakening whose removed and added
  lines are equal but whose post-image differs from its pre-image, writing its `Region:` line from
  the hunk's pre-image. A hunk whose post-image equals its pre-image still weakens nothing and is
  refused (#336).
