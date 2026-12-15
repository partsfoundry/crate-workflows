# A draft pull request says what it is blocked on

Provisional name.

A draft pull request is a claim that one named thing has not happened yet. The body says what
that thing is, so a reader knows what to wait for, and so a draft cannot stand in for work that
was merely not finished. Marking the pull request ready is the statement that the thing happened.

## The line

The body carries one line that begins `Blocked on:` and names the thing, for example:

```
Blocked on: waiting for #123
```

The words after the colon are free text: a pull request number, a ruling, a release, a person.
The line may also sit in a hidden comment, where a pull request template can keep its prompts out
of the rendered page:

```
<!-- Blocked on: waiting for #123 -->
```

A `Blocked on:` line inside a fenced code block is a quoted example, not a statement, so the
check reads it as absent. A line with nothing after the colon is absent too. The check reads
whether a statement is present, not whether it is true, so `Blocked on: nothing at all` passes
and the reviewer can judge the answer.

A pull request that is not a draft needs no line, and the check lets it through however its body
reads.

## Where the check runs

`check / supply-chain` runs `helpers/draft_blocked_on.py` (provisional name) at each pull request
event, on the body and the draft state the event carries. It reads the body from the event and
never calls the API. A draft with no line fails that required check, and the failure names the
line to add; off a pull request the step does nothing.
