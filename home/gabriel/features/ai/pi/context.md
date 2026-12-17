# Subagents

Delegate only when the user asks. Give each child a self-contained task and don't ask it to spawn more agents. Children share the working directory, not this conversation; keep concurrent work independent.

Run each child in a separate bash call using `pi --mode json --no-session -p "<task>"` with a generous timeout (e.g. 1800 seconds). Inspect the returned JSONL directly or use `jq` on the provided output file to check progress and extract the final answer. Check each child's exit status and verify its final answer.

Omit `--no-session` for resumable work. Use `--no-tools` for reasoning only or `--tools read,grep,find,ls` for read-only review. Model and thinking settings come from Pi's configuration, not the parent session; pass `--model provider/id --thinking level` to override them.
