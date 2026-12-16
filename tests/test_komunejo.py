import hashlib
import json
import os
import subprocess
import sys
import threading
from dataclasses import replace

import pytest
import requests

from komunejo import model
from komunejo.__main__ import main
from komunejo.discovery import batches, discover, parse_image
from komunejo.engine import run, run_lock
from komunejo.model import Options, read_list, safe_name, source
from komunejo.network import Network, retry_after

DATA = b"first chunk" + "🦦".encode() * 100
CONTACT = "https://example.com/user"


@pytest.fixture(autouse=True)
def isolate(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.delenv("KOMUNEJO_CONTACT", raising=False)
    monkeypatch.delenv("WIKIFETCH_CONTACT", raising=False)

    def offline(*args, **kwargs):
        raise AssertionError("Unexpected network request")

    monkeypatch.setattr(requests.Session, "get", offline)


@pytest.fixture
def opt(tmp_path):
    return Options(tmp_path / "images", CONTACT, retries=0)


def page(name="Photo.jpg", mime="image/jpeg"):
    return {
        "ns": 6,
        "title": "File:" + name,
        "imageinfo": [
            {
                "url": "https://upload.wikimedia.org/test/" + name,
                "descriptionurl": "https://commons.wikimedia.org/wiki/File:" + name,
                "size": len(DATA),
                "width": 3840,
                "height": 2160,
                "sha1": hashlib.sha1(DATA).hexdigest(),
                "mime": mime,
                "extmetadata": {"LicenseShortName": {"value": "CC0"}},
            }
        ],
    }


class Response:
    def __init__(self, data, status=200, headers=None):
        self.data, self.status_code, self.headers = data, status, headers or {}
        self.is_redirect = False

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def iter_content(self, size):
        for chunk in self.data:
            if isinstance(chunk, Exception):
                raise chunk
            yield chunk

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError()

    def close(self):
        pass

    def json(self):
        return self.data


def test_input(tmp_path):
    assert source("https://commons.wikimedia.org/wiki/Category%3ASea_otters#section") == source(
        "sea otters", kind="category"
    )
    assert (
        source("https://en.m.wikipedia.org/w/index.php?title=Sea_otter").host == "en.wikipedia.org"
    )
    assert source("Image:example.jpg").title == "File:Example.jpg"
    with pytest.raises(ValueError):
        source("https://example.org/wiki/File:Otter.png")
    path = tmp_path / "files.txt"
    path.write_text("# ignored\nexample.jpg\nFile:Sample.png\nhttps://en.wikipedia.org/wiki/Cats\n")
    assert [s.kind for s in read_list(path)] == ["file", "file", "page"]
    assert "/" not in safe_name("../../bad")
    assert len(safe_name("海" * 200 + ".png").encode()) <= 230
    assert [len(b) for b in batches(["File:x"] * 101)] == [50, 50, 1]


def test_windows_filenames(monkeypatch):
    monkeypatch.setattr(model, "platform", "win32")
    assert safe_name('C:Photo*?"|<>.jpg') == "C_Photo______.jpg"
    assert safe_name("NUL .txt") == "_NUL .txt"
    assert safe_name("COM¹.jpg") == "_COM¹.jpg"
    assert safe_name("Photo.jpg. ") == "Photo.jpg"


@pytest.mark.parametrize(
    "platform,names",
    [("win32", ("Photo.jpg", "photo.jpg")), ("darwin", ("CAFÉ.jpg", "Cafe\u0301.jpg"))],
)
def test_filename_collision(monkeypatch, opt, platform, names):
    monkeypatch.setattr(model, "platform", platform)
    first, second = map(page, names)
    second["imageinfo"][0]["sha1"] = "b" * 40
    monkeypatch.setattr(Network, "query", lambda *args: {"query": {"pages": [first, second]}})
    result = run([source("Category:Photos")], replace(opt, dry_run=True), lambda e: None)
    assert result["found"] == result["failed"] == 1


@pytest.mark.parametrize("depth,expected", [(0, ["A"]), (1, ["A", "B"]), (-1, ["A", "B", "C"])])
def test_category_cycle(monkeypatch, opt, depth, expected):
    order = []

    def query(self, host, p):
        cat = p["gcmtitle"][-1]
        order.append(cat)
        more = (
            []
            if p["gcmtype"] == "file"
            else [{"ns": 14, "title": "Category:" + {"A": "B", "B": "C", "C": "A"}[cat]}]
        )
        return {"query": {"pages": [page(), page(cat + ".jpg"), page("x.ogg", "audio/ogg"), *more]}}

    monkeypatch.setattr(Network, "query", query)
    events = []
    result = run([source("Category:A")], replace(opt, depth=depth, dry_run=True), events.append)
    assert order == expected
    assert result["found"] == len(expected) + 1
    assert not opt.out.exists()


def test_continuation_and_filters(opt, monkeypatch):
    def query(self, host, p):
        if "gimcontinue" not in p:
            return {
                "continue": {"gimcontinue": "B", "continue": "gimcontinue||"},
                "query": {"pages": [page("A.png")]},
            }
        return {"continue": {"iistart": "old"}, "query": {"pages": [page(), page("B.jpg")]}}

    monkeypatch.setattr(Network, "query", query)
    net = Network(
        replace(opt, extensions=".JPG", limit=1), threading.Event(), lambda *a, **kw: None
    )
    assert [i.name for i in discover(net, [source("Page")])] == ["Photo.jpg"]
    assert not parse_image(page()).matches(replace(opt, min_height=5000))
    assert not parse_image(page()).matches(replace(opt, max_mb=0.0001))


@pytest.fixture
def job(monkeypatch, opt):
    monkeypatch.setattr(Network, "query", lambda *args: {"query": {"pages": [page()]}})

    def invoke(options=opt):
        return run([source("File:Photo.jpg")], options, lambda e: None)

    return invoke


@pytest.mark.parametrize(
    "ranges,cache", [(True, ".komunejo"), (False, ".komunejo"), (True, ".wikifetch")]
)
def test_interrupted_and_resume(job, opt, monkeypatch, ranges, cache):
    def interrupted(*args, **kw):
        return Response([DATA[:10], requests.ConnectionError("disconnected")])

    monkeypatch.setattr(Network, "get", interrupted)
    assert job()["failed"] == 1
    target = opt.out / "Photo.jpg"
    assert not target.exists()
    if cache == ".wikifetch":
        (opt.out / ".komunejo").rename(opt.out / cache)
    assert next((opt.out / cache).glob("*.part")).read_bytes() == DATA[:10]

    def resumed(self, url, headers, stream):
        assert headers["Range"] == "bytes=10-"
        if ranges:
            return Response(
                [DATA[10:]], 206, {"Content-Range": f"bytes 10-{len(DATA) - 1}/{len(DATA)}"}
            )
        return Response([DATA])

    monkeypatch.setattr(Network, "get", resumed)
    assert job()["downloaded"] == 1
    assert target.read_bytes() == DATA
    assert job(replace(opt, metadata=True))["verified"] == 1
    metadata = opt.out / cache / "metadata/Photo.jpg.json"
    assert json.loads(metadata.read_text(encoding="utf-8"))["credits"]["LicenseShortName"] == "CC0"


def test_conflict_and_checksum(job, opt, monkeypatch):
    opt.out.mkdir()
    dest = opt.out / "Photo.jpg"
    dest.write_bytes(b"x" * len(DATA))
    assert job()["failed"] == 1
    overwrite = replace(opt, overwrite=True)
    monkeypatch.setattr(Network, "get", lambda *a, **kw: Response([b"?" * len(DATA)]))
    assert job(overwrite)["failed"] == 1
    assert dest.read_bytes() == b"x" * len(DATA)
    monkeypatch.setattr(Network, "get", lambda *a, **kw: Response([DATA]))
    assert job(overwrite)["downloaded"] == 1
    assert dest.read_bytes() == DATA


def test_destination_created_during_download(job, opt, monkeypatch):
    dest = opt.out / "Photo.jpg"

    def fetch(*args, **kwargs):
        dest.write_bytes(b"Existing file")
        return Response([DATA])

    monkeypatch.setattr(Network, "get", fetch)
    assert job()["failed"] == 1
    assert dest.read_bytes() == b"Existing file"
    assert next((opt.out / ".komunejo").glob("*.part")).read_bytes() == DATA


def test_retry_after_maxlag_and_agent(opt, monkeypatch):
    responses = iter(
        [
            Response(None, 429, {"Retry-After": "12"}),
            Response({"error": {"code": "maxlag", "info": "busy"}}),
            Response({"query": {}}),
        ]
    )

    def fetch(self, *args, **kwargs):
        assert CONTACT in self.headers["User-Agent"]
        return next(responses)

    monkeypatch.setattr(requests.Session, "get", fetch)
    now = [100]
    monkeypatch.setattr("komunejo.network.time.monotonic", lambda: now[0])
    events = []
    net = Network(
        replace(opt, retries=2), threading.Event(), lambda kind, **data: events.append(kind)
    )
    net.wait = lambda delay=0: now.__setitem__(0, now[0] + max(0, delay))
    assert net.query("commons.wikimedia.org", {}) == {"query": {}}
    assert now[0] >= 122 and events == ["retry", "retry"]
    assert retry_after("Sun, 06 Nov 1994 08:49:37 GMT") == 0


def test_stop_and_lock(opt):
    stop = threading.Event()
    stop.set()
    assert run([source("Category:Foo")], opt, lambda e: None, stop)["cancelled"]
    with run_lock(), pytest.raises(ValueError, match="already running"):
        run([source("Category:Foo")], opt, lambda e: None)


def test_lock_between_processes():
    command = [
        sys.executable,
        "-c",
        "from komunejo.engine import run_lock\nwith run_lock(): pass",
    ]
    with run_lock():
        result = subprocess.run(command, capture_output=True, text=True, timeout=10)
        assert result.returncode != 0
        assert "Komunejo is already running a job" in result.stderr
    subprocess.run(command, check=True, timeout=10)


def test_cli_config_and_json(monkeypatch, capsys, opt, job):
    monkeypatch.setattr("sys.argv", ["komunejo", "--contact", CONTACT, "--save-contact"])
    assert main() == 0
    assert model.contact_default() == CONTACT
    monkeypatch.setattr(
        "sys.argv", ["komunejo", "--dry-run", "Category:X", "-o", str(opt.out), "--json"]
    )
    assert main() == 0
    events = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert [e["event"] for e in events] == ["scan", "found", "summary"]
    assert not opt.out.exists()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows console encoding")
def test_windows_cli_redirects_utf8(monkeypatch):
    monkeypatch.delenv("PYTHONIOENCODING", raising=False)
    env = {**os.environ, "PYTHONUTF8": "0"}
    result = subprocess.run(
        [sys.executable, "-m", "komunejo", "--contact", CONTACT, "海|"],
        capture_output=True,
        env=env,
        timeout=10,
    )
    assert result.returncode == 2
    assert "Invalid wiki title: '海|'" in result.stderr.decode("utf-8")


def test_gui(opt, job, monkeypatch, tmp_path):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PyQt6")
    from PyQt6.QtCore import QEventLoop, QSettings, QTimer

    from komunejo import gui

    settings = tmp_path / "gui.ini"
    monkeypatch.setattr(
        gui, "QSettings", lambda *_: QSettings(str(settings), QSettings.Format.IniFormat)
    )
    app = gui.create_app()
    win = gui.Window([source("File:Photo.jpg")], opt.out, CONTACT)
    win.show()
    app.processEvents()
    assert not win.options.isVisible()
    height = win.input.height()
    win.input.appendPlainText("File:Another.jpg")
    assert win.input.height() > height
    win.input.setPlainText("File:Photo.jpg")
    win.advanced.click()
    assert win.options.isVisible()
    win.recursive.setChecked(True)
    win.depth.setValue(2)
    win.advanced.click()
    assert not win.options.isVisible() and "Depth 2" in win.active_options.text()
    monkeypatch.setattr(Network, "get", lambda *a, **kw: Response([DATA]))
    for btn, state in [
        (win.preview, "Matched"),
        (win.download, "Downloaded"),
        (win.download, "Verified"),
    ]:
        loop = QEventLoop()
        btn.click()
        win.job.finished.connect(loop.quit)
        QTimer.singleShot(3000, loop.quit)
        loop.exec()
        app.processEvents()
        assert win.table.item(0, 3).text() == state
        assert win.job.opt.depth == 2 and not win.progress.isVisible()
    win.close()
    restored = gui.Window(contact=CONTACT)
    assert restored.depth.value() == 2 and restored.recursive.isChecked()
    assert restored.input.toPlainText() == "File:Photo.jpg"
    assert restored.options.isHidden()
    restored.close()


def test_one_api_call_for_50_images(monkeypatch, opt):
    calls = []

    def query(self, host, params):
        calls.append(params)
        return {"query": {"pages": [page(title[5:]) for title in params["titles"].split("|")]}}

    monkeypatch.setattr(Network, "query", query)
    files = [source(f"File:{n}.jpg") for n in range(50)]
    stats = run(files, replace(opt, dry_run=True), lambda event: None)
    assert stats["found"] == 50
    assert len(calls) == 1 and "sha1" in calls[0]["iiprop"]


def test_concurrent_transfers(monkeypatch, opt):
    barrier = threading.Barrier(2, timeout=2)

    def fetch(*args, **kwargs):
        barrier.wait()
        return Response([DATA])

    monkeypatch.setattr(
        Network, "query", lambda *args: {"query": {"pages": [page("A.jpg"), page("B.jpg")]}}
    )
    monkeypatch.setattr(Network, "get", fetch)
    assert run([source("Category:Photos")], opt, lambda e: None)["downloaded"] == 2


def test_shared_speed_budget(monkeypatch, opt):
    net = Network(opt, threading.Event(), lambda *args, **kw: None)
    monkeypatch.setattr("komunejo.network.time.monotonic", lambda: 100)
    delays = []
    net.wait = delays.append
    net.throttle(1_500_000)
    net.throttle(1_500_000)
    assert delays == [0.5, 1.0]


def test_contact_and_bandwidth_validation(opt):
    for bad in [
        replace(opt, contact=""),
        replace(opt, contact="x@x.org\nwho"),
        replace(opt, jobs=3),
        replace(opt, mbps=26),
    ]:
        with pytest.raises(ValueError):
            bad.validate()
