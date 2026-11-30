# Benchmark checklist (fallback)

Before accepting a measured number, get evidence from a run for each point:

1. **Limiter.** What bounds the number? Profile in a separate run.
2. **Tuning.** Both sides ran with production builds, settings and data.
3. **Limits.** The result breaks no physical limit (bandwidth, cores, the share the changed code took).
4. **Errors.** Failures were counted and the outputs are correct.
5. **Repeats.** At least 5 alternating runs per side; report the median and range.
6. **Relevance.** The effect shows on the end-to-end path a user waits on.
7. **Work happened.** The timed region actually did the work (nothing lazy or skipped).

Verdict: faster, slower, no measurable difference, or inconclusive. Use inconclusive when the limiter is unknown, a side was untuned, or point 4 or 7 was not checked.
