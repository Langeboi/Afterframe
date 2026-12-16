"""Non-destructive, local resource check. The model weights are not loaded here."""
import os
import tempfile
from common import EXCHANGE, write, read
from controller import INBOX, OUT, STATE
from resources import configure, live

if __name__=="__main__":
    for directory in [EXCHANGE,OUT,STATE]:
        with tempfile.TemporaryDirectory(dir=directory) as tmp:
            from pathlib import Path
            f=Path(tmp)/"test"
            write(f, {"ok":True})
            assert read(f)["ok"]
    from media import roots
    for name,path in roots(INBOX).items():
        if path.is_symlink() or not path.is_dir() or not os.access(path, os.R_OK | os.X_OK):
            raise PermissionError(path)
        print("Readable",name,path)
    configure()
    print(live())
