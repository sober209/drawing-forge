"""从仓库内字体生成界面字形子集。仅开发时运行，需 fonttools。"""
from pathlib import Path

from fontTools import subset

ROOT = Path(__file__).resolve().parents[1]
text = "".join(
    path.read_text(encoding="utf-8")
    for folder in (ROOT / "ui", ROOT / "forge", ROOT / "tests")
    for path in folder.iterdir()
    if path.suffix in {".py", ".html", ".js", ".css"}
)
text += (ROOT / "app.py").read_text(encoding="utf-8")
options = subset.Options()
options.flavor = "woff"
options.name_IDs = ["*"]
font = subset.load_font(str(ROOT / "assets" / "SourceHanSansCN-Regular.otf"), options)
subsetter = subset.Subsetter(options=options)
subsetter.populate(text=text, unicodes=list(range(32, 127)))
subsetter.subset(font)
# The source license reserves "Source" for the original font family.
names = {1: "Forge UI CN", 2: "Regular", 3: "Forge UI CN Regular",
         4: "Forge UI CN Regular", 6: "ForgeUI-CN-Regular",
         16: "Forge UI CN", 17: "Regular"}
for record in font["name"].names:
    if record.nameID in names:
        record.string = names[record.nameID].encode(record.getEncoding())
if "CFF " in font:
    cff = font["CFF "].cff
    cff.fontNames = ["ForgeUI-CN-Regular"]
    cff.topDictIndex[0].FamilyName = "Forge UI CN"
    cff.topDictIndex[0].FullName = "Forge UI CN Regular"
subset.save_font(font, str(ROOT / "assets" / "ForgeUI-CN.woff"), options)
