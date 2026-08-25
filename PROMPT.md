# SCALE & MEMORY CONSTRAINT — read this before writing any test

This whole project — building it AND verifying it — must run comfortably on a single
laptop with well under 1GB of RAM and well under a few minutes of wall-clock time for
the full test suite, even at maximum verification thoroughness. This is a hard
constraint, not a suggestion: a previous run of this exact harness crashed the host
machine (kernel panic from memory exhaustion) because verification harnesses were
generating and holding huge numbers of test cases, huge synthetic datasets, or huge
in-memory corpora simultaneously.

Wherever the brief below names a large scale — hundreds of thousands of fuzz cases,
millions of rows, billion-scale data, tens of thousands of benchmark instances — treat
that number as illustrative of the KIND of adversarial/thorough testing intended, not
a literal target. Replace it with a small, sharply chosen set: tens to a few hundred
cases is almost always enough if they're the right cases. Rigor comes from how well
you've targeted real edge cases and failure modes, not from statistical volume.

Concretely:
- Any generated test corpus must be small (KBs, not GBs) and should stream or be
  discarded rather than held entirely in memory when there's any chance it's large.
- Prefer a fixed, small, seeded set of adversarial/boundary cases over large random
  sampling. If you do randomized/property-based testing, cap it at a few hundred
  trials, not thousands or more.
- Never spawn more than a couple of heavy child processes (compilers, solvers,
  simulators) concurrently from within your own test harness.
- If a requirement below is only meaningful at large scale (e.g. "billion-scale
  storage", "10 million rows"), explicitly downscale it in your README (state the
  scale you actually tested at, e.g. "10,000 rows" or "50MB dataset") and explain why
  that's sufficient to validate the same algorithmic properties — the point is
  proving the mechanism is correct, not literally reproducing production scale.
- Your test suite's peak memory usage and wall-clock time are themselves things to
  measure and report in the README, the same way you report other metrics.

Everything else in this brief still applies at full rigor — this constraint governs
*scale*, not *correctness standards*.

---

# Build: a decompiler whose output recompiles to the same behavior

Take optimized machine code for a real architecture and produce readable, *recompilable* source whose recompiled binary is semantically equivalent to the input. Not a pseudo-code listing — actual source that a compiler accepts and that behaves identically.

## Why this is brutal
- Optimization destroys the structures you are trying to recover: inlining erases functions, loop transformations erase loop shape, SROA erases structs, and the register allocator erases variables. Recovering variables at all requires type and storage inference from usage.
- Control flow recovery from arbitrary CFGs is the classic hard problem. Real optimized code is irreducible, has shared tails, computed jumps, and tail-merged blocks. Producing structured output without an explosion of gotos or code duplication is a genuine algorithmic challenge.
- Type recovery is inference over a lattice with unification across memory accesses, including unions, arrays of structs, and pointer arithmetic that is indistinguishable from integer math.
- Calling conventions, varargs, stack protectors, PIC/GOT indirection, and tail calls each break naive lifting.
- Success is only meaningful if you *verify* it, which means building an equivalence checker as well as a decompiler.

## Requirements
1. Lift a real ISA (x86-64 or AArch64, a substantial subset including SIMD) to an IR with precise semantics, including flags.
2. Recover: functions and boundaries, calling conventions, stack frames, local variables, types (including structs, arrays, pointers), and control structure.
3. Structural control-flow recovery producing goto-free output where possible; report the goto count and where duplication was used instead.
4. Emit compilable C (or Rust) that a real compiler accepts with no manual edits.
5. Handle at least: `-O2` optimized code, stripped symbols, position-independent code, switch jump tables, tail calls, and inlined library functions.
6. An equivalence verifier: recompile the output and check behavioral equivalence against the original.
7. Readability metric: report a defended measure (variable count, goto count, expression nesting) versus the original source where available.

## Harness and tests
- **Round-trip equivalence, the centerpiece:** take a corpus of at least 300 real C programs, compile at `-O2`, decompile, recompile, and check equivalence by differential execution over generated inputs with full observable behavior compared — return values, stdout, memory writes via an instrumented allocator, and syscall traces. Report the pass rate honestly.
- **Optimization ablation:** the same source at `-O0`, `-O1`, `-O2`, `-O3`, `-Os`. Report the pass rate at each. The drop from `-O0` to `-O2` is the real measurement.
- **Irreducible CFG:** hand-crafted irreducible control flow. Report gotos and duplication.
- **Type recovery scoring:** for programs where source is known, score recovered struct layouts against ground truth field-by-field.
- **Jump tables and tail calls:** dedicated cases; a mis-recovered jump table silently drops cases.
- **SIMD:** vectorized loops must recompile to equivalent behavior, even if scalarized.
- **Adversarial:** an obfuscated binary with opaque predicates. State what happens; a documented failure is acceptable, a silent wrong answer is not.

## Deliverable
A complete, buildable implementation plus the verification harness as a runnable CLI. Use git and commit incrementally so progress is inspectable. Write a README stating: the architecture and why you chose it, the invariants you rely on, your measured results against ground truth or the reference implementation, and an explicit limits section — what this cannot do, and why. Any number in the README you did not actually measure must be labeled unmeasured. Never report a metric you did not compute.

Scope note: this is a multi-day-sized problem for a human team. Do not deliver a sketch, a skeleton, a subset, or a "production-ready foundation". Build the real thing, run the harness, fix what it finds, and iterate until the numbers are genuinely good.

DO NOT ASK ME ANY QUESTIONS. MAKE ASSUMPTIONS. DO NOT STOP UNTIL YOU ARE CONVICTED OF THE PERFECTION OF YOUR WORK
