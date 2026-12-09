"""Photo tracing UI. No secrets or model requests are sent to the browser."""
from __future__ import annotations

import hashlib
import io
import json
import re
import uuid

import streamlit as st
from PIL import Image

from forge import photo_cad, vision


def _dimension_from_messages(messages, field, route):
    """Resolve only explicitly named sizes, preserving units and original text."""
    aliases = {'width':r'总宽(?:度)?|宽度|宽' if route=='B' else r'总宽(?:度)?|宽度|宽',
               'height':r'总高(?:度)?|高度|高', 'length':r'总长(?:度)?|长度|长',
               'thickness':r'板厚|厚度|厚', 'leg':r'腿宽', 'od':r'外径', 'id':r'内径'}
    pattern = re.compile(r'(?:'+aliases[field]+r')\s*(?P<revision>改为|改成|修改为|调整为|更改为|为|是|[:：])?\s*'
                         r'(?P<number>[-+]?\d+(?:\.\d+)?)\s*(?P<unit>毫米|厘米|mm|cm|米|m)(?![A-Za-z])',re.I)
    found = None
    for message in messages:
        for hit in pattern.finditer(message):
            value=float(hit['number'])*{'毫米':1,'mm':1,'厘米':10,'cm':10,'米':1000,'m':1000}[hit['unit'].lower()]
            if value<=0:
                raise ValueError('尺寸必须大于0，请重新确认。')
            revised=hit['revision'] in ('改为','改成','修改为','调整为','更改为')
            if found and abs(found[0]-value)>1e-8 and not revised:
                raise ValueError('有多个不同尺寸，请明确说“改为…毫米”后再确认。')
            found=(value,hit[0])
    return found


def _switch_to_manual():
    st.session_state.generation_mode = "手动填写"


def _config():
    try:
        section = st.secrets.get("vision", {})
        return vision.VisionConfig(api_key=str(section.get("api_key", "")),
                                   base_url=str(section.get("base_url", "")),
                                   model=str(section.get("model", "")))
    except (FileNotFoundError, KeyError, st.errors.StreamlitSecretNotFoundError):
        return vision.VisionConfig()


def _empty_geometry_message(processed: bytes, config: vision.VisionConfig, fallback: str) -> str:
    try:
        multiple_views = vision.has_multiple_views(processed, config)
    except vision.VisionError:
        multiple_views = False
    if multiple_views:
        return ("这张图包含多个视图（主视/俯视/左视），请只截取其中一个视图再上传。"
                "可用截图工具框选单个视图，或在手机相册中裁剪后上传。")
    return fallback


