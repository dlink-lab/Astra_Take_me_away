# Astra Take Me Away third-party components

- Astra Take Me Away by [zhaotingding](https://github.com/zhaotingding/Astra_Take_me_away) builds on [Codex TokenY1 v0.20.0 by yydmw7](https://github.com/yydmw7/codex-tokeny1-meter/tree/v0.20.0/plugins/codex-usage-meter). The application LICENSE contains the upstream MIT notice and the notice for these modifications.
- Dubias lmfpd scoring code and detector ship with the upstream MIT notice in dubias/runtime. The adapter uses QuickJS-NG (MIT) and a native build of the upstream ranking module using WABT wasm2c (Apache-2.0, Copyright 2018 WebAssembly Community Group participants). See tools/prepare_dubias.py and dubias/bridge.c for the changes.
- PyNaCl (Apache-2.0) with libsodium (ISC) verifies update manifests. License texts are included in this directory.
- ModelBank uses a private pipe to an isolated instance of the user's Edge or Chrome. Browsers and ModelBank resources are not bundled.
- Qt, Qt for Python (PySide6) and Shiboken 6.12.1 are dynamically linked and distributed with LGPLv3 and GPLv3 texts here. The DLLs in _internal can be replaced with compatible builds. See [Qt source archives](https://download.qt.io/archive/qt/) and [Qt for Python sources](https://code.qt.io/cgit/pyside/pyside-setup.git/).
- Python and third-party Python library notices are included here. The o200k_base vocabulary is used for local estimates via tiktoken.
- The application is packaged with PyInstaller and NSIS. The installer and application do not include the publisher's private signing key.
- Compressed Codex logs are read with backports.zstd and Zstandard. See the bundled LICENSE.txt and LICENSE_zstd.txt notices for backports.zstd.
