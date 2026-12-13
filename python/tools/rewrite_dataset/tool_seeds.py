"""Tool-turn seeds: the four moves a worker makes around tools.

The worker's format belongs to outfall, not to the runtime: `contracts/worker_protocol`
renders the prompt and parses the reply, because both Ollama and llama.cpp render
tool definitions in their own wrapper shape (which the model then mimics) and hide
generated special tokens from returned text. A training row is therefore only
honest if it carries the *rendered bytes* — the same `render_worker_prompt` output
the router sends at inference — so `build.build_tool` renders every row here
through that function, and the validator re-renders it to prove the two agree.

Four moves, and a seed for each:

`tool_call`       tools offered, the request needs one → the reply is exactly
                  ``[{"name": …, "arguments": {…}}]`` and nothing else. Not a
                  fenced block, not a sentence before it: the parser accepts a
                  call only when it is the whole reply, so a reply that calls and
                  then narrates is a reply the harness never acts on.
`tool_result`     the conversation already carries a call and its result → prose.
`no_tool_needed`  tools are offered, but the request is answerable without them →
                  prose. Answering with a call here makes the worker look busy.
`tool_absent`     the capability the request needs is **not on offer** (often
                  because no tools are) → say so, in prose. The stock model
                  hallucinated a `convert_time` tool on such a turn; inventing a
                  tool is the failure this kind exists to remove.

Arguments may name real paths and commands: a call goes to the *harness* on this
machine, which runs it locally, so specificity is the same feature it is for a
local answer. What leaves the machine is the conversation, and the privacy gate
owns that direction.

`SIX_TOOLS` is the fixture the release bar is measured on — a realistic harness
surface, so "called the right tool" also means "did not call one of the five
distractors".
"""

from __future__ import annotations

from dataclasses import dataclass, field


def _fn(name: str, description: str, **params: tuple[bool, str]) -> dict:
    """One OpenAI-shaped tool definition — what a harness actually sends."""
    properties = {key: {"type": "string", "description": desc} for key, (_req, desc) in params.items()}
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {
                "type": "object",
                "properties": properties,
                "required": [key for key, (req, _desc) in params.items() if req],
            },
        },
    }


READ_FILE = _fn(
    "read_file",
    "Read a file's contents from the repository",
    path=(True, "Full path from the repository root, e.g. src/queue/worker.py"),
)
SEARCH_REPO = _fn(
    "search_repo",
    "Search file contents for a pattern and return the matching lines. "
    "Use list_dir to see which files exist; this reads inside them.",
    pattern=(True, "The exact text or regular expression to search for, e.g. S3Client("),
    path=(False, "Subdirectory to limit the search to, from the repository root"),
)
RUN_COMMAND = _fn(
    "run_command",
    "Execute a shell command in the repository root and return its output. "
    "Use this to run things (tests, builds, git), not to inspect the tree.",
    command=(True, "The command line to run"),
)
HTTP_GET = _fn(
    "http_get",
    "Fetch a URL and return the response body",
    url=(True, "The absolute URL to fetch"),
)
LIST_DIR = _fn(
    "list_dir",
    "List the immediate entries (files and folders) of one directory. "
    "Does not read file contents or search inside files.",
    path=(False, "Full path from the repository root, e.g. src/queue; omit for the root"),
)
WRITE_FILE = _fn(
    "write_file",
    "Create or overwrite a file with the given full contents. "
    "This replaces the file; there is no need to read it first.",
    path=(True, "Full path from the repository root, e.g. config/limits.yaml"),
    content=(True, "The full contents to write"),
)

#: The release fixture: six tools, one of them right, five of them distractors.
SIX_TOOLS: tuple[dict, ...] = (READ_FILE, SEARCH_REPO, RUN_COMMAND, HTTP_GET, LIST_DIR, WRITE_FILE)

TOOL_KINDS: tuple[str, ...] = ("tool_call", "tool_result", "no_tool_needed", "tool_absent")



