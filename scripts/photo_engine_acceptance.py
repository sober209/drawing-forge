"""Local private samples; cached box/label readings, real raster/CAD/readback.

Does not use a network or credentials. The two image paths are user-provided.
External width/height assignments are explicit acceptance inputs, not OCR truth.
"""
from pathlib import Path
import hashlib
import json
import sys
import time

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
        (OUT/(name+'.preview.png')).write_bytes(result.pop('png'))
        (OUT/(name+'.overlay.png')).write_bytes(outline.overlay(view['png'],traced))
        result['elapsed_local_s']=time.perf_counter()-start
        result['cached_label_request_s']=metadata.get('elapsed_s',0)
        result['elapsed_including_label_request_s']=result['elapsed_local_s']+result['cached_label_request_s']
        (OUT/(name+'.result.json')).write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
        rows.append({'image':str(path),'route':'B','dxf':name+'.dxf','passed':result['passed'],
                     'checks':result['checks'],'measured_mm':result['measured_mm'],'target_mm':[284,164],
                     'elapsed_local_s':result['elapsed_local_s'],'elapsed_including_label_request_s':result['elapsed_including_label_request_s']})
    (OUT/'acceptance.json').write_text(json.dumps(rows,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(rows,ensure_ascii=True,indent=2))
    return rows


if __name__=='__main__':run()
