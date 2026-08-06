# Repository agent instructions

## Restricted archive

- `archive/kg_backup/` is a human-maintained quarantine archive.
- Agents must not read, search, inspect, import, modify, extract, or reference files below that directory unless the user explicitly authorizes archive access in the current request.
- A task that explicitly asks to create or move files into the archive authorizes only that archival operation and metadata generation; after the move completes, agents must not reopen archived content.
- Runtime code, tests, documentation examples, and package configuration must never depend on archived files.

