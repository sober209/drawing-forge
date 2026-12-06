# 多视图自动切分与逐视图描图

本轮修改 `forge/vision.py`、`ui/photo.py`、`tests/test_vision_multiview.py`，重建界面字体 `assets/ForgeUI-CN.woff`。未改 `vision-poc`，未提交、推送或部署。

## 行为

单视图识别成功直接进入原流程，只请求一次。只有原识别返回空轮廓时才沿用视图数量判断；`has_multiple_views` 为真再调用独立的视图框 prompt。原单视图 prompt 未修改。

边界框坐标必须为有限数字且在 0..1 内，拒绝布尔值、反向框和面积不超过 2% 的框。按面积降序，交集面积超过较小框面积的 60% 时去重，保留较大框；最后最多保留四框。先去重后截取四框，避免重复框占满名额。

各框从处理后的整图裁剪，再逐个调用原 `recognize`，坐标均相对于各自裁剪图。每个视图独立记录轮廓、孔或失败状态。视图定位或服务出错、全部失败时显示手动填写入口；部分失败不丢掉其他成功结果。不在普通重跑或切换视图时再次请求模型。

界面显示“视图 1／2／3 · 识别成功／该视图识别失败”和当前裁剪图，选择成功视图后复用坐标编辑、已知距离标定、确认、生成及独立回读。标定使用裁剪图宽高比。切换视图会清除旧编辑状态、标定输入、确认及生成结果，确认快照含原图哈希、视图框、裁剪图哈希。

## 验证

Python 3.12，全部 unittest 在两种注入环境均 **138 项通过**：空 Secrets；包含假视觉及文本配置的 Secrets。所有配置是测试值，外层阻断真实 `urlopen`；各测试内部模拟响应或错误。未修改真实 Secrets 文件，也未进行付费网络调用。

用户指定的六项断言位于 `tests/test_vision_multiview.py`，全部通过：

- `test_out_of_bounds_boxes_are_discarded`
- `test_overlapping_boxes_keep_the_larger`
- `test_more_than_four_keeps_four_largest`
- `test_one_failed_view_does_not_affect_others`
- `test_all_failed_views_fall_back_to_manual`
- `test_single_view_never_calls_view_detection_or_boxes`

另验证服务不可用、超时、HTTP 200 内嵌错误分别发生在初始识别／视图数判断／视图框请求时的手动降级；验证裁剪宽高比、真实生成回读、选择切换后重置确认及失败状态的页面展示。

Playwright 使用模拟视觉结果操作当前两入口页面，截图检查手动出图、验图、照片多视图成功／失败、选中生成以及手机布局。真实调用 `photo_cad.generate_and_check`，6 项回读全部通过。截图及两种环境测试日志位于 `out/multiview-review/`；该目录已忽略。浏览器测试服务仅为模拟验收用，不能作为真实模型识别演示。

## 尚未验证或实现

未调用真实视觉服务，真实图纸切框准确率、轮廓质量和耗时仍需另外验证。模型可能遗漏或切断视图，用户需核对裁剪与轮廓。当前每次只对一个选中视图标定及生成，不合并三视图、不建立投影或装配约束。多视图路径最多请求 7 次（初始识别、数量判断、框定位及四次描图），按顺序执行；界面有处理中状态，未提供逐视图取消或进度。
