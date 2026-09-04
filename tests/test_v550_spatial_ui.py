"""Static and small-Node safety gates for the WESPACE-1.0 map branch."""
from __future__ import annotations

import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
UI = ROOT / "companion_ui"
JS = (UI / "app.js").read_text(encoding="utf-8")
CSS = (UI / "app.css").read_text(encoding="utf-8")


class SpatialMapUiTests(unittest.TestCase):
    def test_authoritative_branch_is_explicit_and_legacy_renderer_survives(self) -> None:
        self.assertIn('contract === "WESPACE-1.0"', JS)
        self.assertIn("function renderAuthoritativeMap", JS)
        self.assertIn("function renderMap(data)", JS)
        self.assertIn("drawMapTerrain(canvas, data, locations, px, py)", JS)
        self.assertIn("Current local map", JS)
        self.assertIn("map-location-list", JS)

    def test_authoritative_svg_is_only_assigned_to_an_image_source(self) -> None:
        spatial = JS[JS.index("function spatialSvgSource"):JS.index("function renderMap(data)")]
        self.assertIn('node("img", "authoritative-map-image")', spatial)
        self.assertIn("image.src = spatialSvgSource(activeMap)", spatial)
        for unsafe_sink in ("innerHTML", "outerHTML", "insertAdjacentHTML", "srcdoc", "DOMParser"):
            self.assertNotIn(unsafe_sink, spatial)
        self.assertIn("data:image/svg+xml", spatial)
        self.assertIn("encodeURIComponent(text)", spatial)

    def test_css_constrains_the_authoritative_artifact(self) -> None:
        self.assertIn(".authoritative-map-image", CSS)
        self.assertIn("object-fit: contain", CSS)
        self.assertIn("max-height: min(68dvh, 760px)", CSS)

    def test_map_contract_prefers_world_map_then_top_level_and_rejects_bad_inputs(self) -> None:
        node = shutil.which("node")
        if node is None:
            self.skipTest("Node.js is not installed")
        harness = r'''
const fs=require("fs"), source=fs.readFileSync(process.argv[1],"utf8");
function safeObject(value){return value&&typeof value==="object"&&!Array.isArray(value)?value:{}}
function safeArray(value){return Array.isArray(value)?value:[]}
const start=source.indexOf("function spatialSvgSource");
const end=source.indexOf("function renderAuthoritativeMap", start);
eval(source.slice(start,end));
const valid={world_map:{spatial:{contract:"WESPACE-1.0",regional:{svg_text:"<svg/>"}}}};
if(!spatialMapPayload(valid))throw Error("world_map spatial contract was rejected");
const top={spatial_map:{schema:"WESPACE-1.0",regional:{svg_data_url:"data:image/svg+xml,%3Csvg/%3E"}}};
if(!spatialMapPayload(top))throw Error("top-level spatial contract was rejected");
const invalid={spatial_map:{contract:"WESPACE-1.0",regional:{svg_data_url:"https://example.invalid/map.svg"}}};
if(spatialMapPayload(invalid))throw Error("external svg URL was accepted");
if(!spatialSvgSource({svg_text:"<svg>\u2603</svg>"}).startsWith("data:image/svg+xml"))throw Error("svg text did not become a data URL");
'''
        result = subprocess.run([node, "-e", harness, str(UI / "app.js")], capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
