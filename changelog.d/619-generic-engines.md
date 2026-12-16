- Nineteen generic files move here from nife: fifteen engines and the four shell selftests that
  held them there. `helpers/apt-install.sh` keeps the second Ubuntu mirror and now writes
  `ci-ubuntu-fallback`; `helpers/rustup-retry.sh` retries a toolchain download; and
  `helpers/memory-bounded-runner.sh`, `helpers/memory_fence.py`, `helpers/open-kvm.sh`,
  `helpers/end-descendants.sh` and `helpers/under-each-sh.sh` carry the process and memory bounds.
  `helpers/patch-section-check.sh`, `helpers/base_token_head_check.py`,
  `helpers/workflow_parses.py`, `helpers/workflow_checkout_retry.py` and `helpers/issue_forms.py`
  judge a caller's tree. `helpers/commit-msg-selftest.sh` holds `scaffold/.githooks/commit-msg` to
  its trailer rule. `helpers/clippy_record.py` takes the lint ratchet as `--ratchet`, and
  `helpers/organization_rename.py` takes the organization names as `--old` and `--new`. `script/lint`
  runs every selftest (#619).
