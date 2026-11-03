# Acknowledgements

The design was informed by the MIT-licensed
[`ssamssae/codex-telegram-bridge`](https://github.com/ssamssae/codex-telegram-bridge),
especially its use of an exact tmux target, `load-buffer`/`paste-buffer` for
safe input, and `capture-pane -J` for terminal capture.

This repository is an independent, smaller implementation. It does not copy
the upstream project wholesale and intentionally omits its JSONL transcript,
media, approval-button, multi-node, and orchestration features.

The app-server-based
[`codenoah/codex-telegram-bridge`](https://github.com/codenoah/codex-telegram-bridge)
was reviewed as an alternative architecture but is not used here.
