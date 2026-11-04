"""Local lesson preview, including byte-range delivery for the film."""
import argparse
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import re

class LessonHandler(SimpleHTTPRequestHandler):
    def send_head(self):
        self.bytes_left = None
        path = Path(self.translate_path(self.path))
        if not path.is_file():
            return super().send_head()
        size = path.stat().st_size
        start, end = 0, size - 1
        requested = self.headers.get('Range')
        if requested:
            match = re.fullmatch(r'bytes=(\d*)-(\d*)', requested.strip())
            if not match or not any(match.groups()):
                self.send_error(416); return None
            a, b = match.groups()
            if a:
                start = int(a); end = min(int(b), end) if b else end
            else:
                start = max(0, size - int(b))
            if start > end or start >= size:
                self.send_response(416)
                self.send_header('Content-Range', f'bytes */{size}')
                self.end_headers(); return None
        stream = path.open('rb'); stream.seek(start)
        self.bytes_left = end - start + 1
        self.send_response(206 if requested else 200)
        self.send_header('Content-Type', self.guess_type(str(path)))
        self.send_header('Accept-Ranges', 'bytes')
        self.send_header('Content-Length', str(self.bytes_left))
        if requested:
            self.send_header('Content-Range', f'bytes {start}-{end}/{size}')
        self.end_headers()
        return stream

    def copyfile(self, source, outputfile):
        if self.bytes_left is None:
            return super().copyfile(source, outputfile)
        while self.bytes_left > 0:
            chunk = source.read(min(65536, self.bytes_left))
            if not chunk: break
            outputfile.write(chunk)
            self.bytes_left -= len(chunk)

if __name__ == '__main__':
    args = argparse.ArgumentParser()
    args.add_argument('--port', type=int, default=8000)
    args.add_argument('--bind', default='0.0.0.0')
    options = args.parse_args()
    ThreadingHTTPServer((options.bind, options.port), LessonHandler).serve_forever()
