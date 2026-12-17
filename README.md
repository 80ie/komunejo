# Komunejo

Download original images from Wikimedia Commons, Wikipedia, and other Wikimedia projects.

![Komunejo downloading images from the Sea otter article with Advanced settings open and the progress bar visible](docs/preview.png)

## Build

Komunejo uses C++17, CMake 3.21 or later, and Qt 6.4 or later. The command line uses Qt Core and Network. The desktop window also uses Widgets and SVG. Tests use Qt Test.

On Debian or Ubuntu with Qt 6.4 or later, install the build dependencies with `sudo apt install build-essential cmake qt6-base-dev qt6-svg-dev`. On macOS, install the Xcode command line tools, CMake, and Qt 6. On Windows, use a Visual Studio developer prompt and a matching Qt kit. If CMake cannot find Qt, set `CMAKE_PREFIX_PATH` to the kit directory containing `lib/cmake/Qt6`. Keep the Qt `bin` directory on your Windows `PATH` when running the programs and tests.

Run these commands from the project directory.

```sh
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release
cmake --build build --config Release --parallel
ctest --test-dir build -C Release --output-on-failure
cmake --install build --config Release --prefix build/install
```

Launch `build/install/bin/komunejo-gui` or `build\install\bin\komunejo-gui.exe` on Windows. The installed programs use your Qt runtime. On Linux, `./install-local.sh` builds and installs both commands and a desktop entry under `~/.local`.

For a CLI-only build, add `-DKOMUNEJO_GUI=OFF` to the configure command. To omit tests and the Qt Test dependency, add `-DBUILD_TESTING=OFF`. Tests use a local HTTP server and run the GUI offscreen.

## Usage

Paste a wiki URL, `Category:Birds`, or `File:Example.jpg` into **Source**, one per line. Choose a folder under **Path**. Click **Preview** to see the matches, then **Download** to save them.

On first use, enter a public profile URL or email. Komunejo sends it to Wikimedia in the User-Agent header. You can also set `KOMUNEJO_CONTACT` or run `komunejo --contact you@example.org --save-contact` with your own email.

Run the same job in the same folder to resume interrupted downloads. Komunejo verifies the size and SHA-1 of each image before saving it. Existing files with different content are preserved unless you opt into replacement.

## Command line

```sh
komunejo Category:Birds --limit 20 --dry-run
komunejo https://en.wikipedia.org/wiki/Sea_otter --min-width 1200 -o otters
komunejo --list titles.txt --metadata --json > events.jsonl
komunejo --help
```

Use `--gui` to open the sources and output folder in the desktop app. Use `--list -` to read filenames or wiki URLs from standard input.

## Upgrading from Python

Use the native `komunejo` and `komunejo-gui` commands in place of the old Python entry points. If you used a virtual environment, deactivate it so the old commands do not take precedence. The native app reads the existing contact, GUI settings, and partial downloads in `.komunejo` or `.wikifetch`. No conversion is needed.
