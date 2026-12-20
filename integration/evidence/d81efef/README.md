# Two clean runs of d81efef · 20 December 2026

**G0 remains open; criterion decisions stay with the reviewer.** Candidate `d81efef033e201eb6b6c426c6d91e9c082c500fc` is the final source set for review s-5b7739c0 step 1 (findings 1, 2 and 4). Storing this evidence in a follow-up commit does not change the tested SHA.

**Method:**
- Runs A and B are two fresh clones from GitHub on the same x86-64 Linux workstation, run in parallel 20:39–20:42Z.
- Each has its own IVX_WORKSPACE and Bazel output base. They share the user-level download cache.
- IVX_EXPECTED_SHA was set to the candidate. DISPLAY and WAYLAND_DISPLAY were unset.
- Each ran `scripts/ci sitl`, then `scripts/ci host`. Both exited 0.
- [A](A.json) and [B](B.json) record times, tests, host checks, the locked sources and digests.
- The compiler is the AGL 22.0.1 toolchain from ivx-toolchain `d3c6b71` (GCC 15.3.0, glibc 2.43).

| Scope | Result | Observation |
|---|---|---|
| Sources | PASS | Both runs: head `d81efef`, 0 dirty files, the same 12 locked host sources. Source lock `f6bd28e6…`, module lock `7ea32609…`. |
| Contract | PASS | API descriptor `7c07fd70…` and native FC descriptor `7e80d842…` are equal in A and B. |
| Native stack | PASS | Five Bazel tests in each run. The [native trace](native.jsonl) `a79d9d7e…` is byte-identical in A, in B and in hosted run [50677079955](https://github.com/ivx-dev/ivx/actions/runs/50677079955). It includes the s-c36efe64 retry cases. |
| Legacy replay | PASS | The [eight local traces](legacy.jsonl) `b0dc1b37…` are byte-identical in A, in B and hosted. The new `inputs` check validated fixture, scenarios and expected results by schema before replay. Roadmap S01–S08 integrated assertions remain NOT_RUN ([audit](../../m0-audit.md#scheduling-of-the-integrated-assertions)). |
| Native executable | **FAIL** (raw digest) | A `dfd4883a…` and B `5cc1daea…` differ. With each output base path replaced by a placeholder and the GNU build ID zeroed, the two files are identical (0 differing bytes). The toolchain SDK lives in the output base: its absolute path is the program interpreter and appears in 9 strings from the static runtime, and the build ID follows from it. Executables are reproducible only per output-base path. They matched raw at `0e6dfd6` with the earlier compiler. |
| Hosted CI | PASS | [50677079955](https://github.com/ivx-dev/ivx/actions/runs/50677079955): host and sitl success; artifact revision `d81efef`. |
| Image plan, boards | NOT_RUN | No image build for this candidate. The SD card flashed with the official AGL 22.0.1 Qt demo image is not a build of ours, and its boot was not observed. |

Not covered: cross-host reproducibility, the AC05 dial path (finding 3), and HAL and board evidence.
