# Nightwater • Visual targets and test shots

These are concept art assignments. Compare each with a capture of the same composition from a running build. Never load the target image as a playing surface. Use only present state. A screenshot can show composition, legibility and surface separation. Motion and timing require a live test.

| Shot | Fixed composition | What a build must prove |
|---|---|---|
| A • Crossing | Moon to the left of centre, teal river, amber inn right, red maples left, timber bridge across middle, lone cyan @ on the right approach. | Bridge meets both banks, deck blocks reflections, no gaps, readable @ and door. Inspect both bridge ends, doorway edges and the wheel. |
| B • Downpour | Same crossing, same camera and landmarks. Rain, rain shadows, window glow, glints and falling leaves. | No structural drift. Water behind the deck, dry arch beneath it, rain in front. Compare with A and with effects disabled. No new commands. |
| C • Ice | Side-on blue ice wall, one small ochre climber, taut rope, bright axe contact, transparent ice seams, darkness below. | At contact the planted axe and hand stay fixed while body weight follows. Fragments start at the impact. Rope remains attached. No simulated fracture without a valid outcome. |

## Visual review

### A • Clear crossing

![Generated reference of a river town, bridge and amber windows](targets/A-crossing.png)

Use this for the normal play hierarchy. Build the white edge of the bridge, its abutments and door gaps before spending texture on the trees. The single @ stands out because it has dark space around it. The repeated shingles in the concept are a dense texture target, not a requirement to draw every symbol at small zoom.

### B • Storm

![Generated variation of the crossing in rain](targets/B-rain.png)

The most useful difference is the broad reflection of the inn doorway. It leads the eye to the entrance. Limit its reach using the actual threshold, normal and wet material. Keep the rain layer behind the player marker. The pictures have minor structural differences, including small changes in the bridge and stalls. Never drive collision or hit testing from these images.

### C • Ice

![Generated side view of a climber, axe impact and aurora](targets/C-ice.png)

The negative space makes the rope and orange silhouette easy to follow. For a reproducible test, hold the axe contact in place, advance body weight, lag the scarf, and release a few fragments. Check that each boot has credible support. Avoid treating a painted crack as damage to the world.

All three are AI-generated concept images. B was generated as a variation of A. These are aspirational illustrations, not game captures or an asset atlas. The [offline viewer](compare.html) separates the actual earlier prototype from these three targets.

## Score a candidate

Use the [running sandbox baseline](prototype/World_Engine_Nightwater.png). Capture the same seed at minimum and normal view size with motion on and off. Save frame dimensions, seed, camera, build revision, frame number and timings. Compare direct glyphs with material shading. Have a viewer locate the player, safe crossing and inn door before reading a caption. Record time, false selections and wrong interpretations. Repeat after swapping the order and using another matched scene. A one-cell status must remain legible even if decorative texture vanishes.

**Critical gates.** Zero invented actions, private disclosures, duplicate commits or stale selections. Every legal target remains keyboard reachable. Decorative rain cannot change the simulation. Test a real crossing, a service interaction, a denied move and a save/reopen. Then measure which illustration improves recognition and which merely looks richer.

**Engine budget.** Draw a small readable motif at distance. Add texture only where cell area permits. A model-generated still may exceed achievable glyph density. Treat those differences as art direction, never as an engine benchmark.
