"""Install the gallery implementation without altering the book's authored content."""
from pathlib import Path
import shutil
import sys

project = Path(sys.argv[1])
resources = Path(__file__).resolve().parent
for name in ('SpreadGallery.jsx', 'gallery.css'):
    shutil.copyfile(resources / name, project / 'src' / name)
