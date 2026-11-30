# Code review (fallback)

Read the full diff, then review it on two separate axes.

- **Standards:** the repo's documented conventions. Also look for duplication, unclear names, needless abstraction, unhandled errors, resource leaks, data races and security holes.
- **Spec:** every requirement is implemented and correct, including edge cases; nothing unrequested was added.

Report each axis separately: severity · file:line · defect · fix. Verify a finding against the code before reporting it.
