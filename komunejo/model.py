import hashlib
import os
import re
from dataclasses import dataclass
from pathlib import Path
from sys import platform
from unicodedata import normalize
from urllib.parse import parse_qs, unquote, urlsplit

from .local import atomic_text, user_dir

COMMONS = "commons.wikimedia.org"
HOST = re.compile(
    r"(?:[a-z0-9-]+\.)*(?:wikimedia|wikipedia|wiktionary|wikibooks|wikinews|wikiquote|wikisource|wikiversity|wikivoyage|wikidata|mediawiki|wikifunctions)\.org"
)
WINDOWS_DEVICE = re.compile(r"CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|(?:COM|LPT)[1-9¹²³]")


def contact_default():
    if value := os.environ.get("KOMUNEJO_CONTACT") or os.environ.get("WIKIFETCH_CONTACT"):
        return value
    folder = user_dir()
    for base in (folder, folder.with_name("wikifetch")):
        try:
            return (base / "contact").read_text(encoding="utf-8").strip()
        except FileNotFoundError:
            continue
    return ""


def check_contact(value):
    if not value.isascii() or not re.fullmatch(
        r"(?:https?://[^/\s()]+(?:/[^\s()]*)?|[^\s@()]+@[^\s@()]+\.[^\s@()]+)", value
    ):
        raise ValueError(
            "Set a contact email or full public profile URL with --contact or the GUI Contact button."
        )


def save_contact(value):
    check_contact(value)
    folder = user_dir()
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "contact"
    if path.is_symlink():
        raise ValueError("Refusing to write through a symbolic link")
    with atomic_text(path) as stream:
        stream.write(value + "\n")


def safe_name(title):
    name = re.sub(r"[\x00-\x1f/\\\x7f]", "_", title).strip()
    if platform == "win32":
        name = re.sub(r'[<>:"|?*]', "_", name).rstrip(". ")
        if WINDOWS_DEVICE.fullmatch(name.partition(".")[0].rstrip().upper()):
            name = "_" + name
    if not name.strip(". ") or name.startswith("."):
        name = "_" + name
    if len(name.encode()) > 230:
        suffix = Path(name).suffix
        name = (
            name.encode()[:185].decode("utf8", "ignore")
            + "-"
            + hashlib.sha256(name.encode()).hexdigest()[:16]
            + suffix[:7]
        )
    return name.rstrip(". ") if platform == "win32" else name


def filename_key(name):
    if platform == "darwin":
        return normalize("NFC", name.casefold())
    if platform == "win32":
        return name.casefold()
    return name


@dataclass(frozen=True)
class Source:
    host: str
    kind: str
    title: str


def source(text, host=COMMONS, kind=None):
    text = text.strip()
    if text.startswith(("https://", "http://")):
        url = urlsplit(text)
        host = url.hostname or ""
        if url.path.startswith("/wiki/"):
            text = unquote(url.path[6:])
        elif url.path == "/w/index.php":
            text = parse_qs(url.query).get("title", [""])[0]
        else:
            raise ValueError(
                "Use the wiki page URL, e.g. https://commons.wikimedia.org/wiki/Category:Birds"
            )
    host = host.lower().replace(".m.", ".")
    if not HOST.fullmatch(host) or host == "upload.wikimedia.org":
        raise ValueError(f"Unsupported Wikimedia project: {host}")
    text = " ".join(text.replace("_", " ").split()).lstrip(":")
    prefix, sep, rest = text.partition(":")
    known = {"category": "category", "file": "file", "image": "file"}
    if sep and prefix.lower() in known and kind in (None, known[prefix.lower()]):
        kind = known[prefix.lower()]
        text = rest.strip()
    if not text or any(ch in text for ch in "|#[]{}<>\0"):
        raise ValueError(f"Invalid wiki title: {text!r}")
    if kind in ("category", "file"):
        text = text[0].upper() + text[1:]
        text = kind.title() + ":" + text
    return Source(host, kind or "page", text)


def read_list(path, host=COMMONS):
    import sys

    lines = (
        sys.stdin.read()
        if str(path) == "-"
        else Path(path).expanduser().read_text(encoding="utf-8-sig")
    )
    for line in lines.splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            yield source(
                line,
                host,
                None if line.startswith(("https://", "http://", "Category:")) else "file",
            )


@dataclass(frozen=True)
class Options:
    out: Path
    contact: str
    depth: int = 0
    limit: int = 0
    extensions: str = ""
    min_width: int = 0
    min_height: int = 0
    max_mb: float = 0
    jobs: int = 2
    mbps: float = 24
    retries: int = 4
    dry_run: bool = False
    overwrite: bool = False
    metadata: bool = False

    def validate(self):
        check_contact(self.contact)
        if (
            self.depth < -1
            or min(self.limit, self.min_width, self.min_height, self.retries) < 0
            or not 0 <= self.max_mb < float("inf")
        ):
            raise ValueError("Limits and retries must be non-negative.")
        if self.jobs not in (1, 2) or not 0.1 <= self.mbps <= 25:
            raise ValueError("Use 1 or 2 workers and 0.1 to 25 Mbps.")
        if self.extensions and not re.fullmatch(r"[\w., *]+", self.extensions):
            raise ValueError("Use comma-separated file extensions, e.g. jpg,png,webp.")


@dataclass(frozen=True)
class Image:
    name: str
    url: str
    page: str
    size: int
    width: int
    height: int
    sha1: str
    mime: str
    credits: dict | None = None

    def matches(self, opt):
        exts = {s.lstrip("*.").lower() for s in re.split("[, ]+", opt.extensions) if s}
        return (
            self.mime.startswith("image/")
            and (not exts or self.name.rsplit(".", 1)[-1].lower() in exts)
            and self.width >= opt.min_width
            and self.height >= opt.min_height
            and (not opt.max_mb or self.size <= opt.max_mb * 1_000_000)
        )


def human(n):
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1000 or unit == "TB":
            return f"{n:.0f} B" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1000
