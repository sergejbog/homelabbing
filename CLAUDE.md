# Notes for Claude

## Kindle plugins

Ignore this section unless the user mentions a Kindle or KOReader plugin.

- Our own KOReader plugins, and our versions of other people's, live in the
  private repository `sergejbog/kindle-plugins` (locally `../kindle-plugins`),
  one folder per plugin. Its README.md explains how. Change plugin code there.
- This repository only holds the way to the Kindle:
  `services/koreader-updates`. A new plugin needs one entry in its
  `config/plugins.toml`. Small patches for other people's plugins are in its
  `config/patches/`.
- This repository is public: never copy code from `kindle-plugins` into it.
