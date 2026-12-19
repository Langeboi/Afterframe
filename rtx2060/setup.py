#!/usr/bin/env python3
"""One-time Debian/Ubuntu host configuration for the RTX 2060 Solo stack."""
import getpass
from ipaddress import IPv4Address
import os
from pathlib import Path
import secrets
import shutil
import stat
import subprocess
import sys

UID = GID = 568
DATA = Path("/srv/afterframe-solo")
CREDENTIALS = Path("/etc/afterframe-solo-smb")
FSTAB = Path("/etc/fstab")
SERVER_FILE = Path(__file__).with_name("server.local")


def libraries():
    address = SERVER_FILE.read_text().strip() if SERVER_FILE.is_file() else input("SMB server IPv4 address: ").strip()
    try:
        server = IPv4Address(address)
    except ValueError:
        sys.exit("Use an IPv4 address for the SMB server.")
    return {f"//{server}/Shows": Path("/mnt/afterframe/tv"),
            f"//{server}/Movies": Path("/mnt/afterframe/movies")}


def private_file(path, owner):
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_uid != owner or info.st_mode & 0o077:
        sys.exit(f"Expected a private regular file owned by UID {owner}: {path}")


def credentials():
    if not CREDENTIALS.exists():
        if not sys.stdin.isatty():
            sys.exit("Run from an interactive terminal to enter the SMB credentials.")
        user = input("Read-only SMB username for both shares: ").strip()
        domain = input("SMB domain (Enter for none): ").strip()
        password = getpass.getpass("SMB password: ")
        if not user or not password or any(c in user+domain+password for c in "\r\n\0"):
            sys.exit("Invalid or empty SMB login.")
        with CREDENTIALS.open("x") as f:
            os.fchmod(f.fileno(), 0o600)
            f.write(f"username={user}\npassword={password}\n")
            if domain:
                f.write(f"domain={domain}\n")
    private_file(CREDENTIALS, 0)


def options():
    return (f"ro,nosuid,nodev,noexec,credentials={CREDENTIALS},uid={UID},gid={GID},"
            "forceuid,forcegid,file_mode=0440,dir_mode=0550,vers=3")


def entries(current, shares):
    """Refuse competing entries. Never rewrite another mount or duplicate our own."""
    pending = []
    for source, target in shares.items():
        line = f"{source} {target} cifs {options()},_netdev,nofail,x-systemd.automount 0 0"
        matches = [row for row in current.splitlines()
                   if row.split('#')[0].split()[1:2] == [str(target)]]
        if matches and matches != [line]:
            sys.exit(f"Check the existing {FSTAB} entry for {target} before continuing.")
        if not matches:
            pending.append(line)
    return pending


def mount_share(source, target):
    if target.resolve() != target:
        sys.exit(f"Unexpected symlink in {target}")
    target.mkdir(mode=0o755, parents=True, exist_ok=True)
    # Access first to trigger an existing systemd automount after a reboot.
    with os.scandir(target) as directory:
        empty = next(directory, None) is None
    if not os.path.ismount(target):
        if not empty:
            sys.exit(f"Refusing to hide existing files under {target}")
        subprocess.run(["mount", "-t", "cifs", source, str(target), "-o", options()], check=True)
    actual = subprocess.check_output(["findmnt", "-rn", "-M", str(target), "-t", "cifs,smb3",
                                      "-o", "SOURCE,OPTIONS"], text=True).split()
    if len(actual)!=2 or actual[0]!=source or "ro" not in actual[1].split(","):
        sys.exit(f"Expected {source} mounted read-only at {target}")
    subprocess.run(["ls", "-A", str(target)], user=UID, group=GID, extra_groups=[],
                   stdout=subprocess.DEVNULL, check=True)
    print("Verified read-only", source, "at", target)


def storage():
    if DATA.resolve() != DATA:
        sys.exit(f"Unexpected symlink in {DATA}")
    for directory in [DATA]+[DATA/name for name in
                              ("inbox","finished","state","work","models","auth","secrets")]:
        if directory.is_symlink():
            sys.exit(f"Unexpected symlink at {directory}")
        if not directory.exists():
            directory.mkdir(mode=0o700)
            os.chown(directory, UID, GID)
        if not directory.is_dir():
            sys.exit(f"Expected a directory at {directory}")
        # A root-owned parent is fine. Bind-mounted subfolders must be usable by the app.
        if directory != DATA and directory.stat().st_uid != UID:
            sys.exit(f"Existing directory must be owned by UID {UID}: {directory}")
    password = DATA/"auth/password"
    if not password.exists():
        with password.open("x") as f:
            os.fchmod(f.fileno(), 0o600)
            f.write(secrets.token_hex(24)+"\n")
            os.fchown(f.fileno(), UID, GID)
    private_file(password, UID)
    if len(password.read_bytes().strip()) < 16:
        sys.exit(f"Check the existing dashboard password file at {password}")
    if password.read_bytes().startswith(b"$afterframe$"):
        print("Dashboard user admin. Use your saved password.")
    else:
        print("Dashboard user admin. Read privately with sudo cat", password)


def main():
    if os.geteuid():
        sys.exit("Run sudo python3 setup.py on the Linux Docker host.")
    if not shutil.which("mount.cifs"):
        sys.exit("Install cifs-utils with apt before running setup.")
    os.umask(0o077)
    current = FSTAB.read_text()
    shares = libraries()
    pending = entries(current, shares)
    credentials()
    os.umask(0o022)  # Mount parents must be traversable by the app account.
    for source, target in shares.items():
        mount_share(source, target)
    os.umask(0o077)
    if pending:
        if current != FSTAB.read_text():
            sys.exit("fstab changed during setup. Run setup again.")
        with FSTAB.open("a") as f:
            f.write("\n# Afterframe Solo read-only SMB libraries\n"+"\n".join(pending)+"\n")
        if Path("/run/systemd/system").is_dir():
            subprocess.run(["systemctl", "daemon-reload"], check=True)
    storage()


if __name__ == "__main__":
    try:
        main()
    except (OSError,subprocess.CalledProcessError) as error:
        sys.exit(str(error))
