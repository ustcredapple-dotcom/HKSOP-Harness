"""Build the pinned public Core with sparse, shallow Git transfer. No downloaded CAD."""

import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


def prepare(target):
    config = json.loads(Path(__file__).with_name("core-lock.json").read_bytes())
    if not shutil.which("git") or not shutil.which("node"):
        raise ValueError("Install Git and Node.js 20+ to run optional native checks")
    if (
        int(subprocess.check_output(["node", "-p", "process.versions.node"], text=True).split(".")[0])
        < 20
    ):
        raise ValueError("Native optical verification requires Node.js 20+")
    if target.exists() or target.is_symlink():
        raise ValueError("Choose a new Core directory. Existing checkouts are never overwritten.")
    target = target.resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".core-", dir=target.parent) as temp:
        folder = Path(temp) / "checkout"
        folder.mkdir()

        def run(*args):
            subprocess.run(args, cwd=folder, check=True, timeout=300)

        run("git", "init", "-q")
        run("git", "remote", "add", "origin", config["repository"] + ".git")
        run("git", "config", "remote.origin.promisor", "true")
        run("git", "config", "remote.origin.partialclonefilter", "blob:none")
        run("git", "sparse-checkout", "init", "--cone")
        run("git", "sparse-checkout", "set", *config["paths"])
        run("git", "fetch", "--no-tags", "--depth=1", "--filter=blob:none", "origin", config["commit"])
        run("git", "checkout", "--detach", config["commit"])
        got = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=folder, text=True).strip()
        if got != config["commit"]:
            raise ValueError("Git returned a different commit")
        run(sys.executable, "-B", "hksop.py", "catalog", "build", "--design-only")
        if (
            hashlib.sha256((folder / "library/catalog.json").read_bytes()).hexdigest()
            != config["catalogSha256"]
        ):
            raise ValueError("Generated public catalog differs from the checked release")
        folder.rename(target)
    print("Native planning ready:", target)
