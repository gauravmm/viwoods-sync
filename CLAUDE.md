# CLAUDE.md

## Docs and comments

- Keep documents as short as possible.
- Docs and comments carry only information that is not obvious, not innately discoverable from the code/repo, and not redundant with either.
- Follow the `ste-writing` skill on every doc, comment and docstring you write or touch, not only when asked. Use the STE-flavored mode, and strict mode for error messages and procedures.
- Follow the `terse-comments` skill on the same text. It decides what a comment says. `ste-writing` decides how the sentence reads.
- No historical information (what changed, what it used to be, why something was rejected) in docs or comments unless specifically allowed. Git history keeps it discoverable.
- Do not line-wrap markdown. Write one line per paragraph or bullet.
- ASCII only in Python files, README.md and CLAUDE.md (pre-commit enforces this): no en/em dashes, curly quotes, or other Unicode gremlins. `spec/` is exempt because it quotes device output verbatim, including Chinese error strings. `.claude/` is exempt because it is vendored.

## Layout

- One flat package, `viwoods_sync/`, and one test file at the root. No src layout and no workspace, so hatchling needs only the `packages = [...]` line already in pyproject.toml.
- No runtime dependencies. The library is stdlib only, and a new dependency needs a reason that a few lines of stdlib cannot cover.
- `samples/` holds real notes pulled off the device and is gitignored, so the self-check runs locally and CI skips it. Do not commit device data.
- `spec/DISCOVERY.md` is the HTTP API. `spec/NOTEFILES.md` is the `.note` archive format. Both are reverse-engineered and mark what is verified and what is not. Trust them over guessing, and fold any new measurement back into them.

## Workflow

- `python3 test_viwoods_sync.py` is the self-check. It needs `samples/` and no network.
- `uvx ruff@0.16.1 check .`, `uvx ruff@0.16.1 format .`, `uvx pyright@1.1.411` and `uvx --from pymarkdownlnt==0.9.39 pymarkdown --config pyproject.toml scan spec/*.md *.md` are what pre-commit and CI run. Pyright runs in strict mode.
- A bare code fence fails MD040. Tag every fence, and use `text` for output, paths and pseudo-code.
- If you delete or rename a spec, fix every reference to it in the same commit. `rg 'spec/[A-Za-z0-9/_-]+\.md' viwoods_sync spec *.md` lists them.
- Fix stale spec references opportunistically when you write nearby.
- Make intermediate commits freely when you work autonomously. When you code interactively with the user, do not commit until the user asks. Expect tweak-review cycles and flatten them into one commit.

## The device

- The tablet runs the server only while it is awake, and it dies without warning. A failed connection is normal, not a bug. Retry, and say "wake the tablet" to the user.
- The device has no delete endpoint. Every upload and every `/packageFile` call leaves a file that only a human can remove on the tablet. Never upload from a test, and validate a written `.note` offline first.
- Reach the device at `http://viwoods-aipaper:8090`. There is no auth, no HTTPS, and no conditional request support, so change detection is polling.
- When a rule or design decision surfaces during work, record it here.
