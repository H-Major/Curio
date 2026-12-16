# Codex ACP 附件专项实验

使用当前仓库的 ACP SDK 和问答模式配置，通过真实 Codex 读取专门生成的样例。需要本机已登录的 Codex CLI 和 `experiments/acp-verify/node_modules/.bin/codex-acp`。运行会消耗模型额度。样例、权限清单、读取记录和隔离认证副本都位于临时目录。终端只输出模型、耗时、标记命中和工具结果分类。

## 复现

以下命令从 `app/backend/` 执行。uv 将实验解析库装入临时运行环境。默认使用适配器报告的模型，并在支持时选择 `low`。

```bash
uv run --with pillow==12.2.0 --with openpyxl==3.1.5 \
  --with python-docx==1.2.0 --with python-pptx==1.0.2 \
  python ../../experiments/attachment-verify/verify.py \
  --tools /usr/bin --tessdata /path/to/tessdata
```

默认运行 `native,reader,ocr,acl`。可用 `--suites` 单独选择任意一组。工具目录中需有 Poppler 的 `pdftotext`、`pdftoppm` 及 Tesseract 的 `tesseract`。OCR 需要 `eng.traineddata` 和 `chi_sim.traineddata`。可从 [Tesseract 官方 tessdata_fast 4.1.0](https://github.com/tesseract-ocr/tessdata_fast/tree/4.1.0) 准备到本地忽略目录。

- `--suites binary` 补测压缩 PDF、DOCX blob 和 .jpeg 图像。
- `--suites ocr-cn --chinese-font /path/to/chinese-font.ttf` 补测中文字图，校验中文标签和随机标记。
- `--suites legacy --legacy-templates /path/to/fixtures` 补测旧版 Office。工具目录需有 `catdoc`、`xls2csv`、`catppt` 及其字符映射依赖。使用 Apache POI 同一提交下的 [DOC](https://github.com/apache/poi/blob/fe753d473788fc24030d7066654c56c33fff23b5/test-data/document/simple.doc)、[XLS](https://github.com/apache/poi/blob/fe753d473788fc24030d7066654c56c33fff23b5/test-data/spreadsheet/Simple.xls) 和 [PPT](https://github.com/apache/poi/blob/fe753d473788fc24030d7066654c56c33fff23b5/test-data/slideshow/basic_test_ppt_file.ppt)，依次保存为 `template.doc`、`template.xls`、`template.ppt`。脚本用等长随机标记替换样例中的文字。

读取器仅供合成样例使用。它以固定清单映射附件 ID，解析上限固定为实验所需页数和行数。包含权限样例的套件会分别复现已授权和未授权的会话，检查模型回答与工具审计记录。实验输出中出现 `end_turn` 只代表本轮结束，内容是否正确以 `marker_match` 为准，拒绝请求以 `reader_events` 和 `permission_kinds` 为准。
