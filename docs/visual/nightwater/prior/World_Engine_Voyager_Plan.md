**Historical study.** See the [current direction](../README.md). The earlier Blender and comparison-mode proposals have been retired. File paths below refer to the measured local checkout. Original probe scripts retain their original workspace assumptions.

# World Engine • Make the town remember

**Recommendation** — Put the impact of a player's decisions on the map. Keep the luminous glyphs. Use Blender offline to help make the art if it beats the simpler approach. Keep the simulation, its clock and its saves in World Engine.

[Open the interactive study](World_Engine_Lantern_Study.html) · [See a still](World_Engine_Gloam_Watch.png) · [Inspect the measurements](metrics.json)

## The moment to design for

You come back at night. You recognize the same bend in the street. Your house stands to the southwest. A shower starts. Droplets that struck dirt now tick on the roof. Hold **C** and the earlier view returns, with the street exactly where you remember it. Release it and the house lights up again. The player can tell what they changed without reading a report.

The study has two real exterior observations, an original hand-authored glyph house and an optional synthetic rain experiment. Choose **Current glyphs** and switch between **Before** and **After building**. Repeat in **Lamplight concept**. Use **Try rain** and optionally enable sound. The grey areas are surveyed parcels. Assigning them all cottages would make the picture richer and the map less trustworthy. This is a design experiment, separate from the installed desktop game.

## A 20-second demonstration worth building

| Time | Picture and sound | What earns the shot |
|---|---|---|
| 0–4 s | A single warm point on the regional map resolves into Gloam Watch. The same road bend takes shape in characters. | Use the known town as the transition anchor. Where the two scales lack a real road connection, switch scales on the town symbol instead of inventing a continuous road. |
| 4–8 s | One final work action completes the house. Empty space resolves into the new gable and doorway. A restrained construction sound coincides with completion. | A successful, observed completion and a unique parcel. A rejected action leaves the landscape unchanged. |
| 8–13 s | Focus on the house. Gold windows become individual strokes. Rain ticks on the roof, falls beyond the eaves and sounds softer on dirt. | A visible exterior and explicit rain. If it is dry, let the player hear the quiet. For an art exhibit, label any forced weather. |
| 13–17 s | Hold C. The old view returns. Release it. The new roof intercepts the very same decorative rain pattern. | Two permitted observations. Keep the visual experiment separate from historical weather. |
| 17–20 s | Pull back to the town, with the keyboard focus still on the house. The player can act immediately. | Resolve the next move from the current action catalogue. Never queue an action because of a camera transition. |

The presentation should be interruptible throughout. A player who disables motion gets the same evidence in a static view. The study demonstrates the comparison and rain ideas. The travelling camera, regional transition and live completion sequence remain proposals.

## What to borrow

