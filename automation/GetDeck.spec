from pathlib import Path
import shutil
import rapidocr
from PyInstaller.utils.hooks import collect_data_files, collect_submodules, copy_metadata
from automation.mcp_resources import collect_mcp_resources

root = Path(SPECPATH).parent
node = shutil.which("node")
if not node:
    raise RuntimeError("Install Node.js before building; node.exe is included in the release.")
ocr_root = Path(rapidocr.__file__).parent
for model in ("PP-OCRv6_det_small.onnx", "ch_ppocr_mobile_v2.0_cls_mobile.onnx", "PP-OCRv6_rec_small.onnx"):
    if not (ocr_root / "models" / model).is_file():
        raise RuntimeError(f"OCR model missing: {model}. Run python -c \"from rapidocr import RapidOCR; RapidOCR()\" first.")

datas = [(str(root / "public/best.onnx"), "public"),
         (str(root / "public/card_data.json"), "public"),
         (str(root / "core-wasm/pkg"), "core-wasm/pkg")]
datas += [(str(p), str(p.parent.relative_to(root))) for p in (root / "strategy").rglob("*")
          if p.suffix in (".mjs", ".json") and "tests" not in p.parts]

datas += collect_mcp_resources(root)
datas += collect_data_files("rapidocr") + copy_metadata("rapidocr")
node_license = Path(node).parent / "LICENSE"
if node_license.is_file(): datas.append((str(node_license), "runtime"))
hidden = collect_submodules("rapidocr", filter=lambda name:
    not any(f".inference_engine.{backend}" in name for backend in
            ("paddle", "pytorch", "openvino", "tensorrt", "mnn")))
a = Analysis([str(root / "automation/frozen_entry.py")], pathex=[str(root)],
             binaries=[(node, "runtime")], datas=datas, hiddenimports=hidden,
             excludes=["tkinter", "PyQt5", "PyQt6", "torch", "tensorflow", "paddle", "openvino", "tensorrt", "mnn",
                       "pandas", "pyarrow", "matplotlib", "IPython", "pytest", "scipy", "onnx"],
             noarchive=False)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="GetDeck", console=False,
          debug=False, strip=False, upx=False)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="GetDeck")
