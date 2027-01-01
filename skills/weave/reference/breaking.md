# Breaking review

For `Risk: high` work, after the usual review and in the same Session. Your brief leaves out the Implementer's handover, so that you judge the work and not its reasons.

1. **Aim at the acceptance criteria.** For each one, ask how the work could break it: the same request twice or two at once, a slow or lost connection, empty, huge or odd input, a step that fails halfway, a second user, wrong rights, a restart, a time or date at an edge. Look for what the Implementer's tests don't cover.
2. **Try it by running code.** Change nothing the repo tracks. Work in `.weave/try/`, which git ignores; `git clone -q . .weave/try/copy` gives you a copy to change.
3. **Show each problem.** A problem counts only when it is shown. Write one test that fails because of it. It must fail because the work is wrong, not because of a slip in the test: read its output. weave runs it on a fresh copy of the work, where it has to fail too. Where a test isn't possible, give exact steps that reproduce the problem.
4. **A fault outside this Ticket** doesn't block it. Put it under its own heading; the user decides about it.

Your note keeps the severity list of the usual review under `## Findings` and adds these headings, before the verdict line:

````
## Findings

none

## Tried to break it

- <what you did> → <what happened>

## Broken

### <the problem in a few words>
Criterion: <the criterion it breaks>
File: tests/test_double_submit.py
Run: python3 -m pytest tests/test_double_submit.py

```python
<the whole test file>
```

### <a problem no test can show>
Criterion: <the criterion>
Steps:
1. <exact step, with its command or input>
2. <what you see, and what the criterion says instead>

## Outside this Ticket

### <the fault in a few words>
<where it is, what goes wrong, how to see it>
````

- `File:` is a new file where the project keeps its tests, never one that is there already. `Run:` is one of the commands your brief lists, word for word, with your file in place of the tests it names, or added at its end when it names none.
- Leave out `## Broken` or `## Outside this Ticket` when there is nothing under it. `## Tried to break it` always has a list: a pass without one isn't accepted.
- `VERDICT: fail` when anything under `## Broken` is shown, or a finding should block.
