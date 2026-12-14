# WikiFetch

Download original images from Wikimedia Commons, Wikipedia and other Wikimedia projects on Linux. The Qt6 desktop app and CLI share one downloader. Both can follow subcategories, resume partial files and check the SHA-1 provided by Wikimedia.

![Qt6 preview of the images used by the Sea otter article](docs/preview.png)

The GUI follows the active Qt platform theme for widgets, fonts, colors and icons. The layout follows the QNX Photon Find window. WikiFetch remembers your window size and opens with **Advanced** collapsed.

## Start here

Open **WikiFetch** from the application menu or run `wikifetch-gui`. Paste a wiki URL, `Category:Birds`, `File:Example.jpg`, or a page title. Add more sources on separate lines or import a list with the button next to **Source**. Choose a destination under **Path**. Expand **Advanced** for recursion, filters, transfer limits and credits. Use **Preview** to check names, sizes and dimensions without downloading images. Double-click a result to open its description page or read the error. **Download** queries the current selection again and saves all matches to the chosen folder.

On first use, enter a public profile URL or email for Wikimedia's [User-Agent policy](https://foundation.wikimedia.org/wiki/Policy:Wikimedia_Foundation_User-Agent_Policy). A wiki user page where you can be reached works. Both interfaces send the contact in request headers and share a local file at `~/.config/wikifetch/contact` (under `XDG_CONFIG_HOME` if set). The **Contact** button under **Advanced** changes it. The GUI also remembers the last sources, folder and settings, except permission to overwrite.

The interactive CLI prompts on first use. For unattended use, set `WIKIFETCH_CONTACT` or pass `--contact`. To save it permanently, substitute your own profile in this example.

```sh
wikifetch --contact 'https://commons.wikimedia.org/wiki/User:YOUR_NAME' --save-contact
```

## CLI examples

Preview up to 30 images in a category and its immediate children.

```sh
wikifetch Category:Birds --depth 1 --limit 30 --dry-run
```

Download JPEGs from a category and its descendants with credits.

```sh
wikifetch -c 'Maps of Vancouver' -r --limit 100 --ext jpg,jpeg --metadata -o maps
```

Collect images used on an article, including images from templates. An article can include icons, logos and other incidental graphics. Filter by dimensions to reduce those.

```sh
wikifetch https://en.wikipedia.org/wiki/Sea_otter --min-width 1200 -o otters
wikifetch -d en.wikipedia.org -p 'Sea otter' --min-height 800 -o otters
```

Combine individual files, wiki URLs and lists. Lists accept plain filenames, `File:` or `Category:` titles and wiki URLs, one per line. Blank lines and lines starting with `#` are ignored. Use `-f -` for standard input.

```sh
wikifetch File:Example.jpg --image Example.png -o samples
wikifetch -f files.txt --max-mb 15 --jobs 1 --mbps 10 --json > events.jsonl
wikifetch --help
```

## Selection and output

- Bare titles refer to pages on Commons. Use `-d` to set a different project. URLs supply their own project. Use the wiki description page URL for individual files. The English `Category:` and `File:` prefixes work across projects. For localized namespace names use `-c` or `--image` with the title alone.
- CLI recursion defaults to off. `--depth 2` includes children and grandchildren. `-r` follows every reachable subcategory. In Qt, expand **Advanced**, check **Subcategories** and select **All levels** for unrestricted traversal. The queue is breadth-first and skips cycles. Large categories can reach much of Commons. Start with a depth and image limit.
- Only image MIME types are included, including SVG and animated GIF originals. No conversion takes place. Size limits use decimal MB. `--limit` counts unique matching images across sources, including existing files. It does not bound the number of categories scanned if few images match.
- Results go in one flat folder. The CLI defaults to a folder named after a single category or page, otherwise `./Wikimedia`. The GUI defaults to the desktop downloads folder under `Wikimedia`. Name collisions between different originals are reported. Use separate output folders for these.
- `--metadata` writes `.wikifetch/metadata/<filename>.json` under the output folder. Fields include the source page, file URL, checksum, dimensions and available credit and license data. Some credits contain untrusted HTML. Check each file page for attribution and reuse conditions.
- `--dry-run` writes tab-separated results to stdout. `--json` writes one JSON object per event, including `found` records and a final `summary`. Human-readable diagnostics go to stderr. Exit codes are 0 for success (including empty selections), 1 for job failures, 2 for usage or setup errors and 130 for a stopped job.

## Recovery and speed

Stop with **Stop** or Ctrl+C. A pending network read may take up to the read timeout to finish. Run the same selection again in the same folder. WikiFetch rediscovers sources and hashes completed files locally. Partial files in `.wikifetch/` are keyed by filename and expected checksum. WikiFetch requests the remaining bytes and starts over if the server ignores the range. Only a complete, verified original is published. Existing files with different contents are protected unless you enable `--overwrite`. The output filesystem must support hard links for default no-overwrite publication.

WikiFetch combines discovery, URL, size and SHA-1 lookups in batches of up to 50. It reuses connections, overlaps discovery with transfers and hashes new data as it streams. It runs one Action API request at a time and two media transfers by default. The combined target is 24 Mbps (3 MB/s), adjustable up to 25 Mbps under [Wikimedia's robot policy](https://wikitech.wikimedia.org/wiki/Robot_policy). A per-user lock allows one active WikiFetch job. Account for any other Wikimedia clients separately.

Transient network errors, HTTP 429, server errors and MediaWiki lag trigger shared backoff with jitter and support for `Retry-After`. The default is four retries. Use `--retries 0` to fail immediately.

## Install or develop

Requires Linux, Python 3.11+, Requests and PyQt6 for the GUI. With those installed, run `./install-local.sh` to create launchers in `~/.local/bin` and an application menu entry. The launchers point at this checkout. Rerun the script after moving it.

For a self-contained development environment, from the checkout run

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -e '.[gui,test]'
.venv/bin/python -m pytest -q
.venv/bin/wikifetch --gui
```

The tests use simulated responses and run Qt offscreen. For CLI-only installation, omit the optional extras and run `python3 -m pip install .` in a virtual environment.
