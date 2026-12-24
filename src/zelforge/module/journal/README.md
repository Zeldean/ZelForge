# Journal Module

Quick markdown note capture with inline `#tags`, explicit tags, and an
optional shared domain. Vault-aware features (daily notes, indexing) are
planned but not yet built.

## Commands

```bash
zeljournal init
zeljournal note "Worked on timer architecture" --tag journal --domain cwo
zeljournal list
zeljournal      # opens the Textual TUI
```

## TUI

A markdown editor with tag/domain inputs, inline `#tag` autocomplete, and a
searchable notes browser.

```text
Ctrl+L browse notes | Ctrl+S save & clear | Ctrl+Q quit
```
