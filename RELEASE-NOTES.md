# AssetForge 0.9.5 — blender-skills 1.3.5 and 1.4.0

A compatibility release for the newest blender-skills.

## Fixed

- blender-skills 1.3.5 makes its headless runner undo Git Bash path conversion whenever `MSYSTEM` is set. AssetForge calls that runner with a native argument list that Git Bash never touched, so when AssetForge was itself started from Git Bash, an argument beginning with `/` reached Blender with an extra slash (`/Root` became `//Root`). AssetForge now clears `MSYSTEM` for that call, and the argument arrives as written.

## Verified

Windows 11, Python 3.14, Blender 5.3.0, blender-skills 1.4.0 (`main`; 1.3.5 is the latest tag):

- Through the real runner with `MSYSTEM` set, `/Root` arrived as `//Root`. With `MSYSTEM` cleared, it arrived as `/Root`.
- Upstream checks pass: `validate_skills.py` OK, and 80 of 80 headless tests pass.
- The full AssetForge suite passes, including the real-Blender blender-skills runner tests.

## Not verified

No recipe changed behaviour on Linux or macOS, where `MSYSTEM` is not set.
