# World Engine 5.5.2

This release-quality patch retains schema 26 and the five public GPT Actions.

- Bounded agency scheduling now processes never-stepped actors first and then the least-recently stepped actors. The 256-actor per-day work cap remains, but no alphabetical suffix is permanently excluded.
- Environment actor selection and ambient-weather processing now use deterministic circular windows derived from campaign, location, actor kind, and absolute simulated time. The 200-actor per-location/per-kind boundary cap remains while all eligible actors receive eventual coverage.
- Environment rotation is safe for pre-1970 fantasy calendars and remains equivalent under one-shot and chunked time advancement.
- The headless qualification follows one quest's own contact, executable bindings, destination, and route. It no longer combines the first NPC from one quest with the first road or destination from another.
- The headless weather gate now verifies the persisted six-hour generation timestamp instead of mistaking the `environment_weather` condition-change tally for an execution counter.
- New release gates cover 270-actor fairness, seven- and thirty-day full-stack chunk equivalence, numeric conservation guards, SQLite integrity and foreign keys, and three isolated worlds with different active characters through the public save lifecycle.
- The active application, startup, Companion, GPT instructions, OpenAPI contract, packager, and handoff identity are 5.5.2.

No settlement-building, civilization-morphology, dynasty, technology, religion, or 4X victory system is claimed by this patch. The reviewed 4X research package is recorded as future design input in `RESEARCH_4X_REVIEW_V552.md`.
