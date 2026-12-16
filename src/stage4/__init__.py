"""Stage 4 entry points.

Slice 4.1a ships the tool layer only. The eval command described in
STAGE4_SCOPE.md section 12 (``python -m src.stage4.run_stage4``) arrives with the
later slices, once the audit writer, policy engine, suite and planners exist.
Building it now would produce a command that cannot compute any table.
"""
