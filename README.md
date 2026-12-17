# Komunejo

Download images from Wikimedia Commons, Wikipedia, and other Wikimedia projects. A modern replacement for [Imker](https://commons.wikimedia.org/wiki/Commons:Imker_(batch_download)) with added features.

![Komunejo downloading images from the Sea otter article with Advanced settings open and the progress bar visible](docs/preview.png)

## Downloads

Get release binaries from [GitHub Releases](https://github.com/80ie/komunejo/releases).

- **macOS 13 or later** (Apple silicon and Intel). Extract the ZIP and open `Komunejo.app`. The CLI is at `Komunejo.app/Contents/MacOS/komunejo-cli`.
- **Windows x64**. Extract the ZIP and run `bin\komunejo-gui.exe`, or use `bin\komunejo.exe` from a terminal. Install the [Microsoft Visual C++ x64 Redistributable](https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist/) if needed.
- **Ubuntu 24.04 x64**. Install the downloaded package with `sudo apt install ./komunejo-*.deb`. Launch Komunejo from the application menu or run `komunejo` in a terminal.

To prepare a release, run the **Tests** workflow on `main` with `release_tag` set to `v` followed by the version in `CMakeLists.txt`. After the tests and package checks pass, GitHub creates a draft with the binaries and their SHA-256 checksums.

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

Launch `build/install/bin/komunejo-gui` on Linux, `build/install/Komunejo.app` on macOS, or `build\install\bin\komunejo-gui.exe` on Windows. The installed programs use your Qt runtime. On Linux, `./install-local.sh` builds and installs both commands and a desktop entry under `~/.local`.

For a CLI-only build, add `-DKOMUNEJO_GUI=OFF` to the configure command. To omit tests and the Qt Test dependency, add `-DBUILD_TESTING=OFF`. Tests use a local HTTP server and run the GUI offscreen.

## Usage
Accepted sources: URL, `Category:Birds`, or `File:Example.jpg` (one per line). 

The [Wikimedia User Agent Policy](https://foundation.wikimedia.org/wiki/Policy:Wikimedia_Foundation_User-Agent_Policy) requires that a public profile URL or email be sent with requests. You will be prompted to input that on first use. You can also set `KOMUNEJO_CONTACT` or run `komunejo --contact you@example.org --save-contact` with your own email.

Run the same job in the same folder to resume interrupted downloads. Image checksums are verified automatically before saving. Existing files with different content are preserved unless you opt into replacement.

## Command line

```sh
komunejo Category:Birds --limit 20 --dry-run
komunejo https://en.wikipedia.org/wiki/Sea_otter --min-width 1200 -o otters
komunejo --list titles.txt --metadata --json > events.jsonl
komunejo --help
```

Use `--gui` to open the sources and output folder in the desktop app. Use `--list -` to read filenames or wiki URLs from standard input.
