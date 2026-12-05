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
