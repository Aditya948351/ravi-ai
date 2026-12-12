"""Safe local command execution for tests and diagnostics."""

from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class CommandResult:
    """Captured result from a local shell command."""

    returncode: int
    stdout: str
    stderr: str


def run_shell_command(
    command: str, cwd: Path | None = None, timeout: int = 60
) -> CommandResult:
    """Execute a command in cwd and return captured stdout/stderr."""
    completed = subprocess.run(
        command,
        cwd=str(cwd) if cwd else None,
        shell=True,
        check=False,
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    return CommandResult(
        returncode=completed.returncode,
        stdout=completed.stdout,
        stderr=completed.stderr,
    )
