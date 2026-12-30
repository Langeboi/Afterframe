#!/usr/bin/env python3
"""Install or refresh the Solo NVIDIA stack using Docker Compose's resolved settings."""
import argparse
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys

HERE = Path(__file__).resolve().parent


def compose_command():
    """Check the client before passing Compose-only flags to the Docker CLI."""
    diagnostics = []
    for command in (["docker", "compose"], ["docker-compose"]):
        name = " ".join(command)
        try:
            probe = subprocess.run([*command, "version", "--short"], capture_output=True, text=True)
        except OSError as exc:
            diagnostics.append(f"{name}: {exc.strerror}")
            continue
        version = probe.stdout.strip()
        match = re.match(r"^v?(\d+)\.(\d+)(?:\D|$)", version)
        if probe.returncode or not match:
            diagnostics.append(f"{name}: cannot read version (try '{name} version')")
        elif tuple(map(int, match.groups())) < (2, 24):
            diagnostics.append(f"{name}: {version} is too old")
        else:
            print(f"Using {name} {version}", flush=True)
            return [*command, "--env-file", ".env", "-f", "compose.yaml"]
    sys.exit("Afterframe requires Docker Compose 2.24 or newer.\n" + "\n".join(diagnostics) +
             "\nFor Docker CE install docker-compose-plugin. For Ubuntu docker.io install "
             "docker-compose-v2 if available. See README.md for Debian and other setups.\n"
             "Then run python3 deploy.py check again.")


def output(*args):
    return subprocess.check_output(args, text=True).strip()


def update():
    if not (HERE / ".git").exists():
        sys.exit("Update requires a Git clone. See README.md for ZIP installations.")
    if output("git", "branch", "--show-current") != "main" or output("git", "status", "--porcelain"):
        sys.exit("Update needs a clean main branch. Save your changes first.")
    subprocess.run(["git", "pull", "--ff-only", "origin", "main"], check=True)
    os.execv(sys.executable, [sys.executable, str(HERE / "deploy.py"), "up"])


def settings(compose):
    config = json.loads(output(*compose, "config", "--format", "json"))
    service = config["services"]["controller"]
    uid, gid = map(int, service["user"].split(":"))
    if uid <= 0 or gid <= 0:
        sys.exit("Use positive numeric APP_UID and APP_GID for an unprivileged user.")
    if os.geteuid() and (uid, gid) != (os.geteuid(), os.getegid()):
        sys.exit("Use your own UID/GID or run as root to initialize another account's data.")
    mounts = {v["target"]: Path(v["source"]) for v in service["volumes"]}
    root = mounts["/state"].parent.resolve()
    libraries = [mounts["/library/shows"], mounts["/library/movies"]]
    for folder in libraries:
        if not folder.is_dir() or not os.access(folder, os.R_OK | os.X_OK):
            sys.exit(f"Missing or inaccessible media directory: {folder}")
    paths = [root, HERE, *(folder.resolve() for folder in libraries)]
    finished = mounts["/finished"]
    if finished != Path(service["environment"]["AF_FINISHED_DIR"]) or not finished.is_absolute():
        sys.exit("Set FINISHED_DIR to an absolute path on the Docker host.")
    if finished != root / "finished":
        if finished.is_symlink() or not finished.is_dir():
            sys.exit(f"Mount or create the output directory first: {finished}")
        paths.append(finished.resolve())
    for i, folder in enumerate(paths):
        for other in paths[:i]:
            if folder == other or folder in other.parents or other in folder.parents:
                sys.exit(f"Use separate folders for the checkout, data, custom output and libraries: {folder}, {other}")
    env = service["environment"]
    if int(env["LIBRARY_SCAN_SECONDS"]) < 1 or int(env["SETTLE_SECONDS"]) < 0:
        sys.exit("Use a positive scan interval and a nonnegative settle time.")
    print("Data", root, "  App user", service["user"])
    print("TV", libraries[0], "  Movies", libraries[1])
    print("Finished Shorts", finished)
    return root, uid, gid


def prepare(root, uid, gid):
    os.umask(0o077)
    for folder in [root] + [root / d for d in ("inbox", "finished", "state", "work", "models", "auth", "secrets")]:
        if folder.is_symlink():
            sys.exit(f"Unexpected symlink in data directory: {folder}")
        if not folder.exists():
            folder.mkdir(parents=True)
            if not os.geteuid():
                os.chown(folder, uid, gid)
        elif not folder.is_dir():
            sys.exit(f"Expected a directory: {folder}")
    password = root / "auth/password"
    if not password.exists():
        with password.open("x") as f:
            f.write(secrets.token_hex(24) + "\n")
            if not os.geteuid():
                os.fchown(f.fileno(), uid, gid)
    if password.is_symlink() or not password.is_file() or len(password.read_bytes().strip()) < 16:
        sys.exit(f"Check the existing password file: {password}")
    if password.read_bytes().startswith(b"$afterframe$"):
        print("Dashboard user admin. Use your saved password or reset with python3 deploy.py password.")
    else:
        print(f"Dashboard user admin. Read {password} privately.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["check", "prepare", "up", "update", "reset", "password"], nargs="?", default="up")
    parser.add_argument("--delete-shorts", action="store_true", help="Reset only. Delete Solo renders and restart the entire queue.")
    args = parser.parse_args()
    if (args.action == "reset") != args.delete_shorts:
        parser.error("Use reset --delete-shorts together to start over and delete all local Shorts.")
    os.chdir(HERE)
    if args.action == "update":
        update()
    if not Path(".env").is_file():
        sys.exit("Copy .env.example to .env and edit the two library paths first.")
    compose = compose_command()
    if args.action == "password":
        subprocess.run([*compose, "exec", "dashboard", "python", "dashboard_password.py"], check=True)
        return
    storage = settings(compose)
    if args.action == "check":
        return
    prepare(*storage)
    if args.action == "prepare":
        return
    subprocess.run(["nvidia-smi", "-L"], check=True)
    subprocess.run([*compose, "build", "controller"], check=True)
    subprocess.run([*compose, "run", "--rm", "--no-deps", "controller", "python", "preflight.py"], check=True)
    # The Stories page needs its own large image. Shorts must start without it.
    studio = subprocess.run([*compose, "build", "studio"]).returncode == 0
    if not studio:
        print("The picture and voice service for Stories could not be built. Shorts work as usual. "
              "Run python3 deploy.py up to try again.", file=sys.stderr)
    if args.action == "reset":
        subprocess.run([*compose, "stop", "dashboard", "controller"], check=True)
        try:
            subprocess.run([*compose, "run", "--rm", "--no-deps", "controller", "python",
                            "reset_queue.py", "--delete-shorts"], check=True)
        except subprocess.CalledProcessError:
            print("Reset did not finish. Services left stopped to protect the queue. "
                  "Resolve the error and rerun reset --delete-shorts.", file=sys.stderr)
            raise
    subprocess.run([*compose, "up", "-d", "--no-build", *([] if studio else ["--scale", "studio=0"])], check=True)
    subprocess.run([*compose, "ps"], check=True)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        sys.exit(str(exc))
