"""OQA 路 鍑哄浘鍚庣殑鐙珛楠屾敹銆?

鎬濊矾鏉ヨ嚜 OmniCAD 鐨?evidence-driven OQA锛屼絾鏈変竴澶勪笉鍚岋細
瀹冪殑楠屾敹鍜屽浘鍏冪敓鎴愬湪鍚屼竴涓寘閲岋紝鎴戜滑鍧氭寔**璇诲浘浠ｇ爜鐙珛**鈥斺€?
鍥犱负"鑷繁鐢荤殑鍥捐嚜宸辫瀵?涓嶇畻璇佹嵁銆?

纭敊璇笉鍙楂樺垎鎶垫秷锛氫换浣曚竴鏉?FAIL锛岃繖寮犲浘灏变笉璇ヨ繘杞﹂棿銆?

v2 淇锛堜緷鎹?codex 璇勫锛夛細
  1. 娉曞叞涓嶅啀"鍙栧瓟寰勫钩鍧?鈥斺€旈€愬瓟姣斿锛屆?0/脴14 娣疯浼氱珛鍒绘毚闇诧紱
  2. PCD 浠?*澶栧渾鍦嗗績**涓哄熀鍑嗭紝鏁寸粍瀛斿钩绉昏兘琚煡鍑烘潵锛堟棫鐗堢敤瀛旂兢鑷韩涓績锛屾亽绛変簬 0 鍋忓樊锛夛紱
  3. 琛ュ悓蹇冨害銆佸潎甯冭搴︺€侀噸澶嶅瓟锛?
  4. 鏉垮帤鏀逛负绮剧‘鍖归厤銆屾澘鍘?6銆嶏紝涓嶅啀鐢?"6" 鍋氬瓙涓叉悳绱紱
  5. 鏁伴噺鐪熺殑姣斿锛岀己璇佹嵁绠楀け璐ヨ€屼笉鏄烦杩囷紱
  6. 鏀灦琛ヨ疆寤撳瓨鍦ㄦ€т笌"瀛旀槸鍚﹁惤鍦?L 褰㈡潗鏂欏唴"銆?
"""
from __future__ import annotations

from dataclasses import dataclass
from statistics import mean
import math

from .extract import Facts, _parse_title_block
from .schema import Manifest
from .tolerance import linear_tolerance, describe
from .tolerance import linear_tolerance, describe

TOL = 0.5          # mm锛屽浘绾歌〃杈剧殑绮惧害瓒冲锛涜繖鏄?鍙京鎶ょ殑瀹瑰樊"
TOL_POS = 1.0      # mm锛屽瓟浣嶅宸?
TOL_ANGLE_DEG = 0.5  # ????????GB/T 1804 ????????


