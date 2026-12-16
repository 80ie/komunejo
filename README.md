# Komunejo

Download original images from Wikimedia Commons, Wikipedia, and other Wikimedia projects.

![Komunejo downloading images from the Sea otter article with Advanced settings open and the progress bar visible](docs/preview.png)

## Install

From the project folder, create a virtual environment with Python 3.11 or later.

**Linux and macOS**

```sh
python3 -m venv .venv
. .venv/bin/activate
```

**Windows (Command Prompt)**

```bat
py -3 -m venv .venv
.venv\Scripts\activate.bat
```

Then install and launch Komunejo.

```sh
python -m pip install ".[gui]"
komunejo-gui
```

## Usage

Paste a wiki URL, `Category:Birds`, or `File:Example.jpg` into **Source**, one per line. Choose a folder under **Path**. Click **Preview** to see the matches, then **Download** to save them.

On first use, enter a public profile URL or email. Komunejo sends it to Wikimedia with each request.

To resume an interrupted download, run it again in the same folder.

## Command line

For CLI-only use, install with `python -m pip install .` in the virtual environment.

```sh
komunejo Category:Birds --limit 20 --dry-run
komunejo https://en.wikipedia.org/wiki/Sea_otter --min-width 1200 -o otters
komunejo --help
```
