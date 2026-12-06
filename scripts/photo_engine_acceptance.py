"""Local private samples; cached box/label readings, real raster/CAD/readback.

Does not use a network or credentials. The two image paths are user-provided.
External width/height assignments are explicit acceptance inputs, not OCR truth.
"""
from pathlib import Path
import hashlib
import json
import sys
import time
from datetime import datetime, timezone

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from forge import outline,photo_parts

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'out'/'photo-engine'
FULL=Path(r'D:\DSH\.dsh\attachments\v1\objects\a9\a9997a779b6f750c01bd87e7a23522c70cbc07b5099499344a7f22b2f96c0be1')
CROP=Path(r'D:\DSH\deepseek-harness\default-workspace\_tmp\e2e_multi\box2.png')


def run():
    rows=[]
    for name,path,metadata_file in [('full-sheet',FULL,'labels-1.json'),('main-crop',CROP,'labels-2.json')]:
        start=time.perf_counter();raw=path.read_bytes()
        metadata=json.loads((OUT/metadata_file).read_text(encoding='utf-8'))
        if name=='full-sheet':
            view=next(v for v in photo_parts.prepare(raw,metadata) if v['projection']=='top')
            traced=view['trace']
            # The four clearly visible rings are selected by a human in this
            # acceptance run, not inferred as physical through holes by code.
            circles=[0,1,2,3]
            assignments={0:(42,'标注 2-φ42，人工关联左安装圆'),1:(54,'标注 φ54，人工关联可见台阶外圆'),
                         2:(42,'标注 2-φ42，人工关联右安装圆'),3:(32,'标注 φ32，人工关联中心可见圆')}
            circle_dims={i:photo_parts.evidence(f'circle_{i}_diameter',v,s,'top',True) for i,(v,s) in assignments.items()}
            projection='top'
        else:
            # The supplied crop has no overall dimension lines. Process all its
            # actual bytes; no second crop or synthetic replacement is used.
            traced=outline.trace(raw);view={'png':raw,'box':[0,0,1,1]};projection='main'
            circles=[];circle_dims={}
        dimensions=[photo_parts.evidence('width',284,'用户验收给定284mm；原图主视总宽；人工关联所选投影',projection,True),
                    photo_parts.evidence('height',164,'用户验收给定164mm；原图侧视宽，人工关联俯视总高；主视裁剪不适用但保留为反例',projection,True)]
        facts=photo_parts.compile_trace(traced,dimensions,classification_confirmed=True,circle_indices=circles,circle_dimensions=circle_dims)
        facts.update(image_sha256=hashlib.sha256(raw).hexdigest(),view_box=view['box'],projection=projection,
                     acceptance_note='人工已确认尺寸角色和圆候选；这不是无人确认的整图自动复原。零圆主视仅指可见圆形投影，不代表实体无孔。')
        result=photo_parts.generate(facts)
        (OUT/(name+'.dxf')).write_bytes(result.pop('dxf'))
        persisted=photo_parts.readback(OUT/(name+'.dxf'),facts)
        if persisted['checks']!=result['checks']:
            raise RuntimeError(f'{name}: saved DXF readback differs from generated report')
        (OUT/(name+'.preview.png')).write_bytes(result.pop('png'))
        (OUT/(name+'.overlay.png')).write_bytes(outline.overlay(view['png'],traced))
        result['elapsed_local_s']=time.perf_counter()-start
        result['cached_label_request_s']=metadata.get('elapsed_s',0)
        result['elapsed_including_label_request_s']=result['elapsed_local_s']+result['cached_label_request_s']
        (OUT/(name+'.result.json')).write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
        rows.append({'image':str(path),'route':'B','dxf':name+'.dxf','passed':result['passed'],
                     'checks':result['checks'],'measured_mm':result['measured_mm'],'target_mm':[284,164],
                     'elapsed_local_s':result['elapsed_local_s'],'elapsed_including_label_request_s':result['elapsed_including_label_request_s'],
                     'persisted_readback':persisted,'dxf_sha256':hashlib.sha256((OUT/(name+'.dxf')).read_bytes()).hexdigest(),
                     'image_sha256':facts['image_sha256'],'completed_at':datetime.now(timezone.utc).isoformat()})
    (OUT/'acceptance.json').write_text(json.dumps(rows,ensure_ascii=False,indent=2),encoding='utf-8')
    (OUT/'acceptance-final.json').write_text(json.dumps(rows,ensure_ascii=False,indent=2),encoding='utf-8')
    lines=['# 两张真实图最终验收表','','原图字节重新执行代码描边、出图，保存DXF后再独立打开回读。使用既有框/标注缓存，本次没有模型请求。',
           '', '| 输入／路线 | DXF | 闭合／面积 | 圆数量／直径 | 总宽高≤1% | 比例≤3% | 实测／目标mm | 本地耗时 |',
           '|---|---|---|---|---|---|---|---|']
    for row in rows:
        checks=row['checks'];size=row['measured_mm']
        status=lambda i:'通过' if checks[i]['ok'] else '**失败**'
        name='整图→俯视／B' if row['dxf']=='full-sheet.dxf' else 'box2→主视／B'
        diameters='/'.join(f'{d:g}' for d in checks[1]['actual']['diameters_mm']) or '无正面圆投影'
        lines.append(f"| {name} | {row['dxf']} | {status(0)} | {status(1)}，{diameters} | {status(2)}，高误差{checks[2]['actual']['relative_errors'][1]*100:.4f}% | {status(3)}，误差{checks[3]['actual']['relative_error']*100:.4f}% | {size[0]:.3f}×{size[1]:.3f}／284×164 | {row['elapsed_local_s']:.3f}s |")
    lines+=['','整图行含人工确认的尺寸角色与四个圆候选，检查通过仅限所选二维覆盖项，不证明完整照片或实体一致。',
            '', 'box2实际525×239；不含284/164总尺寸线。主视不能套用俯视164高度，失败诊断文件不得作为通过结果。0个正面圆投影不等于实体无孔。',
            '', '阈值：直径±0.01mm，总宽高≤1%，像素几何比例≤3%，未放宽。标注API历史耗时31.836s／18.697s，不计为本轮新增请求。',
            '', '文件哈希与完整回读数值见 acceptance-final.json。']
    (OUT/'验收表.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')
    print(json.dumps(rows,ensure_ascii=True,indent=2))
    return rows


if __name__=='__main__':run()