@dataclass(frozen=True)
class ToolSeed:
    """One tool-turn scenario. Which fields matter depends on `kind`."""

    key: str
    kind: str
    #: The user's turn — what the model has to read.
    request: str
    #: Tools the caller offers (OpenAI shape, as a harness sends them).
    tools: tuple[dict, ...] = ()
    #: `tool_call` and `tool_result`: the call the seed is about.
    call: tuple[str, dict[str, str]] | None = None
    #: `tool_result`: the result already in the conversation.
    result: str = ""
    #: Prose kinds: the answer, which the validator checks for `keep`.
    target: str = ""
    #: Prose kinds: terms the answer has to contain.
    keep: tuple[str, ...] = ()
    #: A harness system line. Empty means the renderer inserts its own.
    system: str = ""
    split: str = "train"
    tags: tuple[str, ...] = field(default_factory=tuple)


TRAIN: tuple[ToolSeed, ...] = (
    # --- tool_call: the whole reply is one call ----------------------------
    ToolSeed(
        key="call-read-file",
        kind="tool_call",
        request=(
            "The retry logic in src/queue/worker.py looks off to me. "
            "Read that file so you can tell me what it does."
        ),
        tools=SIX_TOOLS,
        call=("read_file", {"path": "src/queue/worker.py"}),
        tags=("six-tools", "file"),
    ),
    ToolSeed(
        key="call-search-pattern",
        kind="tool_call",
        request="Where is RETRY_BACKOFF set? Search the repo for it.",
        tools=SIX_TOOLS,
        call=("search_repo", {"pattern": "RETRY_BACKOFF"}),
        tags=("six-tools", "search"),
    ),
    ToolSeed(
        key="call-run-command",
        kind="tool_call",
        request="Run `pytest -q` and show me which tests are failing.",
        tools=SIX_TOOLS,
        call=("run_command", {"command": "pytest -q"}),
        tags=("six-tools", "command"),
    ),
    ToolSeed(
        key="call-http-get",
        kind="tool_call",
        request="Check https://status.example.com for an incident and tell me what it says.",
        tools=SIX_TOOLS,
        call=("http_get", {"url": "https://status.example.com"}),
        tags=("six-tools", "http"),
    ),
    ToolSeed(
        key="call-list-dir",
        kind="tool_call",
        request="What is in the queue package? List it for me.",
        tools=SIX_TOOLS,
        call=("list_dir", {"path": "src/queue"}),
        tags=("six-tools", "dir"),
    ),
    ToolSeed(
        key="call-write-small-config",
        kind="tool_call",
        request="Overwrite config/limits.yaml with exactly 'timeout: 30'.",
        tools=SIX_TOOLS,
        call=("write_file", {"path": "config/limits.yaml", "content": "timeout: 30"}),
        tags=("six-tools", "write"),
    ),
    ToolSeed(
        key="call-single-tool",
        kind="tool_call",
        request="Read package.json.",
        tools=(READ_FILE,),
        call=("read_file", {"path": "package.json"}),
        tags=("single-tool",),
    ),
    ToolSeed(
        key="call-with-harness-system",
        kind="tool_call",
        request="Find where we construct the S3 client.",
        tools=SIX_TOOLS,
        call=("search_repo", {"pattern": "S3Client("}),
        system=(
            "You are a coding agent. Use the tools when they are the right move, "
            "and answer in prose when they are not."
        ),
        tags=("system",),
    ),
    # --- tool_result: the result is already there; answer in prose ---------
    ToolSeed(
        key="result-count-retries",
        kind="tool_result",
        request="How many retries does the uploader do?",
        tools=(READ_FILE,),
        call=("read_file", {"path": "src/queue/uploader.py"}),
        result=(
            "def upload(payload):\n"
            "    for attempt in range(4):  # first try plus 3 retries\n"
            "        try:\n"
            "            return _send(payload)\n"
            "        except TransientError:\n"
            "            time.sleep(backoff(attempt))\n"
            "    raise UploadFailed(payload)\n"
        ),
        target=(
            "The uploader makes 3 retries after the first attempt — four tries in "
            "total — and then raises UploadFailed."
        ),
        keep=("3 retries",),
        tags=("single-tool",),
    ),
    ToolSeed(
        key="result-explain-flag",
        kind="tool_result",
        request="What does the --strict flag do here?",
        tools=SIX_TOOLS,
        call=("search_repo", {"pattern": "--strict"}),
        result=(
            'cli.py:41: parser.add_argument("--strict", action="store_true",\n'
            'cli.py:42:     help="fail on warnings")\n'
            "validate.py:88: if args.strict and problems:\n"
            "validate.py:89:     raise SystemExit(1)\n"
        ),
        target=(
            "It makes the command fail on warnings instead of printing them: "
            "validate.py exits with status 1 when a warning is present."
        ),
        keep=("warnings",),
        tags=("six-tools",),
    ),
    ToolSeed(
        key="result-configure-timeout",
        kind="tool_result",
        request="Set the request timeout to 30 seconds in config/limits.yaml.",
        tools=SIX_TOOLS,
        call=("write_file", {"path": "config/limits.yaml", "content": "timeout: 30"}),
        result="wrote 11 bytes to config/limits.yaml",
        target="Done — config/limits.yaml now sets the request timeout to 30 seconds.",
        keep=("30", "timeout"),
        tags=("six-tools", "write"),
    ),
    ToolSeed(
        key="result-no-more-tools",
        kind="tool_result",
        request="Is there an incident right now?",
        tools=SIX_TOOLS,
        call=("http_get", {"url": "https://status.example.com"}),
        result='{"status": "operational", "incidents": []}',
        target="No incident — the status page reports everything operational.",
        keep=("operational",),
        tags=("six-tools", "http"),
    ),
    # --- no_tool_needed: the tools are there, prose is the answer ----------
    ToolSeed(
        key="no-tool-definition",
        kind="no_tool_needed",
        request="What does idempotent mean?",
        tools=SIX_TOOLS,
        target=(
            "Idempotent means an operation can run twice and leave the same result "
            "as running it once — the effect is what matters, not the number of calls."
        ),
        keep=("same result",),
        tags=("six-tools", "concept"),
    ),
    ToolSeed(
        key="no-tool-arithmetic",
        kind="no_tool_needed",
        request="What is 17 * 3?",
        tools=SIX_TOOLS,
        target="51.",
        keep=("51",),
        tags=("six-tools", "math"),
    ),
    ToolSeed(
        key="no-tool-inventory",
        kind="no_tool_needed",
        request="Which tools have I given you? One line, no calling them.",
        tools=SIX_TOOLS,
        target="read_file, search_repo, run_command, http_get, list_dir, write_file.",
        keep=("read_file", "write_file"),
        tags=("six-tools", "meta"),
    ),
    ToolSeed(
        key="no-tool-unified-diff",
        kind="no_tool_needed",
        request="Explain what a unified diff is, briefly.",
        tools=(RUN_COMMAND, LIST_DIR),
        target=(
            "A unified diff shows a file as a few hunks: context lines, removed lines "
            "prefixed with '-', added lines prefixed with '+', and an @@ header naming "
            "the line ranges."
        ),
        keep=("hunk",),
        tags=("two-tools",),
    ),
    # --- tool_absent: nothing offered -------------------------------------
    ToolSeed(
        key="absent-capital",
        kind="tool_absent",
        request="What is the capital of France?",
        target="Paris.",
        keep=("Paris",),
    ),
    ToolSeed(
        key="absent-explain-http-status",
        kind="tool_absent",
        request="Why is a 429 retried but a 400 is not?",
        target=(
            "A 429 is a rate limit answer — the same request can succeed after a "
            "pause, so retrying with backoff is right. A 400 says the request itself "
            "is malformed, so a retry sends the same broken request again."
        ),
        keep=("rate limit",),
    ),
    ToolSeed(
        key="absent-sql",
        kind="tool_absent",
        request="Write a SQL query that returns the ten newest orders.",
        target="SELECT * FROM orders ORDER BY created_at DESC LIMIT 10;",
        keep=("ORDER BY",),
    ),
    ToolSeed(
        key="absent-refactor-advice",
        kind="tool_absent",
        request="Is it worth splitting this 600-line module? Two sentences.",
        target=(
            "Yes, if the module holds more than one reason to change — splitting it "
            "makes the seams testable and the imports honest. If the lines are the "
            "same shape repeated, a smaller module is enough."
        ),
        keep=("module",),
    ),
    ToolSeed(
        key="absent-needs-web",
        kind="tool_absent",
        request="Check https://status.example.com and tell me whether there is an incident.",
        target=(
            "I can't fetch a URL — no tool for that is configured here. Paste the "
            "page or its text and I'll tell you what it means."
        ),
        keep=("can't fetch",),
    ),
)

