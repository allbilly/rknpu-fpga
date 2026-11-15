"""Preserve GNU Make pipe jobserver descriptors across Python subprocesses."""
import os
import re


def jobserver_fds():
    """Return only the advertised pipe endpoints; leave FIFO jobservers alone.

    The caller's make recipe must be recursive (+). Invalid/closed advertised
    descriptors are an error, not permission to discard MAKEFLAGS or warnings.
    """
    matches = re.findall(r"(?:^|\s)--jobserver-(?:auth|fds)=([^\s]+)",
                         os.environ.get("MAKEFLAGS", ""))
    if not matches or matches[-1].startswith("fifo:"):
        return ()
    value = matches[-1]
    if not re.fullmatch(r"\d+,\d+", value):
        raise RuntimeError("Unsupported make jobserver authorization: " + value)
    fds = tuple(int(fd) for fd in value.split(","))
    for fd in fds:
        os.fstat(fd)
    return fds
