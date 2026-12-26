# Nightwater • From editable 3D scenes to a living glyph world

**Decision, 21 December 2026.** Use procedural 2D artwork, a small amount of depth information and the current world simulation. No Blender pipeline, AI call per frame, or player-facing historical comparison. Keep the town recognizable while it changes. The first milestone is a rainy crossing that works in play, even when its animation is off.

[Open the offline art comparison](compare.html) after downloading the folder, or [see the three images on GitHub](TARGETS.md). The split control compares art approaches only. It is not a feature of the game.

| Open | What it establishes |
|---|---|
| [Existing Nightwater capture](prototype/World_Engine_Nightwater.png) · [offline interactive prototype](prototype/World_Engine_Nightwater.html) | Browser art sandbox plus one recorded owner view. Download the HTML to run it locally. |
| [Prototype handoff](prototype/NIGHTWATER.md) · [source template](prototype/night.html) · [logic checks](prototype/night_test.cjs) | The renderer and its limits. The sandbox does not execute World Engine actions. |
| [Voyager study and observations](prior/World_Engine_Voyager_Plan.md) · [old study](prior/World_Engine_Lantern_Study.html) | Historical evidence. Keep the stable camera finding. Retire the Blender and rewind proposals. |
| [Original brief](../ASTRA_LIGHT.md) · [art guidance](../LAMPLIGHT.md) · [checkpoint](../CHECKPOINT.md) | Earlier desktop constraints and the state of the published game branch. |
| [New overlap test](projection_check.cjs) · [reference briefs and review tasks](TARGETS.md) | A reproducible limitation and the next acceptance checks. |

![Current renderer capture, before applying the proposed changes](prototype/World_Engine_Nightwater.png)

## What OpenAI actually shared