| Evidence | World Engine decision |
|---|---|
| OpenAI describes a candidate model building an editable rally scene in Blender. It samples road contact at 480 Hz per tire. Forces reach the camera through the suspension, driver and mount. One set of drops supplies both the wiper interaction and rain sound. The team reports twelve procedural audio tracks. [Voyager production account](https://openai.com/index/voyager/) | Make one observable event drive light, motion, sound and text. Keep the camera readable. The 480 Hz figure describes a specific physics calculation. It provides no target for desktop frame rate or the world clock. |
| A second example keeps wood grain continuous across fracture pieces. [OpenAI game development account](https://openai.com/index/next-generation-game-development/) | Give each place recognizable details that survive zooming, damage, repairs and rebuilding. A notch on a gable should be in the same place on a large portrait and its damaged variant. |
| Factorio's team rendered layered assets in Blender, retouched them and assembled them in the game. [Production workflow](https://www.factorio.com/blog/post/fff-146) | Build an editable kit. Ship small glyph and surface tables. Keep Blender off the player's dependency list. |
| Xu and colleagues use shape relationships in text art. [Structure-based ASCII Art](https://ttwong12.github.io/papers/asciiart/asciiart.html) | Preserve the bend of a river, silhouette of a roof and arch of a bridge first. Use brightness for shading after the contours read. |
| Prior work relates rain sound to surface and impact statistics. [Liu, Cheng and Tong](https://haonancheng.cn/attaches/2019%20SIGGRAPH.pdf) | Use the same impact record to end a streak, mark a splash and choose timbre. Cap simultaneous sounds. A few close sounds can sell the rainfall. |

These descriptions come from the published accounts. No original Voyager Blender file, audio stems or production scripts were inspected. The local study uses no Blender render or generated video.

## What the executable showed

The first question was whether a better painter alone could identify a shop. [Predictions](plan.md) and [disposable probe](probe.py) document the comparison. A match required an actor-visible building, the same visible service ID, the same local map ID and exactly one matching lot ID.

| Observation | Parcels | Street paths | Displayed services | Exact parcel links |
|---|---:|---:|---:|---:|
| [Cinder Hollow at start](forest.json) | 35 | 6 | 3 | 0 |
| [Gloam Watch at start](before.json) | 9 | 5 | 3 | 0 |
| [After construction](after.json) | 10 | 5 | 4 | 1 |
| [Owner reopens the save](reopened.json) | 10 | 5 | 4 | 1 |

Both samples exposed freight, lodging and a market. Zero of those six displayed service observations had a unique address through this path. This is a two-seed result. Other systems may know more than this projection exposes.

In the second save I used the actual desktop player session and offered actions. I obtained a quote, bought one timber unit four times, obtained another quote, started the home, worked four shifts and reopened the slot. Elapsed game time was 16 h 40 min. One new polygon appeared. Modest Home had lot ID 9. The other nine polygons and all five street paths stayed the same. Reversing the lot order preserved the match. A duplicate lot and a wrong map ID each suppressed it in the study resolver. The player did not enter the house in this run.

**The cheap alternative exposed a camera problem.** Comparing polygons alone found the added shape in this example. It could not identify the owner, type or valid interaction. At 132 × 36 the desktop's normal local framing, reapplied to both observations, moved all nine original centre markers. The largest changes were four columns and twelve rows. The same calculation with one shared view moved zero. The [measurement script](build.py) uses both snapshots for the retrospective comparison. In live play, persist a view chosen on first visit and let the player pan or reframe. Never use future observations.

**Browser check.** A separate, muted Chrome profile rendered this study at 1350 × 925. Both views, both time selections, arrows, hold/release and rain start/stop worked. With the same synthetic two seconds, the audio cue selector emitted 15 ground contacts before construction and 5 roof plus 10 ground contacts afterward. This counts selected cues, not every drop. The sound quality, accessibility with assistive software, production performance and player preference are unmeasured. The stored weather value after building was “storm”. Rain is a deliberate visual experiment. A generic storm is insufficient evidence of rain.

## Build in this order

### 1. Make one place stable and identifiable

- [ ] In standalone_spatial.py (local source `standalone_spatial.py#L5`) retain the map ID and the lot ID with each polygon. Resolve the current actor, map, geometry and visible buildings at one save revision. Refuse mismatched, stale or ambiguous records. Keep the geometry list and its identity together through sorting and clipping.
- [ ] Reuse the ownership and visibility filtering in engine.py (local source `world_engine/engine.py#L5709`) and the saved construction receipt in construction.py (local source `world_engine/construction.py#L2440`). standalone_player.py (local source `standalone_player.py#L640`) currently hands the map a six-entry service summary. Keep the menu limit independent of map identity. Never join on list position or name. A physical tile, a settlement parcel and a route are separate references.
- [ ] For new settlements, match eligible services to actual compatible sites as part of generation. Use existing claims, size, service capacity and validated access. Handle co-tenancy explicitly. Persist the association once. For older saves with no verified match, keep the service in the town list. Rendering must never change a save to create a prettier layout.
- [ ] In standalone_glyphs.py (local source `standalone_glyphs.py#L595`) stabilize the camera, use quiet parcel texture and reserve lit silhouettes for known buildings. If growth extends beyond the frame, give a direction cue and a deliberate “fit town” action. Keep the current action list authoritative. Never turn a drawn street into a route or a painted door into a command.

**Pass when** the saved home is stable after reopening and reordering, an ordinary generated trade site can be linked and selected through an actual valid offer, and a hidden, stale or ambiguous site exposes no new target. Compare with simply removing the blanket roof fill. Stop adding complexity if that solves the player task.

### 2. Give a place an identity at three distances

- [ ] Draw one distinctive low-cost house, one workshop and one bridge in three sizes. Reserve a single readable cell for a confirmed state when the complete silhouette cannot fit. Use a small cluster of characters at street scale and a detailed cutaway when focused. A portrait is illustration unless actual interior geometry exists. Preserve the amber activity lights, pink roofs, dark water and cyan player cue in the Lamplight brief (local source `docs/visual/LAMPLIGHT.md`). Keep the player in the rail when no exact position exists.
- [ ] Build a separate offline experiment for those same three silhouettes. Use [Blender instances](https://docs.blender.org/manual/en/latest/modeling/geometry_nodes/instances/instance_on_points.html) to vary modules. Use an orthographic camera and export [render passes](https://docs.blender.org/manual/en/latest/render/layers/passes.html) for depth, surface direction, material and emission. A script takes these passes to contour glyphs, brightness bands, light masks and rain contact heights. Use [background rendering](https://docs.blender.org/manual/en/latest/advanced/command_line/render.html) and generate contact sheets for review.
- [ ] Choose glyphs by contour orientation and connectivity first. Break ties with luminance. Protect doors, walkable gaps, labels and actor cells. Seed decorative details by durable feature identity and style version, independent of turn number and list order. Build a small checked-in atlas. Compare it against direct glyph templates on the actual Windows font at minimum zoom. If the manual templates read equally well, keep them.

**Pass when** the same landmark is identifiable at all scales in colour and grayscale. A one-cell bridge closure, exit, selected target and actor must stay distinguishable.

### 3. Give the world visible consequences

- [ ] Extend the actor-specific comparison pattern in standalone_living.py (local source `standalone_living.py#L5`). Save the last presented, permitted observation per slot, character, place, feature and field. Treat present, explicitly absent and unobserved separately. Avoid overwriting the previous observation on repaint. Omission from a capped list never implies destruction. Recheck authorization on every comparison. Drop ineligible information on access loss or actor switch.
- [ ] Implement **Hold C** to compare the two observations at fixed scale. If the engine exposes the cause, connect its log entry to the corresponding change. If a river is lower on return, show two waterlines and elapsed time. A hidden dam and an unseen drought must produce identical output when the observations match. Never invent events between frames.
- [ ] In standalone_map.py (local source `standalone_map.py#L237`) cache the terrain and buildings. Redraw a bounded set of moving or changed cells. The same permitted impact controls glyph, glint and optional sound. Pause on hidden windows. Ensure mute, reduced motion and text-only modes retain every playable signal. Never replay completion sounds on load. Use separate visual noise so effects cannot consume gameplay randomness.
- [ ] Extend only through confirmed observations. A working forge can show a lit furnace and hammer when work is visible. An actual closed bridge changes its span symbol and route choices when the route provider agrees. A visible animal can leave a short trail only over witnessed movement. Regional views may show a changed town without revealing private building identities.

**Pass when** the renderer never alters simulation outcomes, repeated visits remain bounded, and hidden histories with equal visible evidence are indistinguishable. On the target PC compare the 95th percentile input delay and frame cost with effects off and on. Proposed targets are under 100 ms input response and under 33 ms per active frame. These are budgets, not measurements.

## How to decide if this is a breakthrough

Run a counterbalanced comparison on unseen towns of similar complexity. A uses current glyphs. B uses fixed framing and quieter parcels. C adds the linked art, comparison and optional sound. Ask players to find the exit, identify what changed, locate their home and distinguish an unplaced service from an unavailable one. Score correct first selections, time to correct answer and invented explanations. Recheck in grayscale, reduced motion and silence. Reserve the word “breakthrough” for a repeatable gain over B. A suggested target is at least 25% lower median time to identify changes without increased mistakes. Require zero unauthorized disclosures and zero fabricated commands in the test corpus.

| Candidate | Classification | What would defeat it |
|---|---|---|
| Give every lot an attractive roof | Costume | A parcel alone cannot identify a building. The two starts expose this gap. Reject it as a gameplay solution. |
| Infer events from changed polygons alone | Costume | It caught the added footprint here. A shop closing can leave the polygon unchanged. Use geometry differences as an aid only. |
| Stable, actor-specific before and after | Known-elsewhere-new-here | [Map comparisons](https://www.esri.com/arcgis-blog/products/js-api-arcgis/mapping/six-ways-to-visualize-change-over-time-in-web-maps) are established. A [feature dropping out of a query](https://wiki.openstreetmap.org/wiki/Overpass_API/Augmented_Diffs) can look like deletion. Only compare equivalent observations. |
| Material-aware glyphs and synchronized impacts | Known-elsewhere-new-here | The research above supplies the ingredients. If roof detail covers an exit or sound reveals a hidden site, the effect fails. |
| Blender stamps outperform hand-authored glyphs | Untested hypothesis | There is no matched Blender kit in this study. Keep direct glyphs if they tie or win. |
| Replay a witnessed change with a matching log and sound | Untested hypothesis | Dates and matching endpoints alone cannot explain causation. Require an explicit, visible event link before showing why. |

**Protect three decisions.** World Engine decides what exists and what the actor can do. Only comparable observations qualify as evidence of change. Presentation can become simpler at any scale without losing a required gameplay signal.

The proposed creative contribution is a town that a player recognizes and can compare with their own memory of it. Layered sprite production, contour-based text art, comparison maps and material-dependent sound all have precedents. The study demonstrates stable placement and synchronized cue selection in one example. It provides no evidence of a first-in-field invention or a player benefit yet.

## Reproduction notes

The local Git base was `542963cb10494e1694af03861b35594365df84a4`. Librarian matched that revision. The working tree also contains desktop work outside that index. The probe checked six relevant working files byte for byte against Atlas 5.7 source (local archive), SHA-256 `6a41da9967b8cd33b13d1b97a1ef1d4131998ba011b50a96bc217548191136f2`. The examples reuse housing (local source `tests/test_c3_housing_journey.py#L22`) and forest setup (local source `tests/test_spatial_setup_recovery.py`) fixtures. The [study template](template.html), [builder](build.py), and [browser checks](check.py) are separate from game code. The browser study has no network dependencies and does not open a save.

