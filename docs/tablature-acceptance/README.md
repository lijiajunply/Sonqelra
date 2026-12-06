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
