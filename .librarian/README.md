# World Engine Repository Librarian catalog

This directory contains the committed authority catalog consumed by Repository Librarian.
Catalog declarations identify durable repository systems and ownership; they do not certify that
dirty worktree changes are current, correct, or release-ready.

Maintenance workflow:

1. Add or update strict JSON entities under `.librarian/entities/`.
2. Give every entity an explicit `librarian:team:*` owner and keep relation targets resolvable.
3. Reference repository-relative paths that exist in the committed Git tree.
4. Commit catalog changes, then run:

   ```text
   repository-librarian doctor --repository . --json
   repository-librarian index rebuild --repository . --scan-profile core --json
   repository-librarian context "your task" --repository . --json
   ```

Repository Librarian deliberately ignores uncommitted files as authority. Extend this backbone
catalog when a new subsystem becomes a durable part of the repository.
