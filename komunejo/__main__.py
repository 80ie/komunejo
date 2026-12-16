import argparse
import io
import json
import os
import signal
import sys
import threading
import time
from pathlib import Path

from . import __version__
from .engine import run
from .model import (
    COMMONS,
    Options,
    contact_default,
    human,
    read_list,
    safe_name,
    save_contact,
    source,
)


def parser():
    p = argparse.ArgumentParser(
        prog="komunejo",
        description="Download original Wikimedia images and verify their SHA-1 checksums.",
        epilog="""Examples:
  komunejo Category:Birds --depth 1 --limit 30 --dry-run
  komunejo -c 'Maps of Vancouver' -r --ext jpg,png -o maps
  komunejo https://en.wikipedia.org/wiki/Sea_otter File:Example.jpg
  komunejo --list titles.txt --metadata --json > events.jsonl
  komunejo --gui""",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("--version", action="version", version=f"Komunejo {__version__}")
    p.add_argument(
        "--gui",
        action="store_true",
        help="open sources and output folder in Qt6 (uses GUI settings)",
    )
    group = p.add_argument_group("sources (repeat or combine)")
    group.add_argument(
        "sources",
        nargs="*",
        metavar="SOURCE",
        help="wiki URL, Category:title, File:name, or page title",
    )
    group.add_argument("-c", "--category", action="append", default=[], help="category name")
    group.add_argument("-p", "--page", action="append", default=[], help="images used on a page")
    group.add_argument(
        "--image", action="append", default=[], help="single filename, with or without File:"
    )
    group.add_argument(
        "-f",
        "--list",
        "--file",
        action="append",
        default=[],
        help="UTF-8 list of filenames or wiki URLs, one per line (- for stdin)",
    )
    group.add_argument(
        "-d",
        "--domain",
        default=COMMONS,
        help="project for bare titles (default commons.wikimedia.org)",
    )
    group = p.add_argument_group("selection")
    depth = group.add_mutually_exclusive_group()
    depth.add_argument(
        "-r", "--recursive", action="store_true", help="follow all subcategories, avoiding cycles"
    )
    depth.add_argument(
        "--depth", type=int, default=0, help="subcategory levels (default 0, direct files only)"
    )
    group.add_argument(
        "-l",
        "--limit",
        type=int,
        default=0,
        help="maximum unique matching images (default unlimited)",
    )
    group.add_argument("--ext", default="", help="comma-separated extensions, e.g. jpg,jpeg,png")
    group.add_argument("--min-width", type=int, default=0, metavar="PX")
    group.add_argument("--min-height", type=int, default=0, metavar="PX")
    group.add_argument(
        "--max-mb", type=float, default=0, help="maximum file size in decimal MB (0 for unlimited)"
    )
    group = p.add_argument_group("downloads")
    group.add_argument(
        "-o",
        "--output",
        "--outfolder",
        type=Path,
        help="destination (default ./<title> for a page or category, otherwise ./Wikimedia)",
    )
    group.add_argument(
        "-j",
        "--jobs",
        type=int,
        choices=[1, 2],
        default=2,
        help="parallel media transfers (default 2)",
    )
    group.add_argument(
        "--mbps", type=float, default=24, help="combined speed limit, 0.1–25 Mbps (default 24)"
    )
    group.add_argument("--retries", type=int, default=4, help="retries per request (default 4)")
    group.add_argument(
        "--overwrite",
        action="store_true",
        help="replace different local files only after verifying the new copy",
    )
    group.add_argument(
        "-m",
        "--metadata",
        action="store_true",
        help="save credit and license JSON under .komunejo/metadata/",
    )
    group.add_argument(
        "-n",
        "--dry-run",
        action="store_true",
        help="list matching images without writing downloads",
    )
    group.add_argument(
        "--contact",
        default=contact_default(),
        help="public email or profile URL for Wikimedia (or KOMUNEJO_CONTACT)",
    )
    group.add_argument(
        "--save-contact", action="store_true", help="remember --contact for both CLI and GUI"
    )
    output = p.add_mutually_exclusive_group()
    output.add_argument(
        "--json", action="store_true", help="stream newline-delimited JSON events to stdout"
    )
    output.add_argument(
        "-q", "--quiet", action="store_true", help="only show errors and dry-run results"
    )
    return p


def report(event, quiet=False):
    kind = event["event"]
    name = event.get("name", "")
    if kind == "failed":
        print(f"Error · {name} · {event['detail']}", file=sys.stderr)
    elif kind == "found":
        print(
            f"{name}\t{event['width']}×{event['height']}\t{human(event['size'])}\t{event['url']}",
            flush=True,
        )
    elif not quiet:
        if kind == "summary":
            label = "Stopped" if event["cancelled"] else "Finished"
            print(
                f"{label} · {event['found']} matched ({human(event['size'])}), "
                f"{event['downloaded']} downloaded, {event['verified']} already verified, "
                f"{event['failed']} failed · {human(event['bytes'])} received in {event['seconds']}s",
                file=sys.stderr,
            )
        elif kind in ("scan", "retry", "downloaded", "verified"):
            print(
                f"{kind.capitalize()} · {name} {event.get('detail', '')}".rstrip(), file=sys.stderr
            )


def main():
    if sys.platform == "win32" and "PYTHONIOENCODING" not in os.environ:
        for stream in (sys.stdin, sys.stdout, sys.stderr):
            if isinstance(stream, io.TextIOWrapper):
                stream.reconfigure(encoding="utf-8", errors=stream.errors)
    p = parser()
    args = p.parse_intermixed_args()
    try:
        if args.save_contact:
            save_contact(args.contact)
        sources = [source(s, args.domain) for s in args.sources]
        for kind, items in [("category", args.category), ("page", args.page), ("file", args.image)]:
            sources.extend(source(s, args.domain, kind) for s in items)
        for path in args.list:
            sources.extend(read_list(path, args.domain))
        if args.gui:
            from .gui import launch

            return launch(sources, args.output, args.contact)
        if not sources:
            if args.save_contact:
                return 0
            p.error("provide a source or use --gui")
        if not args.contact and sys.stdin.isatty() and not args.json and not args.quiet:
            print(
                "Wikimedia requests a contact in the User-Agent. Saved locally for the GUI and CLI.",
                file=sys.stderr,
            )
            print("Public profile URL or email: ", end="", flush=True, file=sys.stderr)
            args.contact = sys.stdin.readline().strip()
            save_contact(args.contact)
        folder = (
            safe_name(sources[0].title.split(":", 1)[-1])
            if len(sources) == 1 and sources[0].kind != "file"
            else "Wikimedia"
        )
        out = (args.output or Path(folder)).expanduser()
        if args.depth < 0:
            p.error("use --recursive for unlimited depth")
        opt = Options(
            out=out,
            contact=args.contact,
            depth=-1 if args.recursive else args.depth,
            limit=args.limit,
            extensions=args.ext,
            min_width=args.min_width,
            min_height=args.min_height,
            max_mb=args.max_mb,
            jobs=args.jobs,
            mbps=args.mbps,
            retries=args.retries,
            dry_run=args.dry_run,
            overwrite=args.overwrite,
            metadata=args.metadata,
        )

        interactive = sys.stderr.isatty() and not (args.json or args.quiet or args.dry_run)
        started = time.monotonic()
        showing_progress = False

        def callback(event):
            nonlocal showing_progress
            if interactive and event["event"] == "traffic":
                elapsed = max(0.1, time.monotonic() - started)
                amount = event["bytes"]
                print(
                    f"\r{human(amount)} received · {human(amount / elapsed)}/s average",
                    end="",
                    file=sys.stderr,
                    flush=True,
                )
                showing_progress = True
                return
            if showing_progress and event["event"] not in ("downloading", "found"):
                print("\r\033[K", end="", file=sys.stderr)
                showing_progress = False
            if args.json:
                print(json.dumps(event, ensure_ascii=False), flush=True)
            elif args.dry_run or event["event"] != "found":
                report(event, args.quiet)

        stop = threading.Event()
        signal.signal(signal.SIGINT, lambda *_: stop.set())
        signal.signal(signal.SIGTERM, lambda *_: stop.set())
        stats = run(sources, opt, callback, stop)
        return 130 if stats["cancelled"] else int(bool(stats["failed"]))
    except (OSError, ValueError) as exc:
        p.error(str(exc))


if __name__ == "__main__":
    sys.exit(main())
