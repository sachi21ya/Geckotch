# Changelog

All notable changes to this package are written here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
[Semantic Versioning](https://semver.org/).

## [0.1.0] - 2026-12-19

### Added

- `Observe.Value(name, value)`: prints one `OBSERVE<TAB>name<TAB>JSON` line per value, so
  Geckotch can compare the values of the same test before and after a change.
- Lists, dictionaries and vectors are written one line per item or axis; floats are rounded to
  4 decimals; a name used again gets `#2`, `#3`, ...
- Sample "Observe test": one EditMode test.
