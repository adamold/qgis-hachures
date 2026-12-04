"""Build the ZIP accepted by the QGIS plugin installer."""
from configparser import ConfigParser
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

root = Path(__file__).resolve().parent
package = root / "hachure_relief"
meta = ConfigParser()
meta.read(package / "metadata.txt", encoding="utf-8")
version = meta["general"]["version"]
out = root / "dist" / ("hachure_relief-" + version + ".zip")
out.parent.mkdir(exist_ok=True)
with ZipFile(out, "w", ZIP_DEFLATED) as archive:
    archive.write(root / "LICENSE", package.name + "/LICENSE")
    for item in sorted(package.rglob("*")):
        if item.is_file() and item.suffix in {".py", ".txt", ".png", ".tif"}:
            archive.write(item, item.relative_to(root))
print(out)
