"""Small results server. Unlike http.server it answers range requests, so videos can be skipped through."""
import re, sys
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from functools import partial


class Handler(SimpleHTTPRequestHandler):
    left = None

    def send_head(self):
        self.left = None
        wanted = re.fullmatch(r"bytes=(\d+)-(\d*)", self.headers.get("Range", ""))
        path = self.translate_path(self.path)
        if not wanted or not path.endswith((".mp4", ".m4a")):
            return super().send_head()
        try:
            f = open(path, "rb")
        except OSError:
            return self.send_error(404)
        size = f.seek(0, 2)
        start = int(wanted[1])
        end = min(int(wanted[2] or size - 1), size - 1)
        if start > end:
            f.close()
            self.send_response(416)
            self.send_header("Content-Range", f"bytes */{size}")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return None
        f.seek(start)
        self.left = end - start + 1
        self.send_response(206)
        self.send_header("Content-Type", "video/mp4" if path.endswith(".mp4") else "audio/mp4")
        self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.send_header("Content-Length", str(self.left))
        self.end_headers()
        return f

    def end_headers(self):
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Cache-Control", "no-cache")
        super().end_headers()

    def copyfile(self, source, target):
        if self.left is None:
            return super().copyfile(source, target)
        while self.left and (block := source.read(min(65536, self.left))):
            target.write(block)
            self.left -= len(block)

    def log_message(self, *_):
        pass


ThreadingHTTPServer(("", int(sys.argv[2])), partial(Handler, directory=sys.argv[1])).serve_forever()
