"""Policy settings, decided before any model code (proposal Appendix D).

Every limit the agent obeys lives here, in one place, so a reviewer can see them all
and change them without hunting through the code.
"""

# Diagnosis: below this confidence the agent writes a report instead of patching.
CONFIDENCE_THRESHOLD = 0.7

# Evidence: the most text (in characters) that may be collected for one recovery.
MAX_EVIDENCE_CHARS = 20_000
MAX_DIFF_CHARS_PER_FILE = 4_000  # one changed file's patch, at most

# Failure categories the agent may try to fix. Anything else gets a report only.
SUPPORTED_CATEGORIES = frozenset({"lint", "syntax", "unit_test"})

# Patches: limits checked before anything is validated.
MAX_PATCH_FILES = 3
MAX_PATCH_LINES = 40
MAX_FILE_CHARS_FOR_MODEL = 8_000  # a source file larger than this is not sent to the model
PROTECTED_PATHS = (".github/", "pyproject.toml", "setup.py", "setup.cfg", ".env")
TEST_PATHS = ("tests/", "test/")  # the agent fixes code, never the tests that judge it

# Validation: the only commands the sandbox may run, as `python -m <command>`.
VALIDATION_COMMANDS = (("ruff", "check", "."), ("pytest", "-q", "-p", "no:cacheprovider"))
VALIDATION_TIMEOUT_SECONDS = 120

# Model: which LLM to use, and the most it may write per answer.
DEFAULT_MODEL = "claude-haiku-5-5"
MODEL_MAX_TOKENS = 2_000

# Publishing: where fixes go, and the label they get.
RECOVERY_BRANCH_PREFIX = "recovery/"
PR_LABEL = "ai-proposed-fix"

# Webhook: which repositories may trigger a recovery, and the largest payload accepted.
ALLOWED_REPOSITORIES = frozenset({"mee-tan/demo-repo-recovery-agent-target"})
MAX_WEBHOOK_BYTES = 1_000_000
