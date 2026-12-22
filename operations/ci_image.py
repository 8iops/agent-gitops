"""Resolve a pinned official CI image before running the actual test once."""
import re
import subprocess
import sys


def resolve(reference):
    if not re.fullmatch(r"public\.ecr\.aws/docker/library/(postgres|golang)(:[\w.-]+)?@sha256:[0-9a-f]{64}", reference):
        raise ValueError("expected an immutable official CI image")
    if subprocess.run(["docker", "image", "inspect", reference], stdout=subprocess.DEVNULL,
                      stderr=subprocess.DEVNULL, timeout=5).returncode == 0:
        return reference

    pull = subprocess.run(["docker", "pull", reference], stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, text=True, timeout=90)
    print(pull.stdout, file=sys.stderr)
    if pull.returncode == 0:
        return reference
    if not re.search(r"toomanyrequests|too many requests|rate exceeded|\b429\b", pull.stdout, re.I):
        pull.check_returncode()

    mirror = reference.replace("public.ecr.aws/docker/", "docker.io/", 1)
    subprocess.run(["docker", "pull", mirror], stdout=sys.stderr, check=True, timeout=90)
    return mirror


if __name__ == "__main__":
    print(resolve(sys.argv[1]))
