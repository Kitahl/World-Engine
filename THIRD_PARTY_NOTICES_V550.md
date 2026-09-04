# World Engine 5.5.0 — Third-Party Notices

World Engine 5.5.0 calls the public API of the following separately installed
Python packages. Their source is not copied into this repository.

## Mapwright 0.27.1

- Project: <https://github.com/sligara7/mapwright>
- Pinned release: `v0.27.1` / commit `e96e4d3`
- Package: <https://pypi.org/project/mapwright/0.27.1/>
- License: MIT
- Use: deterministic regional terrain, hydrology, biomes, terrain-routed roads,
  settlement plans, serialization, and SVG rendering.

Mapwright is pre-1.0. World Engine therefore records the exact package version
with every generated atlas and does not promise regeneration identity under a
different Mapwright version.

## NumPy 2.3.3

- Project: <https://github.com/numpy/numpy>
- Package: <https://pypi.org/project/numpy/2.3.3/>
- License: BSD-3-Clause (with separately identified licenses for bundled
  components in NumPy's own distribution)
- Use: Mapwright's numeric runtime.

## Rejected or reference-only projects

- Azgaar Fantasy Map Generator (MIT) and Red Blob Games `mapgen2`
  (Apache-2.0) were architectural references only; World Engine does not copy
  their source.
- TownGeneratorOS was not adopted because its GPL-3.0 license was not a fit for
  this integration.
- No Forgotten Realms or Sword Coast community geography dataset is bundled.
  Located datasets either lacked a permissive license or were restricted to
  non-commercial fan use.
