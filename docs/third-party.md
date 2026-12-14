# Third-party components

Studio Meeting's license covers project-authored code. Dependencies retain their
own terms. The Python and Bun lockfiles record the versions used to build the
release.

- Electron ships with its license and Chromium notices in its distribution.
- The frozen CPU worker includes CPython, PyInstaller with its bootloader
  exception, ONNX Runtime, onnx-asr, sherpa-onnx, Extism, and other Python
  dependencies. The release archive includes notices found in the installed
  Python distributions and the renderer's direct dependencies.
- The official desktop installers use system FFmpeg. The Docker service uses
  Debian's FFmpeg package. If you redistribute a locally built desktop
  package with FFmpeg included, follow the terms of the exact FFmpeg build you
  chose, including any corresponding-source obligations.
- Speech, speech-detection, and speaker models are downloaded separately.
  Consult each model's source and terms before redistributing it. The
  [model catalog](../src/local_whisper_studio/desktop/model-catalog.json)
  records the built-in sources.

Chrome, OBS Studio, Google Workspace, Yandex 360, Bitrix24, and the configured
AI harnesses are separate products.
