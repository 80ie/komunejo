import errno
import hashlib
import json
import os
import sys
import threading
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from contextlib import contextmanager
from dataclasses import asdict

import requests

from .discovery import discover
from .local import atomic_text, user_dir
from .network import Cancelled, Network, Temporary

if sys.platform == "win32":
    import msvcrt
else:
    import fcntl


@contextmanager
def run_lock():
    state = user_dir(state=True)
    state.mkdir(parents=True, exist_ok=True)
    with (state / "running.lock").open("a+b") as stream:
        try:
            if sys.platform == "win32":
                stream.seek(0)
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            if exc.errno not in (errno.EACCES, errno.EAGAIN):
                raise
            raise ValueError(
                "Komunejo is already running a job. Wait or stop it before starting another."
            ) from None
        try:
            yield
        finally:
            if sys.platform == "win32":
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)


def digest(path, net):
    h = hashlib.sha1()
    with path.open("rb") as stream:
        while buf := stream.read(1024 * 1024):
            net.wait()
            h.update(buf)
    return h


def transfer(net, image, part):
    offset = part.stat().st_size if part.exists() else 0
    if offset > image.size:
        offset = 0
    sha = digest(part, net) if offset else hashlib.sha1()
    if offset < image.size:
        headers = {"Accept-Encoding": "identity"}
        if offset:
            headers["Range"] = f"bytes={offset}-"
        with net.get(image.url, headers=headers, stream=True) as response:
            if response.status_code == 416 and offset:
                part.unlink()
                raise Temporary("Server rejected partial download")
            response.raise_for_status()
            if response.status_code == 200:
                offset = 0
                sha = hashlib.sha1()
            elif (
                response.status_code != 206
                or response.headers.get("Content-Range")
                != f"bytes {offset}-{image.size - 1}/{image.size}"
            ):
                raise ValueError("Invalid range response")
            total = offset
            with part.open("ab" if offset else "wb") as stream:
                for chunk in response.iter_content(32768):
                    net.throttle(len(chunk))
                    total += len(chunk)
                    if total > image.size:
                        raise ValueError("File changed size. Run the job again.")
                    stream.write(chunk)
                    sha.update(chunk)
                stream.flush()
                os.fsync(stream.fileno())
    if part.stat().st_size != image.size:
        raise Temporary("Incomplete response")
    if sha.hexdigest() != image.sha1:
        part.unlink()
        raise Temporary("SHA-1 mismatch")


def download(net, image, cache):
    opt = net.opt
    dest = opt.out / image.name
    key = hashlib.sha256(image.name.encode()).hexdigest()[:20] + "-" + image.sha1
    part = cache / (key + ".part")
    if dest.is_symlink() or part.is_symlink():
        raise ValueError("Refusing to write through a symbolic link")
    exists = dest.exists()
    if exists and dest.stat().st_size == image.size and digest(dest, net).hexdigest() == image.sha1:
        result = "verified"
    else:
        if exists and not opt.overwrite:
            raise ValueError("Existing file differs. Choose another folder or use --overwrite.")
        net.retry(lambda: transfer(net, image, part), image.name)
        net.wait()
        if opt.overwrite:
            part.replace(dest)
        elif sys.platform == "win32":
            part.rename(dest)
        else:
            os.link(part, dest)
            part.unlink()
        result = "downloaded"
    if opt.metadata:
        folder = cache / "metadata"
        if folder.is_symlink():
            raise ValueError("Invalid metadata directory")
        folder.mkdir(exist_ok=True)
        with atomic_text(folder / (image.name + ".json")) as stream:
            json.dump(asdict(image), stream, ensure_ascii=False, indent=2)
    return result


def run(sources, opt, callback, stop=None):
    opt.validate()
    if not sources:
        raise ValueError("Enter a category, page or file.")
    stop = stop or threading.Event()
    start = time.monotonic()
    stats = dict(found=0, downloaded=0, verified=0, failed=0, size=0)
    lock = threading.Lock()

    def emit(event, **data):
        with lock:
            if event in stats:
                stats[event] += 1
            if event == "found":
                stats["size"] += data["size"]
            callback(dict(event=event, **data))

    net = Network(opt, stop, emit)

    def worker(image):
        try:
            net.wait()
            emit("downloading", name=image.name)
            result = download(net, image, cache)
            emit(result, name=image.name)
        except Cancelled:
            return
        except (OSError, requests.RequestException, Temporary, ValueError) as exc:
            emit("failed", name=image.name, detail=str(exc))

    with run_lock():
        if not opt.dry_run:
            cache = opt.out / ".komunejo"
            legacy = opt.out / ".wikifetch"
            if not cache.exists() and legacy.is_dir():
                cache = legacy
            if cache.is_symlink():
                raise ValueError("Invalid download cache directory")
            cache.mkdir(parents=True, exist_ok=True)
        pool = ThreadPoolExecutor(max_workers=opt.jobs)
        pending = set()
        try:
            for image in discover(net, sources):
                emit("found", **asdict(image))
                if not opt.dry_run:
                    pending.add(pool.submit(worker, image))
                    while len(pending) >= opt.jobs * 3:
                        done, pending = wait(pending, timeout=0.2, return_when=FIRST_COMPLETED)
                        for future in done:
                            future.result()
                        net.wait()
            while pending:
                done, pending = wait(pending, timeout=0.2, return_when=FIRST_COMPLETED)
                for future in done:
                    future.result()
                net.wait()
        except Cancelled:
            stop.set()
        except BaseException:
            stop.set()
            raise
        finally:
            pool.shutdown(wait=True, cancel_futures=True)
            net.close()
    stats.update(
        bytes=net.transferred, seconds=round(time.monotonic() - start, 2), cancelled=stop.is_set()
    )
    emit("summary", **stats)
    return stats
