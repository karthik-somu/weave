# Diagnosing bugs (fallback)

1. Build a fast command that fails because of this bug. Run it and see it fail before reading further.
2. Shrink the failing case until every remaining part matters.
3. List several causes that could explain it, each with a prediction that would disprove it.
4. Test one prediction at a time. Tag temporary logging so it is easy to remove.
5. State the cause with the evidence. The fix gets a regression test that failed first.

Done when the cause is shown by evidence, not guessed. Remove the temporary logging.
