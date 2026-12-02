import sys
sys.path.insert(0, r"C:\Users\ASUS\Desktop\drawing-forge")
from forge import intake

# 1) 完整一句
c = intake.parse_plate_message("安装底板，长20厘米、宽12厘米、厚6毫米，四角通孔直径8毫米，孔心距边15毫米，Q235B，数量2")
print("1:", {k: (v.value, v.unit) for k, v in c.items()})
print("   缺:", intake.missing(c))
spec = intake.to_spec(c)
print("   spec:", spec)

# 2) 缺板厚 + 长没单位
c2 = intake.parse_plate_message("安装底板，长200、宽120，孔Ø8，孔心距边15，Q235B，数量2")
print("2: 缺 =", intake.missing(c2), "| 长单位状态 =", c2["length"].status)

# 3) 冲突
c3, conf = intake.merge(dict(c), {"thickness": intake.Cand(value=8.0, unit="mm", raw="8 毫米", source="CSV")})
print("3: 冲突 =", conf, "| 状态 =", c3["thickness"].status)
print("   选项 =", intake.conflict_options(c3["thickness"]))

# 4) 圆柱必须拒绝
try:
    intake.parse_plate_message("带中心孔的圆柱体，外径60，高100，中心通孔直径20")
    print("4: 没拒绝（错）")
except intake.UnsupportedError as e:
    print("4: 已拒绝 ->", str(e)[:24], "...")

# 5) CSV
csv_bytes = "length,width,thickness,hole_d,margin,material,qty,units\n200,120,6,8,15,Q235B,2,mm\n".encode()
c5 = intake.parse_plate_csv(csv_bytes)
print("5:", {k: v.value for k, v in c5.items()})

# 6) 改一个参数
c6 = dict(c)
c6["thickness"] = intake.Cand(value=8.0, unit="mm", raw="8 毫米", source="对话")
print("6: 改后 spec 板厚 =", intake.to_spec(c6)["thickness"], "| 原 =", spec["thickness"])
print("7: 依据摘要 =", intake.source_digest(c)[:60], "...")
