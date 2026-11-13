# F：实际上下文分区可视化

2026-11-06，本批R2 local-gaps。对应console.debug.03，补充debug.04计量来源边界。只写ContextMeter.vue/context-meter.ts、新context-visual.ts、F测试和本报告；Chat与Runs已有引用自动获得同一展示，未改其权限/事件读取/写状态机。

## 当前交付

- 七分区独立数值条和文字等价，使用本次已知分区最大Token作为共同线性标尺，不将独立上限绘制成100%预算分配；保留分区取整和总量不相等的事实。
- 总量、实测/估算/未知、合成Mock与仅平台可见范围明确；分区上限单独呈现，已读值超过上限明确标注。不能由页面当前值推断下一轮仍有额度，也不伪称组件本身证明已通过预算闸门。
- Unknown无数值条且不补零；全部未知标尺保持未知，真实已知零仍为零。事件不完整只指已读请求，不假扮完整Run累计Usage。预算结构不兼容明确未使用，未见可信限额不等于无限。
- 计量协议只接受Runtime当前三种实际scope；空/控制字符来源、非法数值、完整性矛盾均收敛为无可信计量。来源详情有键盘可聚焦局部横滚表，图形aria-hidden且每行文字等价，不仅靠颜色。1440双列/390单列，不引入图片资产。

## 验证与边界

12定向单元通过（context-meter原9+新visual3）；Console vue-tsc通过，browser脚本node --check通过。日志在docs/evidence/r2-local-gaps-20261106/f-context-{unit,types}.log。

新增r2-local-gaps-context.test.mjs三项HTTP-free组件浏览器用例：已知分区/不同总量/来源表键盘、媒体未知与非法来源清旧绘图、1440/390页面不溢出与可选截图f-context-{1440,390}.png。主agent集中运行，作者未开服务，未声明浏览器或最终截图已验。

独立context-meter.html为浏览器合成组件夹具，不是产品后端数据或真实业务证明；浏览器断言不代替Runtime计量测试。原型要求完整真实上下文与精确provider/媒体/成本仍缺，未新增Token/耗时或成本猜测，未升级整条完成状态。没有提交或推送。
