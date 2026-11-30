# Codebase design (fallback)

Vocabulary for where tests and interfaces go:

- **Module:** a unit with an interface and an implementation. **Deep** modules hide a lot behind a small interface; prefer them.
- **Interface:** everything a caller must know to use the module, including its errors and side effects.
- **Seam:** a public boundary where behaviour can be observed or swapped without editing code inside. Tests live at seams.
- **Adapter:** the code on one side of a seam that fits an outside system to the interface.

Put a seam where a test needs to observe behaviour or replace an outside system, and nowhere else.
