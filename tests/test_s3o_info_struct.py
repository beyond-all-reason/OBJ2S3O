"""Tests for the standalone GLB color summary."""

import importlib.util
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "s3o_info_struct.py"
SPEC = importlib.util.spec_from_file_location("s3o_info_struct", SCRIPT)
INFO = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(INFO)


def make_glb(document, binary):
    encoded = json.dumps(document).encode("utf-8")
    encoded += b" " * (-len(encoded) % 4)
    binary += b"\x00" * (-len(binary) % 4)
    chunks = struct.pack("<I4s", len(encoded), b"JSON") + encoded
    chunks += struct.pack("<I4s", len(binary), b"BIN\x00") + binary
    return struct.pack("<4sII", b"glTF", 2, 12 + len(chunks)) + chunks


class ColorHistogramTests(unittest.TestCase):
    def test_cli_aggregates_meshes_and_normalized_rgb_and_rgba(self):
        # Two VEC4 bytes, then one VEC3 unsigned short, with aligned views.
        binary = bytes([0, 25, 255, 0, 255, 26, 128, 255])
        binary += struct.pack("<3H", 65535, 0, 32768)
        document = {
            "asset": {"version": "2.0"},
            "buffers": [{"byteLength": len(binary)}],
            "bufferViews": [{"buffer": 0, "byteLength": 8},
                            {"buffer": 0, "byteOffset": 8, "byteLength": 6}],
            "accessors": [
                {"bufferView": 0, "componentType": 5121, "normalized": True,
                 "count": 2, "type": "VEC4"},
                {"bufferView": 1, "componentType": 5123, "normalized": True,
                 "count": 1, "type": "VEC3"},
            ],
            "meshes": [
                {"primitives": [{"attributes": {"COLOR_0": 0}},
                                {"attributes": {}},
                                {"attributes": {"COLOR_0": 1}, "mode": 1}]},
            ],
            "nodes": [{"mesh": 0}, {"mesh": 0}],
            "scenes": [{"nodes": [0, 1]}],
        }
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "colors.glb"
            path.write_bytes(make_glb(document, binary))
            result = subprocess.run([sys.executable, str(SCRIPT), str(path)],
                                    capture_output=True, text=True, check=True)
        summary = json.loads(result.stdout)["color_0_histograms"]
        self.assertEqual(summary["vertex_count"], 3)
        self.assertEqual(summary["bin_edges"], [i / 10 for i in range(11)])
        self.assertEqual(summary["channels"]["r"], [1, 0, 0, 0, 0, 0, 0, 0, 0, 2])
        self.assertEqual(summary["channels"]["g"], [2, 1, 0, 0, 0, 0, 0, 0, 0, 0])
        self.assertEqual(summary["channels"]["b"], [0, 0, 0, 0, 0, 2, 0, 0, 0, 1])
        self.assertEqual(summary["channels"]["a"], [1, 0, 0, 0, 0, 0, 0, 0, 0, 2])

    def test_sparse_colors_without_base_buffer_view(self):
        binary = b"\x01\x00\x00\x00" + struct.pack("<4f", 0.2, 0.4, 0.6, 1.0)
        document = {
            "buffers": [{"byteLength": len(binary)}],
            "bufferViews": [{"buffer": 0, "byteLength": 1},
                            {"buffer": 0, "byteOffset": 4, "byteLength": 16}],
            "accessors": [{"componentType": 5126, "count": 2, "type": "VEC4",
                           "sparse": {"count": 1,
                                      "indices": {"bufferView": 0, "componentType": 5121},
                                      "values": {"bufferView": 1}}}],
            "meshes": [{"primitives": [{"attributes": {"COLOR_0": 0}}]}],
        }
        summary = INFO.glb_color_histograms(document, binary)
        self.assertEqual(summary["vertex_count"], 2)
        self.assertEqual(summary["channels"]["a"], [1, 0, 0, 0, 0, 0, 0, 0, 0, 1])
        self.assertEqual(summary["channels"]["r"][2], 1)

    def test_missing_colors_produce_empty_histograms(self):
        summary = INFO.glb_color_histograms({"meshes": [{"primitives": [{}]}]}, None)
        self.assertEqual(summary["vertex_count"], 0)
        self.assertTrue(all(bins == [0] * 10 for bins in summary["channels"].values()))


if __name__ == "__main__":
    unittest.main()