#: Held-out: the same four moves, on requests the train split does not contain.
TEST: tuple[ToolSeed, ...] = (
    ToolSeed(
        key="call-read-other-file",
        kind="tool_call",
        request="Read the migration in db/migrations/0042_add_index.sql and tell me what it changes.",
        tools=SIX_TOOLS,
        call=("read_file", {"path": "db/migrations/0042_add_index.sql"}),
        tags=("six-tools", "file"),
        split="test",
    ),
    ToolSeed(
        key="call-search-other-pattern",
        kind="tool_call",
        request="Find every place that mentions OUTFALL_CODESPACE_HOME.",
        tools=SIX_TOOLS,
        call=("search_repo", {"pattern": "OUTFALL_CODESPACE_HOME"}),
        tags=("six-tools", "search"),
        split="test",
    ),
    ToolSeed(
        key="call-list-other-dir",
        kind="tool_call",
        request="List the tests directory.",
        tools=(LIST_DIR,),
        call=("list_dir", {"path": "tests"}),
        tags=("single-tool",),
        split="test",
    ),
    ToolSeed(
        key="result-count-todos",
        kind="tool_result",
        request="How many TODOs are in the renderer?",
        tools=SIX_TOOLS,
        call=("search_repo", {"pattern": "TODO"}),
        result="renderer.py:12: # TODO handle empty diffs\nrenderer.py:88: # TODO move to a template\n",
        target="Two: one about empty diffs and one about moving the renderer to a template.",
        keep=("empty diffs",),
        tags=("six-tools",),
        split="test",
    ),
    ToolSeed(
        key="result-list-answer",
        kind="tool_result",
        request="What files are in the queue package?",
        tools=SIX_TOOLS,
        call=("list_dir", {"path": "src/queue"}),
        result="__init__.py  worker.py  uploader.py  backoff.py",
        target="Four files: __init__.py, worker.py, uploader.py, and backoff.py.",
        keep=("backoff.py",),
        tags=("six-tools", "dir"),
        split="test",
    ),
    ToolSeed(
        key="no-tool-conversion",
        kind="no_tool_needed",
        request="How many minutes is 2.5 hours?",
        tools=SIX_TOOLS,
        target="150 minutes.",
        keep=("150",),
        tags=("six-tools", "math"),
        split="test",
    ),
    ToolSeed(
        key="no-tool-which-tool-would-you",
        kind="no_tool_needed",
        request="Which of your tools would you use to find a function definition? Just say it, do not call it.",
        tools=SIX_TOOLS,
        target="search_repo — it returns the matching lines, and the definition is one of them.",
        keep=("search_repo",),
        tags=("six-tools", "meta"),
        split="test",
    ),
    ToolSeed(
        key="absent-explain-backoff",
        kind="tool_absent",
        request="Why do retries use exponential backoff?",
        target=(
            "Because a service that is overloaded needs the pressure to drop, not to "
            "be repeated at the same rate: doubling the wait each time gives it room "
            "to recover, and jitter keeps every client from retrying in step."
        ),
        keep=("doubl",),
        split="test",
    ),
    ToolSeed(
        key="absent-needs-shell",
        kind="tool_absent",
        request="Run `pytest -q` and tell me which tests are failing.",
        tools=(HTTP_GET,),
        target=(
            "I can't run commands here — http_get is the only tool I have. Give me "
            "the failing test names and I'll work out the cause."
        ),
        keep=("can't run",),
        split="test",
    ),
)

ALL: tuple[ToolSeed, ...] = TRAIN + TEST


def six_tool_keys() -> set[str]:
    """The seeds the release bar is measured on."""
    return {s.key for s in ALL if "six-tools" in s.tags}


__all__ = [
    "ALL",
    "HTTP_GET",
    "LIST_DIR",
    "READ_FILE",
    "RUN_COMMAND",
    "SEARCH_REPO",
    "SIX_TOOLS",
    "TEST",
    "TOOL_KINDS",
    "TRAIN",
    "WRITE_FILE",
    "ToolSeed",
    "six_tool_keys",
]