@dataclass
class Check:
    name: str
    expected: str
    actual: str
    ok: bool
    severity: str = "hard"     # hard = 涓嶈繘杞﹂棿锛泂oft = 鎻愰啋

    def as_dict(self) -> dict:
        return {"妫€鏌ラ」": self.name, "瑕佹眰": self.expected,
                "瀹炴祴": self.actual, "缁撴灉": "閫氳繃" if self.ok else "涓嶉€氳繃",
                "绾у埆": "纭€? if self.severity == "hard" else "鎻愮ず"}


def _near(a: float, b: float, tol: float = TOL) -> bool:
    return abs(a - b) <= tol

def _tol(f: Facts, size: float, fallback: float) -> float:
    return linear_tolerance(f.tol_grade, size) or fallback


def _tol(f: Facts, size: float, fallback: float) -> float:
    value = linear_tolerance(f.tol_grade, size)
    return value if value is not None else fallback


def _outline_bbox(f: Facts):
    xs, ys = [], []
    for pl in f.polylines:
        if pl["layer"].upper() == "OUTLINE":
            xs += [p[0] for p in pl["points"]]
            ys += [p[1] for p in pl["points"]]
    for c in f.outline_circles():
        xs += [c["x"] - c["r"], c["x"] + c["r"]]
        ys += [c["y"] - c["r"], c["y"] + c["r"]]
    if not xs:
        return None
    return min(xs), min(ys), max(xs), max(ys)


def _hole_centers(f: Facts) -> list[tuple[float, float, float]]:
    """瀛旂殑鍦嗗績锛?*褰掍竴鍖栧埌杞粨涓績**銆?

    鍥惧湪 A3 鍥惧箙閲屾槸灞呬腑鎽嗘斁鐨勶紝鍧愭爣宸茬粡涓嶆槸浠ラ浂浠朵腑蹇冧负鍘熺偣锛?
    澶栭儴涓婁紶鐨?DXF 鏇存槸闅忎究鏀惧湪鍝€傛墍浠ヤ綅缃被妫€鏌ュ繀椤讳笌缁濆鍧愭爣鏃犲叧锛?
    鍙窡"瀛旂浉瀵硅疆寤撲腑蹇冨湪鍝?鏈夊叧銆?
    """
    bb = _outline_bbox(f)
    cx = (bb[0] + bb[2]) / 2 if bb else 0.0
    cy = (bb[1] + bb[3]) / 2 if bb else 0.0
    return [(c["x"] - cx, c["y"] - cy, c["r"] * 2) for c in f.hole_circles()]


def _title(f: Facts) -> dict[str, str]:
    """鏍囬鏍忔槸銆屽乏鏍囩 + 鍚屽熀绾块潬鍙崇殑鍊笺€嶃€?

    鏃у疄鐜版寜"鍑虹幇椤哄簭鍙栦笅涓€涓枃瀛?閰嶅锛屾爣棰樻爮涓€鍔犲瓧娈碉紙璁捐/鏍″/瀹℃牳/鐗堟湰锛?
    灏变細閰嶉敊銆傛敼鎴愮┖闂撮厤瀵癸細鍚屼竴涓?y 琛屻€佷綅浜庢爣绛惧彸渚с€亁 鏈€杩戠殑閭ｆ潯銆?
    """
    return _parse_title_block(f.texts)


def audit(m: Manifest, f: Facts) -> list[Check]:
    checks: list[Check] = []
    title = _title(f)
    texts = [t["content"].strip() for t in f.texts]
    holes = _hole_centers(f)

    # ---------- 閫氱敤锛氭爣棰樻爮 ----------
    if "闆朵欢鍚嶇О" in title:
        checks.append(Check("闆朵欢鍚嶇О", m.name, title["闆朵欢鍚嶇О"],
                            m.name in title["闆朵欢鍚嶇О"] or title["闆朵欢鍚嶇О"] in m.name))
    else:
        checks.append(Check("闆朵欢鍚嶇О", m.name, "鏍囬鏍忔湭鎵惧埌", False))

    if "鏉愭枡" in title:
        checks.append(Check("鏉愭枡", m.material, title["鏉愭枡"],
                            m.material.lower() in title["鏉愭枡"].lower()))
    else:
        checks.append(Check("鏉愭枡", m.material, "鏍囬鏍忔湭鎵惧埌", False))

    if "鏁伴噺" in title:
        try:
            act_qty = int(float(title["鏁伴噺"]))
            checks.append(Check("鏁伴噺", str(m.qty), str(act_qty), act_qty == m.qty))
        except ValueError:
            checks.append(Check("鏁伴噺", str(m.qty), title["鏁伴噺"], False))
    else:
        checks.append(Check("鏁伴噺", str(m.qty), "鏍囬鏍忔湭鎵惧埌", False))

    # ---------- 鍒嗛浂浠舵牳瀵?----------
    if m.part == "plate":
        checks += _audit_plate(m, f, holes, texts)
    elif m.part == "flange":
        checks += _audit_flange(m, f, holes)
    else:
        checks += _audit_bracket(m, f, holes)

    # ---------- 鍥剧焊鍗敓 ----------
    stray = [t for t in f.texts if t["layer"].upper() == "0"]
    checks.append(Check("鍥惧厓褰掑眰", "鏃犳父绂诲湪 0 灞傜殑鏂囧瓧", f"{len(stray)} 鏉?,
                        len(stray) == 0, "soft"))
    return checks


# ---------------------------------------------------------------- plate
def _audit_plate(m: Manifest, f: Facts, holes, texts) -> list[Check]:
    out: list[Check] = []
    bb = _outline_bbox(f)
    if bb:
        w, h = bb[2] - bb[0], bb[3] - bb[1]
        out.append(Check("鏉块暱", f"{m.length:g}", f"{w:.2f}", _near(w, m.length, _tol(f, m.length, TOL))))
        out.append(Check("鏉垮", f"{m.width:g}", f"{h:.2f}", _near(h, m.width, _tol(f, m.width, TOL))))
    else:
        out.append(Check("澶栧舰杞粨", "鐭╁舰", "鏈壘鍒?OUTLINE 鍥惧眰鍥惧厓", False))

    out.append(Check("瀛旀暟", str(len(m.holes)), str(len(holes)),
                     len(holes) == len(m.holes)))

    exp_d = sorted({round(h.d, 2) for h in m.holes})
    act_d = sorted({round(x[2], 2) for x in holes})
    out.append(Check("瀛斿緞", " / ".join(f"脴{d:g}" for d in exp_d),
                     " / ".join(f"脴{d:g}" for d in act_d), exp_d == act_d))

    missing = [f"({h.x:g},{h.y:g})" for h in m.holes
               if not any(_near(h.x, x, TOL_POS) and _near(h.y, y, TOL_POS) for x, y, _ in holes)]
    out.append(Check("瀛斾綅", f"{len(m.holes)} 涓綅缃?,
                     "鍏ㄩ儴鍛戒腑" if not missing else "缂哄け " + " ".join(missing), not missing))

    # 鏉垮帤锛氱簿纭尮閰嶃€屾澘鍘?6銆嶏紝涓嶇敤瀛愪覆
    thick_ok = any(t in (f"鏉垮帤 {m.thickness:g}", f"鍘氬害 {m.thickness:g}") for t in texts)
    out.append(Check("鏉垮帤鏍囨敞", f"鏉垮帤 {m.thickness:g}", "宸叉爣娉? if thick_ok else "缂哄け",
                     thick_ok, "soft"))
    return out


# ---------------------------------------------------------------- flange
def _audit_flange(m: Manifest, f: Facts, holes) -> list[Check]:
    out: list[Check] = []
    oc = f.outline_circles()
    if len(oc) < 2:
        out.append(Check("娉曞叞杞粨", "澶栧渾 + 鍐呭瓟", f"鍙壘鍒?{len(oc)} 涓疆寤撳渾", False))
        return out

    outer = max(oc, key=lambda c: c["r"])
    inner = min(oc, key=lambda c: c["r"])
    out.append(Check("澶栧緞", f"脴{m.od:g}", f"脴{outer['r'] * 2:.2f}",
                     _near(outer["r"] * 2, m.od, _tol(f, m.od, TOL))))
    out.append(Check("鍐呭瓟", f"脴{m.id:g}", f"脴{inner['r'] * 2:.2f}",
                     _near(inner["r"] * 2, m.id, _tol(f, m.id, TOL))))

    # 鍚屽績搴?
    center_off = math.hypot(outer["x"] - inner["x"], outer["y"] - inner["y"])
    out.append(Check("鍐呭鍦嗗悓蹇?, "0锛堝悓涓€鍦嗗績锛?, f"{center_off:.2f} mm",
                     center_off <= _tol(f, m.od, TOL)))

    out.append(Check("铻烘爴瀛旀暟", str(m.hole_n), str(len(holes)),
                     len(holes) == m.hole_n))
    if not holes:
        return out

    # 閫愬瓟鐩村緞锛氫笉鍐嶅彇骞冲潎
    bad_d = [f"({x:.0f},{y:.0f})脴{d:g}" for x, y, d in holes if not _near(d, m.hole_d, _tol(f, m.hole_d, TOL))]
    out.append(Check("铻烘爴瀛斿緞", f"脴{m.hole_d:g}",
                     "鍏ㄩ儴涓€鑷? if not bad_d else "寮傚父 " + " ".join(bad_d), not bad_d))

    # 閫愬瓟鍗婂緞锛氫互**杞粨涓績**锛坔oles 宸插綊涓€鍖栧埌 0,0锛変负鍩哄噯锛屾暣缁勫钩绉讳細琚姄鍒?
    radii = [math.hypot(x, y) for x, y, _ in holes]
    worst_i = max(range(len(radii)), key=lambda i: abs(radii[i] - m.pcd / 2))
    worst = radii[worst_i]
    wx, wy, _ = holes[worst_i]
    out.append(Check(
        "鍒嗗竷鍦?PCD", f"{m.pcd:g}锛堝崐寰?{m.pcd / 2:g}锛?,
        f"鏈€宸瓟 ({wx:.1f},{wy:.1f}) 鍗婂緞 {worst:.2f}",
        _near(worst, m.pcd / 2, _tol(f, m.pcd, TOL))))

    # 鍧囧竷瑙掑害
    if m.hole_n >= 3 and len(holes) >= 3:
        angles = sorted(math.degrees(math.atan2(y, x)) % 360
                        for x, y, _ in holes)
        gaps = [(angles[(i + 1) % len(angles)] - angles[i]) % 360 for i in range(len(angles))]
        step = 360.0 / m.hole_n
        bad_gap = max(abs(g - step) for g in gaps)
        out.append(Check("瀛斿潎甯?, f"闂撮殧 {step:.1f}掳", f"鏈€澶у亸宸?{bad_gap:.2f}掳",
                         bad_gap <= TOL_ANGLE_DEG, "soft"))

    # 閲嶅瀛?
    dup = []
    for i in range(len(holes)):
        for j in range(i + 1, len(holes)):
            if math.hypot(holes[i][0] - holes[j][0], holes[i][1] - holes[j][1]) < m.hole_d / 2:
                dup.append(f"{i + 1}/{j + 1}")
    out.append(Check("閲嶅瀛?, "鏃?, "鏃? if not dup else "閲嶅 " + " ".join(dup), not dup))
    return out


# ---------------------------------------------------------------- bracket
def _audit_bracket(m: Manifest, f: Facts, holes) -> list[Check]:
    out: list[Check] = []
    bb = _outline_bbox(f)
    if not bb:
        out.append(Check("鏀灦杞粨", "L 褰㈠睍寮€鍥?, "鏈壘鍒?OUTLINE 鍥惧眰鍥惧厓", False))
    else:
        w, h = bb[2] - bb[0], bb[3] - bb[1]
        out.append(Check("鏀灦闀?, f"{m.length:g}", f"{w:.2f}", _near(w, m.length, _tol(f, m.length, TOL))))
        out.append(Check("鏀灦瀹?, f"{m.width:g}", f"{h:.2f}", _near(h, m.width, _tol(f, m.width, TOL))))

    out.append(Check("瀛旀暟", str(len(m.holes)), str(len(holes)),
                     len(holes) == len(m.holes)))

    # 瀛斿繀椤昏惤鍦?L 褰㈡潗鏂欏唴锛堢敤 manifest 鐨勫嚑浣曪紝妫€鏌?鍥剧焊鏈韩鍚堜笉鍚堢悊"锛?
    outside = [f"({x:.0f},{y:.0f})" for x, y, _ in holes if not m._inside(x, y, pad=0.0)]
    out.append(Check("瀛斿湪鏉愭枡鍐?, "鍏ㄩ儴钀藉湪 L 褰㈣吙鍐?,
                     "鍏ㄩ儴鍦ㄥ唴" if not outside else "鎮┖ " + " ".join(outside), not outside))
    return out


def summary(checks: list[Check], facts: Facts | None = None) -> dict:
    hard = [c for c in checks if c.severity == "hard"]
    failed = [c for c in checks if not c.ok]
    hard_failed = [c for c in hard if not c.ok]
    score = 100.0 if not checks else round(100.0 * sum(c.ok for c in checks) / len(checks), 1)
    return {
        "妫€鏌ラ」": len(checks),
        "閫氳繃": len(checks) - len(failed),
        "涓嶉€氳繃": len(failed),
        "纭€ч敊璇?: len(hard_failed),
        "寰楀垎": score,
        "缁撹": ("妫€鏌ユ湭閫氳繃锛堝瓨鍦ㄧ‖鎬ч敊璇級" if hard_failed
                 else "瀛樺湪鎻愮ず锛屾湭鍙戠幇纭€ч敊璇? if failed
                 else "鏈妫€鏌ュ叏閮ㄩ€氳繃"),
        "鏈鐩栭」": "鍑稿彴/鍊掕/鍏樊/琛ㄩ潰绮楃硻搴?涓夌淮瑁呴厤鈥斺€斿綋鍓嶇増鏈笉鏀寔锛屾姤鍛婁腑涓嶅緱瑙嗕负宸查獙鏀?,
    }

