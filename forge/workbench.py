"""Evidence-backed conversation state, reference images and immutable CAD versions.

No model or renderer is called here. Unknown requirements block confirmation.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import io
import json
import math
import re
import uuid
import warnings
import zipfile

from PIL import Image, UnidentifiedImageError

from . import intake
from .schema import Manifest, ManifestError

FEATURES = tuple(dict.fromkeys((*intake.UNSUPPORTED, "长槽", "腰型孔", "腰形孔", "槽孔", "开槽", "圆角", "倒角",
                              "自由轮廓", "异形", "阵列", "中心孔", "不等径", "异径", "公差", "粗糙度",
                              "热处理", "表面处理", "法兰", "支架", "圆板", "三维", "3D")))
REVISION = r"改为|改成|修改为|调整为|更改为|变成|以.+为准"
META = r"(?:请问)?(?:现在|我们|我)?(?:还)?(?:缺什么|缺哪些|缺啥|需要补充什么|下一步|还有什么|继续|谢谢|好的|好|可以|明白|还缺什么|还有哪些未确认|尺寸够了吗)[？?！!。\s]*"
UNIT = r"毫米|厘米|mm|cm|米|m"
GLOBAL_UNIT = re.compile(r"(?:单位(?:都|均)?(?:为|是)?|都(?:是|用)|均为|一律(?:为)?)[\s:：]*(毫米|厘米|mm|cm|米|m)(?![a-zA-Z])", re.I)
NUMBER = r"[-+]?\d+(?:\.\d+)?"
EDGE_RELATION = r"(?:每个)?孔(?:心|中心)到相邻两边(?:的)?(?:距离|边距)?"
EQUAL_EDGE = EDGE_RELATION + r"(?:均|都)?(?:相同|一致)"
LAYOUT_PHRASE = (r"四角(?:各\s*(?:一个|1个|一|1))?"
                 r"(?:直径\s*\d+(?:\.\d+)?\s*(?:毫米|厘米|mm|cm|米|m)\s*的)?"
                 r"(?:等径|相同直径)?通孔")


def _supported_spans(text, has_layout):
    spans = [m.span() for m in re.finditer(LAYOUT_PHRASE, text)]
    if has_layout:
        spans.extend(m.span() for m in re.finditer(EQUAL_EDGE + r"(?=$|[，,。；;！!？?])", text))
    return spans


def _residual(text, spans):
    residual = list(text)
    for start, end in spans:
        residual[start:end] = " " * (end - start)
    residual = "".join(residual)
    residual = re.sub(r"(?:我想(?:要)?|我要|请生成|请帮我(?:做|画)?|请做|做一块|一块|一个|矩形|安装底板|安装板|底板|平板|板件|材料|采用|使用|要求|尺寸|参数|另外|还要|以及|和|与|且|是|为|的|都|均|改为|改成|修改为|调整为|更改为|以|为准)", "", residual)
    return re.sub(r"[\s，,。；;：:、（）()！!？?]+", "", residual)


def _now():
    return datetime.now(timezone.utc).isoformat()


def _id():
    return uuid.uuid4().hex


def _canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def _hash(value):
    return hashlib.sha256(_canonical(value)).hexdigest()


def new_workspace():
    return dict(session_id=_id(), revision=0, messages=[], draft={}, conflicts={}, issues=[],
                attachments=[], versions=[], layout=None, asked=None, events=[])


def _event(state, action, **details):
    state["events"].append(dict(action=action, at=_now(), revision=state["revision"], **details))


def _issue(state, text, evidence, turn_id):
    if any(i["status"] == "open" and i["text"] == text and i["evidence"] == evidence for i in state["issues"]):
        return
    state["issues"].append(dict(id=_id(), text=text, evidence=evidence, turn_id=turn_id,
                                status="open", reason=""))


def _same(a, b):
    if a.status == "unit_missing" and b.status == "unit_missing":
        return re.findall(NUMBER, a.raw) == re.findall(NUMBER, b.raw)
    return (a.value, a.unit, a.status) == (b.value, b.unit, b.status)


def _merge(state, field, values, text, turn):
    # Same quotation, same turn: explicit deterministic evidence wins over an
    # extractor merely overlooking its unit. Never collapse distinct quotations.
    known = {v.raw for v in values if v.status == "ok"}
    values = [v for v in values if not (v.status == "unit_missing" and v.raw in known)]
    unique = []
    for value in values:
        value = deepcopy(value)
        value.source = f"对话 / {turn}"
        duplicate = next((i for i, c in enumerate(unique) if _same(value, c)), None)
        if duplicate is None:
            unique.append(value)
        elif value.extractor.startswith("DeepSeek"):
            unique[duplicate] = value
    if not unique:
        return
    old = state["draft"].get(field)
    old_choices = state["conflicts"].get(field, [old] if old else [])
    # Explicit replacement only applies across turns, never to contradictory values in one turn.
    if len(unique) == 1 and re.search(REVISION, unique[0].raw):
        _event(state, "explicit_revision", field=field,
               before=[c.as_dict() for c in old_choices], after=unique[0].as_dict(), turn_id=turn)
        state["draft"][field] = unique[0]
        state["conflicts"].pop(field, None)
        return
    combined = list(old_choices)
    for value in unique:
        if not any(_same(value, c) for c in combined):
            # A known unit for the very same previously unitless statement is clarification.
            if len(combined) == 1 and combined[0].status == "unit_missing" and value.status == "ok":
                before = combined[0]
                numbers = re.findall(NUMBER, before.raw)
                if numbers and math.isclose(float(numbers[-1]), value.value):
                    _event(state, "unit_clarification", field=field, before=before.as_dict(), after=value.as_dict())
                    combined = [value]
                    continue
            combined.append(value)
    if len(combined) == 1:
        state["draft"][field] = combined[0]
        state["conflicts"].pop(field, None)
    else:
        state["conflicts"][field] = combined
        marker = intake.Cand(raw="；".join(c.raw for c in combined), source=f"对话 / {turn}", status="conflict")
        marker._conflict = {str(i): c for i, c in enumerate(combined)}
        state["draft"][field] = marker


def _rule_values(text, global_unit):
    values, spans = {}, []
    patterns = dict(intake._PAT)
    patterns["margin"] = (r"(?:孔心距边|孔中心距边|距边|边距|" + EDGE_RELATION + r"(?:均|都)?)\s*[:：]?\s*"
                          + intake._NUM + r"\s*" + intake._UNIT + r"?")
    patterns["hole_d"] = patterns["hole_d"].replace("四角通孔直径|", "四角通孔直径|(?<=四角各一个)直径|")
    for field, pattern in patterns.items():
        pattern = pattern.replace(r"\s*[:：]?\s*", r"\s*(?:[:：=]|改为|改成|修改为|调整为|更改为|变成|是|为)?\s*", 1)
        pattern = pattern.replace(r"(\d+(?:\.\d+)?)", f"({NUMBER})")
        for match in re.finditer(pattern, text, re.I):
            number, unit = float(match.group(1)), (match.group(2) or "").lower()
            unknown = intake.UNKNOWN_LENGTH_UNIT.match(text, match.end())
            if unknown:
                values.setdefault(field, []).append(intake.Cand(
                    unit=unknown.group(1), raw=text[match.start():unknown.end()],
                    status="unit_unknown", extractor="本地规则"))
                spans.append((match.start(), unknown.end()))
                continue
            if not unit and global_unit:
                unit = global_unit.group(1).lower()
            candidate = intake.Cand(value=intake.to_mm(number, unit) if unit else None,
                                    unit="mm" if unit else "", raw=match.group(),
                                    status="ok" if unit else "unit_missing", extractor="本地规则")
            values.setdefault(field, []).append(candidate)
            spans.append(match.span())
    for match in re.finditer(intake._MATERIAL, text, re.I):
        # Avoid interpreting the prefix of 3040 mm or 45.5 as a material grade.
        if (match.start() and text[match.start()-1].isdigit()) or (match.end() < len(text) and text[match.end()] in "0123456789."):
            continue
        if any(start <= match.start() and match.end() <= end for start, end in spans):
            continue
        values.setdefault("material", []).append(intake.Cand(value=match.group(), raw=match.group(), extractor="本地规则"))
        spans.append(match.span())
    for match in re.finditer(r"(?:数量|共)\s*(?:[:：=]|改为|改成|是|为)?\s*(" + NUMBER + r")\s*(?:件|个|pcs)?", text, re.I):
        value = float(match.group(1))
        values.setdefault("qty", []).append(intake.Cand(value=int(value) if value.is_integer() else value,
                                                         raw=match.group(), extractor="本地规则"))
        spans.append(match.span())
    return values, spans


def _layout(text):
    if re.search(r"(?:不要|不是|不做|取消|去掉).*(?:四角|通孔)|非四角|盲孔|沉孔", text):
        return False
    return bool(re.search(LAYOUT_PHRASE, text)
                or ("四角各" in text and "通孔" in text and re.search(r"(?:一个|1个|一孔|1孔|等径)", text)))


def _followup(state):
    missing = intake.missing(state["draft"])
    state["asked"] = missing[0] if missing else None
    if state["conflicts"]:
        return "有参数不一致，请先选择实际采用的值；两个说法都会保留为依据。"
    if any(i["status"] == "open" for i in state["issues"]):
        return "我已保留尚未落实的要求。请继续明确，或在本版不需要时填写原因撤回；不会自动省略后出图。"
    if missing:
        return intake.question(missing[0])
    if not state["layout"]:
        state["asked"] = "layout"
        return "请明确：是否为四角各一个等径通孔，且每个孔心到相邻两边的距离相同？"
    problems = blockers(state)
    if problems:
        return "参数还需调整：" + "；".join(problems)
    return "参数和四角等径通孔布局已整理，请核对原文依据。只有你确认后才会生成并独立回读。"


def submit(state, text, candidates=None, error=None, pending=None):
    text = (text or "").strip()
    if not text or len(text) > 4000:
        raise intake.IntakeError("每条需求请输入 1 到 4000 字。")
    if sum(m["role"] == "user" for m in state["messages"]) >= 40:
        raise intake.IntakeError("本会话已达 40 轮，请下载版本归档后开启新会话。")
    turn = f"T{1 + sum(m['role'] == 'user' for m in state['messages'])}"
    state["revision"] += 1
    state["messages"].append(dict(id=turn, role="user", text=text))
    if error:
        _issue(state, "本条需求尚未处理：" + str(error), text, turn)
        reply = "本次整理失败，之前的参数已保留。本条作为未处理要求保留，不能按旧参数直接确认。"
    else:
        unit = GLOBAL_UNIT.search(text)
        values, spans = _rule_values(text, unit)
        if candidates is not None:
            for field, cand in candidates.items():
                if field not in intake.FIELDS or not isinstance(cand, intake.Cand) or not cand.raw or cand.raw not in text:
                    _issue(state, "模型候选缺少有效原文依据，需重新说明", text, turn)
                    continue
                values.setdefault(field, []).append(cand)
                start = text.find(cand.raw)
                spans.append((start, start + len(cand.raw)))
        # A bare numeric answer is meaningful only in the context of the last explicit question.
        asked = state.get("asked")
        bare = re.fullmatch(r"(" + NUMBER + r")\s*(" + UNIT + r")?[。\s]*", text, re.I)
        if not values and bare and asked in intake.FIELDS and asked != "material" and not (asked == "qty" and bare.group(2)):
            number, u = float(bare.group(1)), (bare.group(2) or "").lower()
            values[asked] = [intake.Cand(value=(int(number) if number.is_integer() else number) if asked == "qty"
                                         else intake.to_mm(number, u) if u else None,
                                         unit="" if asked == "qty" else "mm" if u else "",
                                         status="ok" if asked == "qty" or u else "unit_missing",
                                         raw=text, extractor="本地规则 / 上轮明确追问")]
            spans.append((0, len(text)))
        if unit:
            spans.append(unit.span())
            for field, cand in list(state["draft"].items()):
                if field not in intake.LENGTH_FIELDS or cand.status != "unit_missing" or field in values:
                    continue
                nums = re.findall(NUMBER, cand.raw)
                if not nums:
                    continue
                updated = deepcopy(cand)
                updated.value, updated.unit, updated.status = intake.to_mm(float(nums[-1]), unit.group(1).lower()), "mm", "ok"
                updated.raw += "；单位依据：" + text
                _event(state, "global_unit_confirmation", field=field, before=cand.as_dict(), after=updated.as_dict(), turn_id=turn)
                state["draft"][field] = updated
        for field, proposed in values.items():
            _merge(state, field, proposed, text, turn)
        if _layout(text):
            state["layout"] = f"{turn}：{text}"
            # Layout and diameter quotations may overlap ("通孔直径8毫米").
            # Consume spans from the original text before erasing either quotation.
            spans.extend(m.span() for m in re.finditer(r"四角(?:各\s*(?:一个|1个|一|1))?(?:等径|相同直径)?通孔", text))
            _event(state, "explicit_layout", evidence=text, turn_id=turn)
        elif asked == "layout" and re.fullmatch(r"是|是的|确认|没错|对|对的", text):
            state["layout"] = f"{turn}：用户确认上轮四角各一个等径通孔及等边距追问，答复「{text}」"
            spans.append((0, len(text)))
        elif re.search(r"不要四角|不是四角|取消四角|非四角", text):
            state["layout"] = None
        spans.extend(_supported_spans(text, bool(state["layout"])))
        # Recover only old residual false alarms that deterministic parsing can
        # now account for completely. Unsupported features remain blocking.
        for issue in state["issues"]:
            if issue["status"] != "open" or not issue["text"].startswith("尚未明确如何落实"):
                continue
            evidence = issue["evidence"]
            _, old_spans = _rule_values(evidence, GLOBAL_UNIT.search(evidence))
            old_spans.extend(_supported_spans(evidence, bool(state["layout"])))
            if not _residual(evidence, old_spans):
                issue.update(status="resolved", reason="原文已由受支持的参数及布局规则完整识别")
                _event(state, "supported_requirement_resolved", issue_id=issue["id"], turn_id=turn)
        for feature in FEATURES:
            if feature.casefold() not in text.casefold():
                continue
            if re.search(r"(?:不要|不需要|取消|去掉|撤回)\s*(?:这|那)?(?:个|条|项)?\s*" + re.escape(feature), text, re.I):
                for issue in state["issues"]:
                    if issue["status"] == "open" and feature.casefold() in issue["evidence"].casefold():
                        issue.update(status="withdrawn", reason=text)
                        _event(state, "explicit_text_withdrawal", issue_id=issue["id"], reason=text, turn_id=turn)
                spans.extend(m.span() for m in re.finditer(re.escape(feature), text, re.I))
            else:
                _issue(state, f"尚不支持的要求：{feature}", text, turn)
        for match in re.finditer(r"(?:孔数\s*[:：]?\s*|(?:共|总共)?\s*)(\d+|[一二两三四五六七八九十]+)\s*(?:个|处)?(?:通|安装|螺栓)?孔", text):
            if re.search(r"(?:各|每角|每个角)\s*$", text[:match.start()]):
                continue
            if match.group(1) not in ("4", "四"):
                _issue(state, "孔数或布局尚不支持，不能自动转为四角四孔", match.group(), turn)
        for match in re.finditer(r"孔数\s*[:：]?\s*(\d+|[一二两三四五六七八九十]+)", text):
            if match.group(1) not in ("4", "四"):
                _issue(state, "孔数尚不支持，不能自动转为四孔", match.group(), turn)
        for quote in pending or []:
            if not isinstance(quote, str) or not quote.strip() or quote not in text:
                _issue(state, "模型待解决项缺少原文依据，需重新说明", text, turn)
            else:
                quote_spans = [(max(0, a - text.find(quote)), min(len(quote), b - text.find(quote)))
                               for a, b in spans if a < text.find(quote) + len(quote) and b > text.find(quote)]
                if _residual(quote, quote_spans):
                    _issue(state, "仍需落实的要求：" + quote, quote, turn)
        # Keep unconsumed text visible rather than assume a complete drawing description.
        residual = _residual(text, spans)
        residual = re.sub(r"四角(?:各\s*(?:一个|1个|一|1))?(?:等径|相同直径)?通孔|四角各一个(?:直径)?(?:的)?通孔", "", residual)
        residual = re.sub(r"(?:我想(?:要)?|我要|请帮我(?:做|画)?|请做|做一块|一块|一个|矩形|安装底板|安装板|底板|平板|板件|材料|采用|使用|要求|尺寸|参数|另外|还要|以及|和|与|是|为|的|都|均|改为|改成|修改为|调整为|更改为|以|为准)", "", residual)
        residual = re.sub(r"[\s，,。；;：:、（）()！!？?]+", "", residual)
        # Explicit unsupported items already have their own issue and evidence.
        for feature in sorted(FEATURES, key=len, reverse=True):
            residual = re.sub(re.escape(feature), "", residual, flags=re.I)
        residual = re.sub(r"(?:不要|不需要|取消|去掉|撤回)|(?:[一二两三四五六七八九十]+|\d+)(?:条|个|处|项)", "", residual)
        if residual and not re.fullmatch(META, text):
            _issue(state, "尚未明确如何落实，请补充或明确撤回：" + residual[:100], text, turn)
        reply = _followup(state)
    state["messages"].append(dict(id=f"A-{turn}", role="assistant", text=reply))
    _event(state, "user_message", turn_id=turn)


def resolve_conflict(state, field, index):
    choices = state["conflicts"].get(field)
    if not choices or isinstance(index, bool) or not isinstance(index, int) or not 0 <= index < len(choices):
        raise intake.IntakeError("请选择有效的冲突候选。")
    selected = deepcopy(choices[index])
    state["revision"] += 1
    state["draft"][field] = selected
    del state["conflicts"][field]
    _event(state, "human_conflict_resolution", field=field, selected=selected.as_dict(),
           options=[c.as_dict() for c in choices])
    state["messages"].append(dict(id=_id(), role="assistant", text=_followup(state)))


def withdraw_issue(state, issue_id, reason):
    reason = (reason or "").strip()
    issue = next((i for i in state["issues"] if i["id"] == issue_id and i["status"] == "open"), None)
    if not reason or len(reason) > 1000 or issue is None:
        raise intake.IntakeError("请为仍待解决的要求填写 1 到 1000 字的明确撤回原因。")
    state["revision"] += 1
    issue.update(status="withdrawn", reason=reason)
    _event(state, "human_withdrawal", issue_id=issue_id, reason=reason)
    state["messages"].append(dict(id=_id(), role="assistant", text=_followup(state)))


def add_attachment(state, data, name):
    if not isinstance(data, bytes) or not data or len(data) > 5 * 1024 * 1024:
        raise intake.IntakeError("图片不能为空，且每张不能超过 5 MB。")
    digest = hashlib.sha256(data).hexdigest()
    if any(a["sha256"] == digest for a in state["attachments"]):
        return
    if len(state["attachments"]) >= 3:
        raise intake.IntakeError("本会话最多保存 3 张参考图，请先移除不需要的图片。")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(data)) as image:
                fmt = image.format
                if fmt not in ("PNG", "JPEG", "WEBP") or image.width * image.height > 16_000_000:
                    raise intake.IntakeError("只支持 PNG/JPEG/WEBP，图片不能超过 1600 万像素。")
                if getattr(image, "n_frames", 1) != 1:
                    raise intake.IntakeError("请上传单张静态草图，不支持动画。")
                image.verify()
            with Image.open(io.BytesIO(data)) as image:
                image.load()
    except intake.IntakeError:
        raise
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError, Image.DecompressionBombError, Image.DecompressionBombWarning):
        raise intake.IntakeError("图片内容无效或已损坏，请重新导出 PNG/JPEG/WEBP。") from None
    state["revision"] += 1
    state["attachments"].append(dict(id=_id(), name=str(name)[:180], mime={"PNG": "image/png", "JPEG": "image/jpeg", "WEBP": "image/webp"}[fmt],
                                     sha256=digest, data=data))
    _event(state, "reference_added", sha256=digest, name=str(name)[:180])


def remove_attachment(state, attachment_id):
    image = next((a for a in state["attachments"] if a["id"] == attachment_id), None)
    if image is None:
        raise intake.IntakeError("参考图已不存在。")
    state["revision"] += 1
    state["attachments"].remove(image)
    _event(state, "reference_removed", sha256=image["sha256"], name=image["name"])


def blockers(state):
    problems = []
    for field in intake.missing(state["draft"]):
        candidate = state["draft"].get(field)
        reason = "存在冲突" if field in state["conflicts"] else "缺单位" if candidate and candidate.status == "unit_missing" else "待补充"
        problems.append(f"{intake.LABEL[field]}{reason}")
    if not state["layout"]:
        problems.append("请明确四角各一个等径通孔及相同孔心边距")
    if any(i["status"] == "open" for i in state["issues"]):
        problems.append("仍有未落实要求，不能省略后生成")
    qty = state["draft"].get("qty")
    if qty and qty.status == "ok" and (isinstance(qty.value, bool) or not isinstance(qty.value, (int, float))
                                      or not math.isfinite(qty.value) or qty.value != int(qty.value) or not 1 <= qty.value <= 999):
        problems.append("数量必须是 1 到 999 的整数，不能四舍五入")
    if not intake.missing(state["draft"]) and not problems:
        try:
            Manifest.from_dict(intake.to_spec(state["draft"]))
        except (intake.IntakeError, ManifestError, TypeError, ValueError) as error:
            problems.append(f"几何参数检查未通过：{error}")
    return problems


def edit_field(state, field, value):
    """Apply an explicit human correction to the confirmation draft."""
    if field not in intake.FIELDS:
        raise intake.IntakeError("确认单包含未知参数。")
    raw = str(value).strip()
    if not raw:
        raise intake.IntakeError(f"{intake.LABEL[field]}不能为空。")
    if field == "material":
        if len(raw) > 80:
            raise intake.IntakeError("材料名称过长。")
        actual, unit = raw, ""
    else:
        try:
            actual = float(raw)
        except ValueError:
            raise intake.IntakeError(f"{intake.LABEL[field]}需要填写数字。") from None
        if not math.isfinite(actual) or actual <= 0:
            raise intake.IntakeError(f"{intake.LABEL[field]}必须是正数。")
        if field == "qty":
            if actual != int(actual) or actual > 999:
                raise intake.IntakeError("数量必须是 1 到 999 的整数。")
            actual, unit = int(actual), ""
        else:
            unit = "mm"
    old = state["draft"].get(field)
    if old and old.status == "ok" and old.value == actual:
        return
    state["revision"] += 1
    state["draft"][field] = intake.Cand(value=actual, unit=unit, raw=f"人工确认：{raw}{unit}",
                                       source="人工填写", status="ok")
    state["conflicts"].pop(field, None)
    _event(state, "field_edited", field=field, before=old.as_dict() if old else None,
           after=state["draft"][field].as_dict())


def make_confirmation(state, image_ack=False):
    problems = blockers(state)
    if problems or (state["attachments"] and not image_ack):
        raise intake.IntakeError("；".join(problems or ["请确认图片仅作参考，文字参数已完整描述本版形状"]))
    snapshot = dict(session_id=state["session_id"], revision=state["revision"], confirmed_at=_now(),
                    spec=intake.to_spec(state["draft"]), fields={k: c.as_dict() for k, c in state["draft"].items()},
                    messages=state["messages"], attachments=[{k: v for k, v in a.items() if k != "data"} for a in state["attachments"]],
                    issues=state["issues"], events=state["events"], layout=state["layout"], image_ack=bool(image_ack),
                    confirmation="用户已逐项核对参数、孔布局及原文依据，并明确确认生成本版；图片不作为尺寸来源。")
    snapshot = deepcopy(snapshot)
    snapshot["snapshot_sha256"] = _hash(snapshot)
    return snapshot


def record_version(state, confirmation, result):
    if len(state["versions"]) >= 8:
        raise intake.IntakeError("本会话已保存 8 个版本，请下载归档后开启新会话。")
    checked = deepcopy(confirmation)
    digest = checked.pop("snapshot_sha256", None)
    if (digest != _hash(checked) or confirmation["session_id"] != state["session_id"]
            or confirmation["revision"] != state["revision"] or blockers(state)):
        raise intake.IntakeError("需求快照已变化或失效，未保存版本。")
    if _canonical(confirmation["spec"]) != _canonical(intake.to_spec(state["draft"])):
        raise intake.IntakeError("确认依据与当前参数不一致，未保存版本。")
    if (not isinstance(result, dict) or not isinstance(result.get("manifest"), dict)
            or not isinstance(result.get("dxf"), bytes) or not result["dxf"]
            or not isinstance(result.get("png"), bytes) or not result["png"]
            or not isinstance(result.get("report"), str)
            or not isinstance(result.get("checks"), list) or not result["checks"] or not result.get("summary")):
        raise intake.IntakeError("生成及独立回读结果不完整，未保存版本。")
    try:
        matching = Manifest.from_dict(confirmation["spec"]).dump() == Manifest.from_dict(result["manifest"]).dump()
    except (ManifestError, TypeError, KeyError, ValueError):
        raise intake.IntakeError("图纸结果的参数结构无效，未保存版本。") from None
    if not matching:
        raise intake.IntakeError("图纸结果与本版确认参数不一致，未保存版本。")
    version = dict(id=f"V{len(state['versions']) + 1}", revision=state["revision"],
                   confirmation=deepcopy(confirmation), result=deepcopy(result),
                   dxf_sha256=hashlib.sha256(result["dxf"]).hexdigest())
    version["result"]["report"] += (f"\n\n## 需求版本绑定\n\n- 图纸版本：{version['id']}\n"
                                     f"- 会话：{state['session_id']}\n- 需求修订：{state['revision']}\n"
                                     f"- 确认快照 SHA-256：{digest}\n- 图纸 SHA-256：{version['dxf_sha256']}\n")
    state["versions"].append(version)
    return version


def archive_bytes(version):
    snapshot = deepcopy(version["confirmation"])
    digest = snapshot.pop("snapshot_sha256")
    if digest != _hash(snapshot) or hashlib.sha256(version["result"]["dxf"]).hexdigest() != version["dxf_sha256"]:
        raise intake.IntakeError("归档快照或图纸内容发生变化，请重新核对。")
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("part.dxf", version["result"]["dxf"])
        archive.writestr("preview.png", version["result"]["png"])
        archive.writestr("report.md", version["result"]["report"])
        archive.writestr("confirmation.json", json.dumps(version["confirmation"], ensure_ascii=False, indent=2))
    return output.getvalue()
