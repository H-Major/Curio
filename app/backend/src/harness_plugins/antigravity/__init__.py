"""Options shared by the managed and native Antigravity ACP launches."""


# A second prompt can take ownership of the active turn. Enable only builds
# for which same-session delivery and the final reply were observed together.
PARALLEL_PROMPT_VERSIONS = ("1.6.3",)


def permission_flags(program, mode):
    # Keep unknown builds usable via the ACP callback. No per-turn CLI probe.
    if mode == "auto" and getattr(program, "version", None) in {
        "1.6.0",
        "1.6.1",
        "1.6.2",
        "1.6.3",
    }:
        return ["--dangerously-skip-permissions"]
    return []
