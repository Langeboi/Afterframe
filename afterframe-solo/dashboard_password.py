"""Solo dashboard credentials. A generated first-login secret is replaced on demand."""
import base64
import binascii
import getpass
import hashlib
import hmac
import os
from pathlib import Path
import secrets
import sys
import tempfile
import threading

PREFIX = b"$afterframe$scrypt$v1$"
PASSWORD = Path(os.getenv("DASHBOARD_PASSWORD_FILE", "/auth/password"))
_lock = threading.Lock()
_key = secrets.token_bytes(32)
_cached = None


class Invalid(ValueError):
    pass


def read_password(path):
    if path.is_symlink() or not path.is_file():
        raise OSError("Check the dashboard password file.")
    value = path.read_bytes().strip()
    if len(value) < 16:
        raise OSError("Check the dashboard password file.")
    return value


def derive(value, salt):
    return hashlib.scrypt(value, salt=salt, n=2**15, r=8, p=3, dklen=32, maxmem=64*1024**2)


def matches(stored, value):
    if not stored.startswith(b"$afterframe$"):
        return hmac.compare_digest(stored, value)
    if not stored.startswith(PREFIX):
        return False
    try:
        record = base64.b64decode(stored[len(PREFIX):], validate=True)
    except binascii.Error:
        return False
    return len(record)==48 and hmac.compare_digest(derive(value, record[:16]), record[16:])


def authenticate(path, header):
    global _cached
    scheme, _, encoded = header.partition(" ")
    try:
        credentials = base64.b64decode(encoded, validate=True) if scheme.lower()=="basic" else b""
    except (ValueError, binascii.Error):
        credentials = b""
    # Cache only a keyed fingerprint of one verified login. A file change
    # invalidates it on the next request, including changes made by the CLI.
    with _lock:
        stored = read_password(path)
        if not credentials.startswith(b"admin:"):
            return False
        tag = hmac.digest(_key, stored + b"\0" + credentials, "sha256")
        if _cached and hmac.compare_digest(_cached, tag):
            return True
        if not matches(stored, credentials[6:]):
            return False
        _cached = tag
        return True


def change(path, new, confirm, *, current=None, reset=False):
    if not isinstance(new,str) or not 16 <= len(new) <= 128 or not new.isprintable() or new != new.strip():
        raise Invalid("Use 16 to 128 printable characters with no spaces at either end.")
    if new != confirm:
        raise Invalid("The new passwords do not match.")
    with _lock:
        if path.is_symlink():
            raise OSError("Check the password file.")
        if not reset:
            if not isinstance(current,str) or not matches(read_password(path), current.encode("utf-8")):
                raise Invalid("The current password is incorrect.")
            if new == current:
                raise Invalid("Choose a different password.")
        salt = secrets.token_bytes(16)
        record = PREFIX + base64.b64encode(salt + derive(new.encode("utf-8"), salt))
        # Never truncate the active credential on a failed write.
        temp = tempfile.NamedTemporaryFile(dir=path.parent, delete=False)
        try:
            with temp:
                temp.write(record + b"\n")
                temp.flush()
                os.fsync(temp.fileno())
            os.replace(temp.name, path)
        finally:
            Path(temp.name).unlink(missing_ok=True)


def main():
    if not sys.stdin.isatty():
        sys.exit("Run this command from an interactive terminal.")
    try:
        new = getpass.getpass("New admin password (16–128 characters): ")
        change(PASSWORD, new, getpass.getpass("Repeat new password: "), reset=True)
    except Invalid as exc:
        sys.exit(str(exc))
    except OSError:
        sys.exit("Cannot save the password. Check the dashboard auth folder and its permissions.")
    print("Password changed. Sign in again as admin.")


if __name__ == "__main__":
    main()