[Animating Worlds](https://openai.com/index/animating-worlds/) describes artists working with editable code, shaping the forces on a scarf and separately adjusting camera, character, lighting and sound. It shows example code fragments. [Introducing OpenAI Voyager](https://openai.com/index/voyager/) describes a candidate model using Blender, sampling ground contact under each tire 480 times per second, propagating forces to the camera and deriving rain sound from visible drops. The article reports twelve synthesized tracks. That sampling rate describes one local physics calculation. It gives no world tick, real-time frame rate or price for our implementation.

[The next generation of game development](https://openai.com/index/next-generation-game-development/) includes game downloads, prompt examples and a study in which wood grain continues across fracture surfaces. The authors also discuss inferring motion characteristics from examples. These are public demonstrations and method disclosures. I found no confirmation in these sources of a downloadable GPT-Ada training dataset, model weights, production rally project, complete scripts or a token receipt for the demo. No third-party assets or model data have been copied here. I could not identify the requested ice-climbing film from the available sources. The ice example below is our proposed test. No claim of reproducing a film, matching its quality or discovering a first-in-field method is warranted.

## What the earlier study missed

**One screen column can contain several physical surfaces.** Run `node projection_check.cjs` here. This observes the original renderer in memory at design zero with and without its workshop. It counts distinct building baselines for each column touched by the roof-drawing loop. In this fixture the baselines are distinct. The test also counts cells in the water mask below the first roof. It does not draw pixels, measure frame rate or predict the number of raindrops.

| Observed scene | Roof and column pairs | Columns with multiple roofs | Additional pairs beyond the first | Water cells below a roof |
|---|---:|---:|---:|---:|
| Original | 234 | 40 | 40 | 536 |
| Workshop built | 270 | 71 | 71 | 536 |

The current rain loop stops below the highest roof in a column. It cannot represent two independent impacts there. Water below a roof in projection need not be sheltered in the world. Counting 536 identifies affected candidates, not 536 proven visual errors. Extending the same single-height map to shadows or sound would repeat the mistake. A second issue is that the art test checks centres of targets. Rectangular target bounds can include empty corners, and the wheel and sign have special-case hit logic. Checking centres cannot prove correct edges.

**Proposed fix.** Project only visible objects. During the static pass write short records of exposed surface runs, each with an object reference, near/middle/far band, horizontal extent, top, bottom, material and interaction mask. Split a run when its depth or material changes. Give bridge deck and river separate layers. Bucket by column and depth. For each drop, sample only the first hit along its own depth and velocity, then apply visible occlusion before showing a splash. A shared contact record supplies frame, point, normal, impulse, surface and permitted sound. Keep the input mask separate from light and decorative particles. Reuse spatial indexing but never infer access or physics from coloured characters.

Use a cheap control first. Compare a single height, then one height for each of three bands, then sorted spans for overlapping bands only. A band still fails for two separate slopes at the same depth. If the three-band option passes the same contact cases, stop there. The full span method earns its cost only on failures. For occluded or unauthorized information, fail closed. The picture, UI and sound must agree with the permitted observation.

## Transfer table

| 3D technique | Affordable 2D translation | World Engine test |
|---|---|---|
| Editable scene and art direction | Separate the immutable object ID and placement from its silhouette, palette, material, pose, illumination and camera. | Turn rain on, change season, zoom and reload. Every door ID remains stable. |
| Wood grain across fragments | Give a building or ice sheet a continuous local pattern. Sample it before and after cutting into pieces. | Adjacent cracks meet. Unbroken beams retain their grain after a repair elsewhere. |
| Surface normals and roughness | Compute tiny slope fields in building-local space. Use direction and wetness to choose between a few precomputed glyph brightness levels. | Sweep a lamp past rough brick, wet slate and a blade. Highlights differ without glyph chatter. |
| Shadows and bounce light | Cache static blockers. Compute low-resolution light only around changed lamps. Clip reflected gold dashes to visible wet surfaces. | Closing a shutter dims its patch. No reflection shines through a hull. |
| Continuous cloth dynamics | Pin short joint chains to flags, cloaks and branches. Apply one wind sample and different stiffness per material. | A gust reaches reeds, awning and smoke in sequence. Calm air settles with no jitter. |
| Tire and suspension coupling | A foot, cart wheel or axe contact drives a short damped response, debris and sound. Anchor the UI. | One impact yields one event. Disable camera movement without losing any cue. |
| Synchronized sound | Allocate individual near impacts and a bounded diffuse bed for distant weather. Use only permitted sources. | Muting preserves play. Changing a surface changes its timbre. Reopening a save never repeats a completion. |
| Framing and depth of field | Separate a quiet distant skyline, playable middle ground and selective foreground. Dim decoration behind targets. | Find the player and crossing at minimum size, in grayscale and under rain. |
| Character animation | Share stance and limb contacts by body plan. Use different stride, mass and joint limits for different inhabitants. | A planted foot stays fixed during stance. Hidden creatures leave no cues. |
| Destruction and growth | Read authoritative construction, wear and activity stages. Render supported states and cosmetic transitions. | Failed jobs leave the building unchanged. A valid completion changes only the expected site. |
| Close-up detail | Regenerate a larger local pattern from the same feature coordinates when zoom changes. Keep a stable one-cell fallback. | A closed crossing stays visibly closed at all scales. The current browser study magnifies an image only. |

These proposals borrow from [2D normal lighting](https://docs.godotengine.org/en/stable/tutorials/2d/2d_lights_and_shadows.html), [Tiled edge and corner matching](https://docs.mapeditor.org/en/stable/manual/terrain/), [Cogmind particle scripts](https://www.gridsagegames.com/blog/2014/03/particle-effects/), [structure-aware text art](https://ttwong12.github.io/papers/asciiart/asciiart.html) and [material-dependent rain synthesis](https://haonancheng.cn/attaches/2019%20SIGGRAPH.pdf). These are technique references, with no requirement to install the engines.

## Budget and build decision

The demo has 256 × 108 texture cells. A packed 16-byte record per cell would occupy 432 KiB. Three 16-bit height rows across 256 columns need only 1,536 bytes. By comparison a single 1536 × 864 RGBA surface is about 5.06 MiB. The prototype allocates a visible canvas and three caches. Four raw buffers at that size would be about 20.25 MiB before implementation overhead. These are calculations, not process measurements. Python dictionaries per cell would cost substantially more. The browser requests one update each 85 ms, about 11.8 Hz. Rendering depends on local code, with zero model calls per frame.

1. First spend one small implementation pass on the crossing. Keep the desktop option review, stable target IDs and the low-detail glyph view. Add surface indexing and instrument rain and hit tests. Keep real work separate from art-only activity.
2. Next evaluate an equal-time lighting pass against the plain art. Freeze the same camera and actions. Keep the extra lighting only if the chosen target reads faster or atmosphere improves without additional errors.
3. Apply winning recipes to one house, one animal and one hazard. Build components for roofs, limbs, joints, vegetation and fluids. Test the smallest readable size before adding more variations. Use a local script to produce the same scenes and metrics for each revision.
4. Keep distant simulation on its existing scheduler. Cache static layers. Start with a 10–15 Hz decorative update, then interpolate only nearby movement if needed. Proposed budgets at desktop resolution are 33 ms p95 per active frame for a 30 Hz path and under 100 ms p95 response to input. Measure on named hardware with a fixed route, 60 seconds warmed up, three runs, effects on and off. Report peak memory, slow frames and first draw separately. If drawing is expensive, batch glyphs or change only damaged regions before considering GPU work.

Development model cost depends on tokens, search and revision count. Avoid a universal price per scene. Record input, cached input and output separately and multiply by the rates actually billed. Run local variations first and use model review on representative failures. No claim is made about a $3,000 fighting-game invoice.

## Novelty and failure checks

| Candidate | Classification | Break case and decision |
|---|---|---|
| More glow on every cell | Costume | A closed door disappears against the bloom. Reject global glow as the primary change. |
| Contour-selected stamps, layered light and wind | Known-elsewhere-new-here | Existing precedents above. Reject motifs that wobble on static contours or hide the player. |
| One roof limit per screen column | Costume | The overlap probe shows lost surface distinctions. Keep as a benchmark only. |
| Depth-banded contact shared by glyph, sound and response | Untested hypothesis | One column contains two roofs and a water gap. Test the cheaper three heights first. Share evidence while keeping inputs independent. |
| A stable local pattern across damage, zoom and repair | Untested hypothesis | Compare a fixed seed alone. If the crack crosses a seam or fine detail moves when zooming, use continuous coordinates. |
| Automatically dramatize every large impulse | Costume | Camera motion can obscure routes and cause discomfort. Keep motion optional, local and bounded. |

Protect three decisions. The engine owns truth and access. The viewer can observe a change without knowing its cause. Motion, sound and decoration never create a target or erase its last readable signal. The original contribution to test is the coordination of these constraints across a small glyph surface, not a claim to have invented lighting or particle simulation.

## Evidence boundary

The local Librarian binding covers Git base `542963cb10494e1694af03861b35594365df84a4`. Dirty desktop sources were inspected directly. This documentation branch starts from published Lamplight checkpoint `69f142e79929ff409a731386e6e5e0c26ab8ad03`. Its game files are older. The documents and references here do not upgrade that executable.

The two recorded towns had six initial service observations and zero unique lot bindings through the checked projection. Modest Home on lot 9 persisted after construction and reopen. The prior local desktop pass connected verified service sites to glyph targets. Two focused checks passed with one warning. A recorded map with a supplied service choice rendered a 15 × 9 home at 132 × 36 and a one-cell marker at 85 × 24. This does not establish a live owner entry action from the new marker. Generation of ordinary shop addresses, dense scene selection, exact visual fidelity, live travel through this new art and full release qualification remain open.

The local R3 art brief dated December 21 informed the fitting, interaction and test plan. It is a reference document, not a live Dot confirmation. Historical probes include original workspace-relative paths. To exercise the portable parts run `node prototype/night_test.cjs`, `node projection_check.cjs` and, to rebuild the offline demo, `python prototype/night.py`. The scripts need local Node or Python only. No player save is required.
