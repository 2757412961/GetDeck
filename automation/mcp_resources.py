"""Collect only regular MCP resources; never follow dependency links into a checkout."""
import os
import stat
from pathlib import Path


def collect_mcp_resources(root):
    root = Path(root)
    mcp = root / "automation/mcp"
    if not (mcp / "node_modules/ygocdb-mcp-server/dist/index.js").is_file():
        raise RuntimeError("Run npm ci --prefix automation/mcp --ignore-scripts before building.")
    data = []
    for directory, dirs, files in os.walk(mcp / "node_modules"):
        dirs[:] = [name for name in dirs if name != ".bin"]
        for name in dirs + files:
            path = Path(directory) / name
            attributes = path.lstat()
            if path.is_symlink() or getattr(attributes, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                raise ValueError(f"MCP dependency link or junction cannot be packaged: {path}")
        for name in files:
            path = Path(directory) / name
            data.append((str(path), path.parent.relative_to(root).as_posix()))
    for name in ("worker.mjs", "package.json"):
        data.append((str(mcp / name), "automation/mcp"))
    return data
