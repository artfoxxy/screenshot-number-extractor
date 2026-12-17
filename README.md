# 截图固定区域数字识别

从一组电脑截图里，读取**位置固定**的阿拉伯数字，包括小数点。数字需要清晰、工整、没有遮挡。识别引擎用的是开源的 [Tesseract](https://github.com/tesseract-ocr/tesseract)。脚本先按原图像素识别；原图没有把握时，再放大区域、校正黑白，并在几种处理结果之间投票。

屏幕上的字往往只有二十多像素高。原图不确定、需要放大时，区域高度为 \(h\) 像素，放大倍数取

\[
s = \mathrm{clip}\left(\left\lceil \frac{80}{h} \right\rceil,\ 2,\ 6\right)
\]

字高已经达到 80 像素时，仍放大 2 倍，让小数点更不容易丢。

## 安装

需要 Python 3.9 以上，以及系统里的 `tesseract` 命令。

```bash
# Ubuntu / Debian
sudo apt install tesseract-ocr

# macOS
brew install tesseract
```

Windows 可安装 [UB Mannheim 的构建版](https://github.com/UB-Mannheim/tesseract/wiki)。如果 `tesseract` 不在 PATH 里，设置环境变量 `TESSERACT_CMD` 为 `tesseract.exe` 的完整路径。

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -e .
python -m digitshot check
```

## 先用示例跑通

```bash
python examples/make_samples.py
python -m digitshot run examples/screenshots --regions examples/regions.json -o readings.csv --overlay-dir examples/overlay
```

`examples/screenshots` 里有浅色、深色和一张 JPEG。它们的数字位置相同，深色那张的数值不同。`readings.csv` 是识别结果，`examples/overlay` 里把读数画回了原图。

## 用你自己的截图

1. 把截图放在同一个文件夹。分辨率保持一致；如果有的图是 2 倍大小，画框时选「比例」。
2. 打开画框页面，在**一张**样张上拖出每一个数字：

```bash
python -m digitshot pick 你的截图文件夹 --regions regions.json
```

浏览器会打开本地页面。框要包住完整数字和小数点，四周留出少量空白，不要把单位、汉字或其他数字框进去。保存后得到 `regions.json`。

3. 批量识别：

```bash
python -m digitshot run 你的截图文件夹 --regions regions.json -o readings.csv --overlay-dir overlay
```

不想开浏览器时，可以先打网格再手写坐标：

```bash
python -m digitshot grid 样张.png -o 样张.grid.png
python -m digitshot run 你的截图文件夹 --box 电压:140,48,160,48 --box 电流:140,128,160,48
```

区域文件是这样的：

```json
{
  "coords": "pixel",
  "regions": [
    {"name": "电压", "x": 140, "y": 48, "width": 160, "height": 48}
  ]
}
```

`coords` 为 `ratio` 时，`x`、`y`、`width`、`height` 都是相对图片宽高的 0 到 1。

## 结果

CSV 用 UTF-8 BOM，Excel 可以直接打开。每一行是一张图上的一个区域。

| 列 | 含义 |
| --- | --- |
| text | 识别出的数字，保留小数点 |
| value | 对应的数值；没读出来时为空 |
| confidence | 置信度，0 到 100 |
| status | `ok` 可信，`review` 读出来了但建议对照叠图，`unreadable` 没读出来 |
| votes | 有几种预处理同意这个数 |

`--format json` 会按图片分组，并带上每种结果来自哪一种预处理。

## 读错时

- 看 `overlay` 里的框是否切到了小数点，或把旁边的字框了进去。切到点时把框加大一点；混进其他字时把框收紧。
- 深色背景、浅色字可以直接识别，不用先反相。
- 加上 `--debug-dir debug-ocr` 可以查看放大后的小图。
- 默认只认小数点 `.`。如果截图里用的是逗号当小数点，或数字是七段数码管，现版本没有单独处理。

小数点是逗号、数字是发光数码管，或框的位置你不方便自己标时，发一张原图并说明要读哪几处即可。
