"""Publish the existing monitor commit and reconcile ambiguous Pages responses."""
import os
import subprocess
import sys

from github_retry import retry


def command(*args):
    result = subprocess.run(args, capture_output=True, text=True)
    if result.stderr:
        print(result.stderr, file=sys.stderr)
    result.check_returncode()
    return result.stdout.strip()


def push():
    for attempt in range(3):
        try:
            retry(lambda: command("git", "push", "origin", "HEAD:main"), "Monitor push")
            return
        except subprocess.CalledProcessError as exc:
            if attempt == 2 or not any(reason in exc.stderr for reason in
                                       ("(fetch first)", "(non-fast-forward)")):
                raise
            retry(lambda: command("git", "pull", "--rebase", "origin", "main"), "Monitor pull")


def pages():
    endpoint = f"repos/{os.environ['GITHUB_REPOSITORY']}/pages/builds"
    head = command("git", "rev-parse", "HEAD")

    def ensure_build():
        # A lost POST response may mean GitHub already started the build.
        status, commit = command("gh", "api", endpoint + "/latest",
                                 "--jq", "[.status,.commit] | @tsv").split()
        if status in ("queued", "building") or (status == "built" and commit == head):
            return
        command("gh", "api", "--method", "POST", endpoint, "--silent")

    retry(ensure_build, "Pages build")


if __name__ == "__main__":
    {"push": push, "pages": pages}[sys.argv[1]]()
