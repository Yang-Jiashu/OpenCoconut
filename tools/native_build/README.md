# Build OpenCoconut's optional XeTeX engine

This optional build applies the [OpenCoconut patch](../../native/xetex/engine.patch), [driver patch](../../native/xetex/dvipdfmx.patch) and [boundary code](../../native/xetex/oc_boundary.h) to Tectonic 0.17.0. The regular engine stays at `vendor/engine`.

XeTeX can pause before opening the chapter under edit. At each page break it records a fingerprint of selected page-builder fields and pending nodes. An isolated worker can stop when a fingerprint matches or when it reaches the requested limit. A match alone cannot prove that arbitrary TeX macros have the same state. The application also checks the edit, source map, auxiliary files and PDF before reusing later pages. The bridge batches sequential font-map reads, and the PDF driver can reuse maps loaded while the worker waited for an edit.

Within each TeX pass, a small table caches control sequence names and indices. Hits compare the full Unicode name and still resolve the current definition. Sequential source reads use partial blocks of up to 8 KiB so that a pipe can pause at a chapter boundary. The token scanner skips exhausted macro argument lists before dispatching to the general scanner. For untraced, zero-argument macros the engine can enter the replacement list directly with TeX's ordinary reference counts and protected-token handling. The argument scanner follows nested parameter lists and consumes ordinary tokens directly. Outer commands, alignment transitions and file input still use the original scanner. Successfully matched arguments record their final list node so XeTeX can recycle each list without walking the whole argument again. Incomplete arguments stay on the original error path.

## Restoring a pass

Rebuild after updating the [checkpoint hook](../../native/xetex/oc_snapshot.h). An older binary retains the single-use input gate. The optional snapshot protocol runs in a single-threaded, offline XeTeX process with a private project tree and a private process group. An idle parent waits on a pipe. Its child resumes at the input hook, and the parent restores shared file offsets before accepting the next edit. A second checkpoint can be discarded when an earlier chapter changes. A watchdog checks the active checkpoint every 20 seconds and can retain it for up to 30 idle minutes while memory and clock checks pass. Ordinary single-use preambles still expire after 20 seconds.

For supported managed projects, [local restart records](../../backend/checkpoint_store.py) preserve the full PDF and layout metadata. The engine prepares fresh process state on restart. No process image is loaded from disk. Set `OPENCOCONUT_DISK_CHECKPOINT=0` to opt out of local records.

The editor checks the input revision, page boundary, SyncTeX map, auxiliary prefix and PDF navigation before it can reuse the suffix. For unsupported edits the ordinary engine takes over. Run `python3 -m unittest tests.python.test_tex_snapshot` after installation with cached article-class packages. Use `OPENCOCONUT_SNAPSHOT=0` to retain page cuts without process snapshots. The independent PDF writer can be disabled with `OPENCOCONUT_PDF_DELTA=0`.

## Local build

Install a current stable Rust toolchain with Cargo, Python 3.9+, a C/C++ compiler and `patch`. Install the development libraries used by [Tectonic's build](https://github.com/tectonic-typesetting/tectonic/blob/tectonic%400.17.0/.github/actions/pkgconfig-deps/action.yml).

On macOS with Xcode Command Line Tools and Homebrew, use

```sh
brew install pkg-config freetype graphite2 icu4c libpng
export PKG_CONFIG_PATH="$(brew --prefix icu4c)/lib/pkgconfig${PKG_CONFIG_PATH:+:$PKG_CONFIG_PATH}"
```

On Debian or Ubuntu, use

```sh
sudo apt-get install build-essential pkg-config libgraphite2-dev libfontconfig1-dev libfreetype-dev libicu-dev libpng-dev libssl-dev zlib1g-dev
```

From the repository root on either system, run

```sh
python3 tools/setup_page_engine.py
python3 tools/setup_native_engine.py
```

The second command checks both downloads against SHA-256 pins, applies the patch, builds with the upstream Cargo.lock and verifies a synthetic three-page document and a two-page stop before replacing `vendor/page-engine/oc-tectonic`. The first build needs network access for sources, Rust dependencies and any missing TeX packages. For an offline build with warm Cargo and TeX caches, provide the two exact codeload archives below as `tectonic.tar.gz` and `harfbuzz.tar.gz` in one directory and add `--offline --archives DIRECTORY`. Use `OPENCOCONUT_NATIVE=0` to disable this binary. Restart the app after installation or changing that variable.

## Source and notices

- [Tectonic 0.17.0](https://codeload.github.com/tectonic-typesetting/tectonic/tar.gz/refs/tags/tectonic%400.17.0), including the XeTeX engine. See [Tectonic's MIT license](TECTONIC-LICENSE) and the per-file notices below.
- [The xdvipdfmx source file](https://github.com/tectonic-typesetting/tectonic/blob/tectonic%400.17.0/crates/engine_xdvipdfmx/xdvipdfmx/dvipdfmx.c) carries a separate [DVIPDFMx copyright notice](XDVIPDFMX-NOTICE) and is licensed under the [GNU General Public License version 2](COPYING-GPL-2.0) or, at your option, any later version.
- [HarfBuzz revision 894a1f72](https://codeload.github.com/harfbuzz/harfbuzz/tar.gz/894a1f72ee93a1fd8dc1d9218cb3fd8f048be29a), pinned to the submodule from that Tectonic release. See [HarfBuzz's copyright and license](HARFBUZZ-COPYING).

The changes in `dvipdfmx.patch` are distributed under GPL-2.0-or-later. The patches change these upstream C files.

| Upstream path under `crates/` | Copyright holders | Upstream license |
|---|---|---|
| `engine_xetex/xetex/xetex-shipout.c` | 2016–2018 The Tectonic Project | MIT |
| `engine_xetex/xetex/xetex-xetex0.c` | 2016–2022 The Tectonic Project | MIT |
| `engine_xetex/xetex/xetex-io.c` | 2016–2019 The Tectonic Project | MIT |
| `engine_xetex/xetex/xetex-io.h` | 2016–2018 The Tectonic Project | MIT |
| `bridge_core/support/support.c` | 2017–2021 the Tectonic Project | MIT |
| `engine_xdvipdfmx/xdvipdfmx/dvipdfmx.c` | 1998–1999 Mark A. Wicks, 2002–2020 Jin-Hwan Cho, Matthias Franz, Shunsaku Hirata and the DVIPDFMx project team, 2006 SIL | GPL-2.0-or-later |

This repository contains the patch, build tooling and notices. The upstream sources, Cargo dependencies, TeX packages and linked libraries retain their respective licenses. Check their notices when redistributing a built executable.