def render_photo():
    from forge import outline, photo_parts
    st.subheader("照片生成（尺寸确认后出图）")
    config = _config()
    st.button("改为手动填写",key="photo_manual_always",on_click=_switch_to_manual)
    if not config.ready:
        st.info("视觉服务尚未配置。可使用代码提取单视图轮廓，再人工补充尺寸。")
        st.button("改为手动填写", key="photo_manual_unconfigured", on_click=_switch_to_manual)
    upload=st.file_uploader("上传单视图或整张工程图",type=["png","jpg","jpeg","webp"],max_upload_size=5,key="photo_upload")
    if upload is None:
        st.info("上传单视图或整张多视图图纸。模型只读标注与框；轮廓由代码提取。")
        return
    angle=st.slider("摆正角度",-45.,45.,0.,.5,key="photo_angle")
    try:
        processed=vision.preprocess(upload.getvalue(),angle,binary=False)
    except vision.VisionError as error:
        st.warning(str(error));return
    digest=hashlib.sha256(processed).hexdigest()
    left,right=st.columns([43,57],gap="large")
    with left:
        st.image(processed,caption="灰阶参考图，保留细线",width="stretch")
        mode=st.radio("资料读取方式",["读取视图与标注","单视图本地描边"],index=0 if config.ready else 1,key="photo_read_mode")
        if st.button("读取图纸并提取轮廓",key="photo_recognize",type="primary"):
            # A retry for the same bytes must never leave a previous successful
            # recognition visible if the current service call fails.
            st.session_state.pop("photo_engine",None)
            st.session_state.pop("photo_engine_result",None)
            st.session_state.photo_engine_error=""
            st.session_state.photo_engine_error_digest=digest
            try:
                with st.spinner("读取标注、定位视图并用代码抽轮廓…"):
                    metadata=vision.read_drawing_facts(processed,config) if mode=="读取视图与标注" else {"views":[{"box":[0,0,1,1],"projection":"unknown","labels":[],"shape_guess":"other","description":"用户选择单视图本地描边"}]}
                    views=photo_parts.prepare(processed,metadata)
                st.session_state.photo_engine={"digest":digest,"mode":mode,"views":views,"run_id":uuid.uuid4().hex}
            except (vision.VisionError,outline.OutlineError,photo_parts.PhotoPartsError,ValueError) as error:
                st.session_state.photo_engine_error=str(error)
        if st.session_state.get("photo_engine_error") and st.session_state.get('photo_engine_error_digest')==digest:
            st.warning(st.session_state.photo_engine_error+"；可改为手动填写或重拍。")
        state=st.session_state.get("photo_engine")
        if not state or state['digest']!=digest or state.get('mode')!=mode:
            st.caption("上传或角度已改变时，请重新读取。")
            return
        views=state['views']
        run_id=state.get('run_id','legacy')
        choice=st.radio("图纸视图",range(len(views)),format_func=lambda i:f"视图 {i+1} · {views[i]['projection']} · {'轮廓已提取' if views[i]['trace'] else '该视图识别失败'}",key=f"engine_view_{digest}_{run_id}")
        view=views[choice];trace=view['trace'];prefix=f"engine_{digest}_{run_id}_{choice}"
        if trace is None:
            st.warning(view['error']);st.button("改为手动填写",key="photo_manual_error",on_click=_switch_to_manual);return
        st.image(outline.overlay(view['png'],trace),caption="红：代码外轮廓；蓝 C1/C2：圆候选；橙 P1/P2：闭合区域",width="stretch")
        st.caption(view['description'])
        st.caption("内部闭合区域可能是台阶、隐藏线、尺寸文字，不自动当作孔。仅生成所选二维视图。")
        path=st.radio("生成路线",["参数化模板 A","代码轮廓 B"],index=0 if view['shape_guess'] in ('plate','flange','bracket_l') else 1,key=prefix+'_route')
        st.markdown("**尺寸来源与灵活补充**")
        if view['labels']:st.dataframe(view['labels'],hide_index=True,width='stretch')
        st.caption("标注不会按大小猜用途。选择对应原文，或直接用自然文字补充，例如：总宽284毫米，总高164毫米；长200毫米，宽120毫米，板厚6毫米。")
        messages=st.session_state.setdefault(prefix+'_messages',[])
        if messages:
            with st.container(height=180):
                for message in messages:
                    with st.chat_message('user'):st.write(message)
        with st.form(prefix+'_dialogue',clear_on_submit=True):
            text_input=st.text_area("补充或修改尺寸",max_chars=4000,key=prefix+'_text')
            if st.form_submit_button('补充到本视图') and text_input.strip():
                messages.append(text_input.strip())
                st.session_state.pop('photo_engine_result',None)
                for field in ('width','height','length','thickness','leg','od','id'):
                    try:
                        if _dimension_from_messages(messages,field,'B' if path.endswith('B') else 'A'):
                            st.session_state[prefix+'_'+field+'_source']='使用补充文字'
                    except ValueError:
                        # Select the source so the conflict is displayed and blocks confirmation.
                        st.session_state[prefix+'_'+field+'_source']='使用补充文字'
                st.rerun()
        text='；'.join(messages)
        required=['width','height'] if path.endswith('B') else {'plate':['length','width','thickness'],'bracket_l':['length','width','thickness','leg'],'flange':['od','id','thickness']}.get(view['shape_guess'],['length','width','thickness'])
        labels={'width':'总宽' if path.endswith('B') else '宽','height':'总高','length':'长','thickness':'板厚','leg':'腿宽','od':'外径','id':'内径'}
        dimensions=[];complete=True
        for field in required:
            caption=labels[field]
            options=['待补充']+[f"标注 {i+1}：{v['raw']}" for i,v in enumerate(view['labels'])]+['使用补充文字']
            selection=st.selectbox(caption+'依据',options,key=prefix+'_'+field+'_source')
            try:
                if selection.startswith('标注 '):
                    index=options.index(selection)-1
                    d=photo_parts.label_mapping(view,{field:index})[0]
                elif selection=='使用补充文字':
                    found=_dimension_from_messages(messages,field,'B' if path.endswith('B') else 'A')
                    if not found:raise photo_parts.PhotoPartsError(caption+'请明确写数值和单位，例如“'+caption+'200毫米”')
                    d=photo_parts.evidence(field,found[0],'用户补充：'+found[1],view['projection'],True)
                else:complete=False;continue
                dimensions.append(d)
            except (photo_parts.PhotoPartsError,ValueError) as error:
                st.warning(str(error));complete=False
        st.dataframe(dimensions,hide_index=True,width='stretch')
        circle_ids=st.multiselect('确认作为圆孔/可见圆形结构的候选',range(len(trace['holes'])),format_func=lambda i:f"圆 {i+1} @ {trace['holes'][i]['x']:.1f},{trace['holes'][i]['y']:.1f} px",key=prefix+'_circles')
        polygon_ids=st.multiselect('确认作为多边形孔的闭合区域',range(len(trace['polygon_holes'])),format_func=lambda i:f"闭合区域 {i+1}",key=prefix+'_polygons')
        circle_dimensions={}
        for i in circle_ids:
            selection=st.selectbox(f'圆 {i+1} 的直径依据',['像素标定（无独立直径标注）']+[f"{j+1}：{v['raw']}" for j,v in enumerate(view['labels'])],key=prefix+f'_diam_{i}')
            if not selection.startswith('像素'):
                try:circle_dimensions[i]=photo_parts.label_mapping(view,{f'circle_{i}_diameter':int(selection.split('：')[0])-1})[0]
                except (ValueError,photo_parts.PhotoPartsError) as error:st.warning(str(error));complete=False
        hole_ack=st.checkbox('我已核对全部孔候选；未选区域不是本视图要制作的孔',key=prefix+'_holes_ack')
        material=st.text_input('材料（模板路线必填）',key=prefix+'_material') if path.endswith('A') else ''
        qty=st.number_input('数量',min_value=1,value=1,key=prefix+'_qty') if path.endswith('A') else 1
        facts=None
        try:
            if complete and hole_ack:
                if path.endswith('B'):facts=photo_parts.compile_trace(trace,dimensions,classification_confirmed=True,circle_indices=circle_ids,polygon_indices=polygon_ids,circle_dimensions=circle_dimensions)
                else:
                    if circle_ids or polygon_ids:raise photo_parts.PhotoPartsError('模板孔位需明确毫米坐标，请转代码轮廓B或手动填写；不猜孔位。')
                    facts=photo_parts.compile_template(view,dimensions,material=material,qty=int(qty),holes=[],raster_ratio=trace['raster_ratio'])
        except (photo_parts.PhotoPartsError,ValueError) as error:st.warning(str(error))
        if facts:
            facts.update(image_sha256=digest,view_box=view['box'],projection=view['projection'])
            st.caption('固定门禁：总宽/总高≤1%；图像几何宽高比≤3%；圆直径±0.01毫米。统一比例，不横纵拉伸。')
        confirmation_key=hashlib.sha256(json.dumps(facts,sort_keys=True).encode()).hexdigest() if facts else 'incomplete'
        confirm=st.checkbox('我已确认所选视图、尺寸原文、孔与形状；开始生成并独立回读',key=prefix+'_confirm_'+confirmation_key)
        if st.button('确认并生成 DXF',key='photo_generate',disabled=not facts or not confirm,type='primary'):
            try:
                result=photo_parts.generate(facts);result['input_hash']=hashlib.sha256(json.dumps(facts,sort_keys=True).encode()).hexdigest()
                st.session_state.photo_engine_result=result
            except (ValueError,OSError) as error:st.warning('出图或回读失败：'+str(error)+'；建议手动填写或重拍。')
    with right:
        result=st.session_state.get('photo_engine_result')
        if not result:st.info('确认尺寸后，显示真实DXF及四项独立回读结果。');return
        current=hashlib.sha256(json.dumps(facts,sort_keys=True).encode()).hexdigest() if facts else ''
        stale=current!=result['input_hash']
        if stale:st.warning('需求或视图已变化，当前结果已过期，请重新确认。')
        st.subheader(result['status']);st.caption(result['scope']);st.image(result['png'],width='stretch')
        st.dataframe([{'检查项':c['name'],'结果':'通过' if c['ok'] else '失败','实测':json.dumps(c['actual'],ensure_ascii=False)} for c in result['checks']],hide_index=True,width='stretch')
        st.json(result['facts'])
        if not result['passed']:
            st.warning('未通过项：'+'；'.join(c['name']+' '+json.dumps(c['actual'],ensure_ascii=False) for c in result['failure_reasons'])+'。请核对尺寸对应视图、改手动填写或重拍。')
        st.download_button('下载可编辑 DXF',result['dxf'],file_name='photo-confirmed.dxf',disabled=stale or not result['passed'])
        report={k:v for k,v in result.items() if k not in ('dxf','png')}
        st.download_button('下载事实与四项报告',json.dumps(report,ensure_ascii=False,indent=2).encode(),file_name='photo-facts.json')
