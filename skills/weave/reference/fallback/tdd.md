# Test-driven development (fallback)

1. Pick the next behaviour. Test it through a public interface.
2. **Red:** write one test, run it, and see it fail because the behaviour is missing.
3. **Green:** write the least code that makes it pass. Run the whole related test file.
4. Refactor only while green.

One test, then its code; never all tests first. Expected values come from the spec or a worked example, not from repeating the implementation. Mock only what you do not own.
