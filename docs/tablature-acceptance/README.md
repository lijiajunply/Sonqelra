# 第一阶段谱面验收

验收软件：MuseScore Studio **4.7.8**（macOS，构建 261202124）。
`phase1.musicxml` 由 `generate.py` 生成，`phase1-musescore.svg` 为
MuseScore 命令行导出。目视检查了从第 6 弦到第 1 弦的六个空弦、谱线顺序、
一弦 12 和 15 品、四分、八分、十六分音符的符干与符尾、休止符以及跨小节长音的相同品位与连音线。

```sh
python docs/tablature-acceptance/generate.py
/path/to/mscore -o phase1.svg docs/tablature-acceptance/phase1.musicxml
```

补充兼容性：Verovio 5.7.0 可以读取并显示 TAB 数字与符干，但本样例中的 TAB
休止符没有显示，因此第一阶段以 MuseScore 为必验环境，不以 Verovio 作为
休止符显示的兼容性保证。两者均不是运行核心库或导出 MusicXML 的依赖。

使用 MusicXML 官方 4.0 XSD 验证了本目录 XML 和 C# DSL 示例导出；XSD
校验与上述记谱软件的视觉检查分别执行。

## 第二阶段多声部

`phase2.musicxml` 由 `generate_phase2.py` 生成，`phase2-musescore.svg` 使用
MuseScore Studio 4.7.8 导出。目视检查了同起点和弦的三个品位数字、持续
低音与旋律的不同声部、休止、跨小节延音、两位数品位和同弦延音。文件同时
通过 MusicXML 4.0 XSD 校验；未将此检查扩展到所有记谱软件或任意复杂时值。

| 能力 | Python / C# API | 双端 DSL | MusicXML |
| --- | --- | --- | --- |
| 单音、和弦、持续音占弦与手动弦品 | 支持 | 支持 | 纯 TAB 导出 |
| 轨道与片段硬品位范围、轨道软偏好 | 支持 | 支持 | 导出已求得的弦品 |
| 明确弦品的导入 | 支持受限 partwise 导入 | 可通过导入轨道引用 | 唯一可关联的连音可继承位置 |
| 非标准调弦、非零变调夹、双谱表 | 后续阶段 | 后续阶段 | 后续阶段 |
| 吉他技法、PDF/SVG 排版适配器 | 后续阶段 | 后续阶段 | 本阶段仅验证外部工具打开结果 |

## 第三阶段进行中的验证

两端已有调弦、全弦变调夹及三种谱表模式；`standard_and_tab` 使用 MusicXML
`alternate` 谱表表示同一音乐的另一种显示。导入器对两个谱表逐段核对音高、
时值、起点和连音，并拒绝无法关联的情况。使用官方 MusicXML 4.0 XSD 对
Python 三种模式及 C# Drop D 双谱表示例做过结构校验。相关自动测试涵盖跨小节
连音与错误关联；这些检查不能证明目标记谱软件的显示或播放行为。

在 macOS 上使用官方 MuseScore Studio 4.7.8（构建 261202124）检查了
`generate_phase3.py` 生成的三个模式。导出的 MIDI 在 480 ticks/quarter 下
均只有 `(0, 40)`、`(0, 61)`、`(480, 76)` 三次起音，与源事件一致。
另以 [持续低音加旋律](phase3-polyphonic.musicxml)测试不等时值双声部，
起音为 `(0, 40)`、`(0, 64)`、`(480, 67)`，未出现副谱重复音符。
C# 编译的 Drop D 示例经同版 MuseScore 导出 MIDI 后，音高依次为
40、42、43、45、64，与源码一致。
双谱表样例的适配器输出见 [SVG](phase3-musescore.svg) 和
[PDF](phase3-musescore.pdf)：已检查 capo 2 下的相对 0、10 品、和弦、
跨小节连音和节奏。36 次重复的[分页 PDF](phase3-pagination.pdf)及其
[第一页 SVG](phase3-pagination-1.svg)、[第二页 SVG](phase3-pagination-2.svg)
由同一生成脚本产生；已逐页检查小节换行、跨行连音、0/10 品和分页。
两端还使用相同的 `tests/fixtures/tablature/phase3.json`（契约版本 3）验证
标准调弦最高相对品、Drop D、交叉调弦、capo、谱表模式及换把偏好，比较
音高、指位、代价和导入结果，并覆盖 MIDI 0 和 127；C# 仓库保留相同副本。
跨端 MusicXML 夹具还验证不完整末小节及不同轨道时长的精确往返，以及时间轴
修改后的过期元数据诊断。

[复杂时值样例](phase3-complex-1.svg)包含三个 `1/3` 拍以及 `5/7`、`2/7`
拍。MuseScore 将前三音显示为八分三连音；后两音仅显示数字 7，未明确显示
两音各自的实际/正常比例，阅读上存在歧义。XML 中的精确时值和
`time-modification` 仍可核对；不将此样例视为所有复杂时值都易读的保证。

兼容性：MuseScore 4.7.8 直接打开原始 MusicXML 时，会忽略 `alternate` 的
静音语义并重复播放，也会忽略 capo 计算谱面品位。两端导出器因此将 TAB
副谱的音符标为静音 cue；实际 MIDI 检查确认不再重复播放。对于 SVG/PDF，
两端 MuseScore 适配器在临时副本中调整显示用调弦，并取消副谱 cue 的缩小
显示；原始 MusicXML 保留物理空弦调弦、capo 和静音语义。直接在 MuseScore
打开原始文件时，非零 capo 的数字仍可能显示为物理品位，需通过适配器排版。

补充检查 Verovio 5.7.0-7135340：三个模式均可加载；[纯 TAB](phase3-verovio-tab.svg)
和[双谱表](phase3-verovio-dual.svg)样例显示了相对 0、10 品和连音，但纯 TAB
休止未显示。其 MIDI 导出中，标准谱起音为 40、61、76，纯 TAB 为 38、59、74；
双谱表同时包含 26、47、62 和 40、61、76，出现低八度重复。因此本阶段不将
Verovio 列为 capo TAB 或双谱表播放的兼容实现。

## 第二阶段性能基线

2026-12-06，在 Apple M4、macOS 27.2.1、Python 3.11.14 和 .NET 10.0.0
运行。样例是三音和弦 E4/G4/B4 重复 8 次，共 24 个音符；最大扩展数
100000，最大状态数 200。两端均得到成功且证明最优、2229 次扩展、112 个
候选、584 个生成状态、峰值 48 个状态、0 个状态剪枝、代价 306。以下为各
一次冷进程测量，不代表吞吐保证：

| 实现 | 求解耗时 | 进程最大常驻内存 |
| --- | ---: | ---: |
| Python | 4.370 ms | 22,462,464 字节 |
| C# Release | 19.426 ms | 59,981,824 字节 |

求解耗时来自程序内计时；最大常驻内存由 macOS `/usr/bin/time -l` 测量，
包括运行时和进程启动。复现命令：

```sh
/usr/bin/time -l .venv/bin/python docs/tablature-acceptance/benchmark_phase2.py
dotnet build /Users/luckyfish/Documents/Project/RiderProjects/Sonqelra/Sonqelra.Tests -c Release
/usr/bin/time -l dotnet /Users/luckyfish/Documents/Project/RiderProjects/Sonqelra/Sonqelra.Tests/bin/Release/net10.0/Sonqelra.Tests.dll --benchmark-tablature
```
