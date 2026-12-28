"""Exercise the real shell entry point with no Docker socket or database."""
import os
from pathlib import Path
import subprocess

import pytest


@pytest.mark.parametrize("codes,expected,probes", [
    ("0", 47, 1), ("124 0", 47, 2), ("124 124", 124, 2),
    ("1", 1, 1), ("124 1", 1, 2), ("127", 127, 1),
])
def test_postgres_probe(tmp_path, codes, expected, probes):
    def command(name, body):
        path = tmp_path / name
        path.write_text("#!/bin/bash\nset -eu\n" + body)
        path.chmod(0o755)

    command("timeout", """
echo "$*" >> "$TRACE"
read -r code rest < "$RESULTS"
echo "$rest" > "$RESULTS"
exit "$code"
""")
    # Fail at the first post-probe command to guard against retrying setup.
    command("python3", 'echo setup >> "$TRACE"; exit 47')
    command("docker", "exit 99")
    trace = tmp_path / "trace"
    results = tmp_path / "results"
    results.write_text(codes + "\n")
    env = dict(os.environ, PATH=str(tmp_path) + os.pathsep + os.environ["PATH"],
               TRACE=str(trace), RESULTS=str(results))
    script = Path(__file__).resolve().parents[1] / "runtime/8i/test-postgres.sh"
    result = subprocess.run(["bash", str(script)], env=env, capture_output=True, text=True, timeout=5)
    assert result.returncode == expected
    steps = ["5s docker info", "20s docker info"][:probes]
    assert trace.read_text().splitlines() == steps + (["setup"] if expected == 47 else [])
    assert result.stderr.count("8i docker probe attempt=") == probes
    assert ("status=recovered" in result.stderr) == (probes == 2 and expected == 47)
