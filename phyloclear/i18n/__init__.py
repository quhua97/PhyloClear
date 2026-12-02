"""Internationalisation (i18n): English / Chinese bilingual UI support."""

from PySide6.QtCore import QObject, Signal

EN = "en"
ZH = "zh_CN"

# Source-string (English) -> translation dictionary.
_TRANSLATIONS = {
    ZH: {
        # menu bar
        "File": "文件",
        "Import tree file": "导入树文件",
        "Import support": "导入支持率",
        "Export": "导出",
        "Export as PNG": "导出为 PNG",
        "Export as JPEG": "导出为 JPEG",
        "Export as SVG": "导出为 SVG",
        "Export as PDF": "导出为 PDF",
        "Export as Newick": "导出为 Newick",
        "Export labels": "导出标签",
        # partial export (0.15)
        "Format": "格式",
        "Range": "范围",
        "Whole image": "整图",
        "Selected rectangle": "框选矩形",
        "Region not selected": "尚未框选区域",
        "Pick a region on the canvas, then press OK":
            "请在画布上拖拽框选区域，然后按确定",
        "Cropped region: %s": "已框选区域：%s",
        "Resolution: 300 dpi (same as full export)":
            "分辨率：300 dpi（与全图一致）",
        "PNG image (*.png)": "PNG 图片 (*.png)",
        "JPEG image (*.jpg)": "JPEG 图片 (*.jpg)",
        "SVG image (*.svg)": "SVG 矢量图 (*.svg)",
        "PDF document (*.pdf)": "PDF 文档 (*.pdf)",
        # settings (2.1)
        "Save settings": "保存设置",
        "Load settings": "加载设置",
        "Save Settings": "保存设置",
        "Save settings as": "另存设置",
        "Save Settings As": "另存设置",
        "Load Settings": "打开设置文件",
        "Settings files (*.json);;All files (*.*)":
            "设置文件 (*.json);;所有文件 (*.*)",
        "Settings saved": "设置已保存",
        "Settings loaded": "设置已加载",
        "Failed to save settings:": "保存设置失败：",
        "Failed to load settings:": "加载设置失败：",
        "Exit": "退出",
        "Edit": "编辑",
        "View": "视图",
        "Zoom In": "放大",
        "Zoom Out": "缩小",
        "Fit to Window": "适应窗口",
        "Tree": "树",
        "Layout": "布局",
        "Rectangular": "矩形",
        "Cladogram": "分支图",
        "Radial": "放射状",
        "Language": "语言",
        "English": "English",
        "中文": "中文",
        "Help": "帮助",
        "About": "关于",
        # 0.39: citation / project homepage link in the Help menu.
        "Citation": "引用",
        # 0.23: Theta (population mutation parameter) analysis
        "Analysis": "分析",
        # 0.39: menu labels drop the "Calculate" prefix and the ellipsis.
        "Calculate Theta...": "Theta",
        "Calculate Theta": "Theta",
        "Input trees": "输入树",
        "Browse...": "浏览…",
        "Coalescent-unit tree (e.g. MP-EST / ASTRAL):":
            "溯祖单位树（如 MP-EST / ASTRAL）：",
        "Mutation-unit tree (e.g. RAxML / IQ-TREE):":
            "突变单位树（如 RAxML / IQ-TREE）：",
        "Swap the two trees": "交换两个树",
        "Outgroup (used to re-root both trees)":
            "外类群",
        "Pick the outgroup tips from the list, or type to search and press "
        "Enter. Both trees are checked and, if needed, re-rooted onto this "
        "outgroup before theta is computed.":
            "从下拉列表中选择外类群，或在输入框中搜索后选择。",
        "Search tips...": "搜索末端…",
        "Add": "添加",
        "Remove selected": "移除选中",
        "Select all": "全选",
        "Clear": "清除",
        "Output": "输出",
        "Output tree file:": "输出树文件：",
        "Scale factor:": "比例因子：",
        "Multiplier applied to every theta value. Keep 1.0 for the direct "
        "mutation/coalescent ratio; set 2.0 if your convention reports "
        "theta = 2 x (mutation / coalescent).":
            "作用于每个 theta 值的乘数。直接取突变/聚结比值时保持 1.0；"
            "若您的惯例为 theta = 2 ×（突变 / 聚结），则设为 2.0。",
        "Compute Theta": "计算 Theta",
        "Open result": "打开结果",
        "Close": "关闭",
        "Running theta analysis...": "正在运行 theta 分析…",
        "Could not load one of the trees.": "无法加载其中一棵树。",
        "One file contained no tree.": "其中一个文件不含树。",
        "Please choose both input tree files.": "请选择两个输入树文件。",
        "Please choose an output file.": "请选择输出文件。",
        "Please select at least one outgroup tip.": "请至少选择一个外类群末端。",
        "Tree unrooted": "已取消置根（恢复为无根树）",
        "Theta analysis failed": "Theta 分析失败",
        "  ·  %d only in coalescent, %d only in mutation":
            "  ·  %d 仅在聚结树中，%d 仅在突变树中",
        # 0.25: EQP-IC (QuartetScores, Zhou et al. 2020) analysis
        "Calculate EQP-IC...": "EQP-IC",
        "EQP-IC Analysis": "EQP-IC 分析",
        "EQP-IC (Zhou et al. 2020) measures how much each branch of the "
        "reference tree is supported by the gene trees, quartet by quartet. "
        "Values range from -1 (gene trees contradict the reference) to "
        "+1 (perfect agreement); 0 means no signal. The result opens as a "
        "cladogram coloured by EQP-IC.":
            "EQP-IC（Zhou 等，2020）以四分类为单位衡量参考树的每个分支受基因树"
            "支持的程度。取值范围 -1（基因树与参考树矛盾）到 +1（完全一致），"
            "0 表示无信号。结果将以分支图打开，并按 EQP-IC 着色。",
        "Reference (species) tree": "参考（物种）树",
        "Reference tree file:": "参考树文件：",
        "Gene (evaluation) tree files": "基因（评估）树文件",
        "Add files": "添加文件",
        "Gene (evaluation) trees: %d tree(s) from %d file(s)":
            "基因（评估）树：%d 棵，来自 %d 个文件",
        "Options & Output": "选项与输出",
        "Processes:": "进程数：",
        "Number of parallel worker processes for quartet counting. More "
        "processes can speed up large jobs but each holds gene-tree data, "
        "so watch your memory. Set to 1 for the most conservative, "
        "single-process run.":
            "四分类统计的并行进程数。进程越多可加速大型任务，但每个进程都会占用"
            "基因树数据，请注意内存。设为 1 为最稳妥的单进程运行。",
        "Output tree file:": "输出树文件：",
        "Compute EQP-IC": "计算 EQP-IC",
        "Running EQP-IC analysis...": "正在运行 EQP-IC 分析…",
        "Preparing trees...": "正在构建计算树…",
        "Counting quartets... (%d / %d)": "正在统计四分类一致性…（%d / %d）",
        "Please choose a reference tree file.": "请选择参考树文件。",
        "Please add at least one gene tree file.": "请至少添加一个基因树文件。",
        "EQP-IC analysis failed": "EQP-IC 分析失败",
        "Reference (species) tree: %d taxa from %s":
            "参考（物种）树：%d 个分类单元，来自 %s",
        "Counting quartet concordance across %d gene tree(s)...":
            "正在统计 %d 棵基因树的四分类一致性…",
        "Edges with a finite EQP-IC score: %d / %d":
            "具有有限 EQP-IC 得分的分支：%d / %d",
        "Edges where gene trees disagree with the reference "
        "(EQP-IC < 0): %d":
            "基因树与参考树不一致的分支（EQP-IC < 0）：%d",
        "Mean EQP-IC over scored edges: %s": "已评分分支的平均 EQP-IC：%s",
        "Wrote EQP-IC annotated tree to: %s": "已写入 EQP-IC 注释树：%s",
        "No gene (evaluation) trees were found in the selected file(s).":
            "在所选文件中未找到任何基因（评估）树。",
        "Gene tree contains taxon(a) absent from the reference tree: %s%s":
            "基因树含有参考树中不存在的分类单元：%s%s",
        "Failed to load gene tree file %s: %s":
            "加载基因树文件 %s 失败：%s",
        "The reference file contained no tree.": "参考文件不含任何树。",
        "Failed to load reference tree: %s": "加载参考树失败：%s",
        "Quartet computation failed: %s": "四分类计算失败：%s",
        "Failed to build the quartet engine trees: %s":
            "构建四分类计算树失败：%s",
        # 0.26: drag & drop gene trees + run-time estimate / elapsed
        "Drag & drop gene tree file(s) here, or click Add files. Each file "
        "may contain many trees.":
            "将基因树文件拖拽到此处，或点击“添加文件”。每个文件可包含多棵树。",
        "%d file(s) added by drag & drop.": "通过拖拽已添加 %d 个文件。",
        "Estimated compute time: %s (rough; depends on tree size and CPU).":
            "预计计算耗时：%s（粗略估计，取决于树的大小与 CPU）。",
        "Done. Estimated: %s, Elapsed: %s":
            "完成。预计：%s，实际：%s",
        "Counting quartets... (%d / %d)":
            "正在统计四分类一致性…（%d / %d）",
        "Reference tree was rooted; unrooted it before counting.":
            "参考树为置根树，已在统计前取消置根。",
        "Auto-unrooted %d of %d rooted gene tree(s) before counting.":
            "已在统计前自动取消置根 %d / %d 棵置根基因树。",
        "Estimated compute time: %s (rough; actual depends on tree size and "
        "CPU).": "预计计算耗时：%s（粗略估计，实际取决于树的大小与 CPU）。",
        "Compute time: %s": "计算耗时：%s",
        "Style": "样式",
        # dialogs / messages
        "Open Tree File": "打开树文件",
        "Tree files (*.nwk *.tre *.treefile *.contree *.newick *.nex *.nexus *.nxs *.phy);;All files (*.*)":
            "树文件 (*.nwk *.tre *.treefile *.contree *.newick *.nex *.nexus *.nxs *.phy);;所有文件 (*.*)",
        "Error": "错误",
        "Failed to load tree:": "加载树失败：",
        "Export Tree": "导出树",
        "Image files (*.png *.jpg);;SVG files (*.svg);;PDF files (*.pdf)":
            "图片文件 (*.png *.jpg);;SVG 文件 (*.svg);;PDF 文件 (*.pdf)",
        "Newick files (*.nwk *.tre *.newick);;All files (*.*)":
            "Newick 文件 (*.nwk *.tre *.newick);;所有文件 (*.*)",
        # label export (1.9)
        "Export Labels": "导出标签",
        "Excel workbooks (*.xlsx);;Text files (*.txt);;CSV files (*.csv)":
            "Excel 工作簿 (*.xlsx);;文本文件 (*.txt);;CSV 文件 (*.csv)",
        "Original label": "原始标签",
        "Displayed label": "显示标签",
        "Labels exported": "标签已导出",
        "tips": "个末端",
        "No tree loaded": "尚未加载树",
        "Please open a tree file first.": "请先打开一个树文件。",
        "Export failed:": "导出失败：",
        "Drop a tree file here to open it": "将树文件拖拽到此处打开",
        "drag a Newick/Nexus file here": "将 Newick/Nexus 文件拖拽到此处",
        # style panel
        "Tree Layout": "树布局",
        "Branch": "分支",
        "Color": "颜色",
        "Line Width": "线宽",
        "Show branch lengths": "显示枝长",
        "Show scale bar": "显示比例尺",
        # scale bar controls (1.9)
        "Scale bar length": "比例尺长度",
        "Horizontal offset": "水平偏移",
        "Vertical offset": "垂直偏移",
        "Reset position": "复位位置",
        "Scale bar position": "比例尺位置",
        "Auto": "自动",
        "Off": "已关闭",
        "Length of the scale bar, in the same units as the "
        "branch lengths (0 = automatic)":
            "比例尺代表的枝长大小（单位与枝长相同，0 = 自动）",
        "Horizontal offset from the default position":
            "相对默认位置的水平偏移（像素）",
        "Vertical offset from the default position":
            "相对默认位置的垂直偏移（像素）",
        "Put the scale bar back at the bottom centre":
            "把比例尺放回底部居中位置",
        "Drag the scale bar on the canvas, or set the offsets above":
            "可直接在树上拖动比例尺，也可在上方输入偏移量",
        "Drag the scale bar on the canvas to position it":
            "可直接在树上拖动比例尺调整位置",
        # scale bar: independent group (0.08)
        "Scale bar": "比例尺",
        "Scale bar line width": "比例尺线宽",
        "Scale bar font size": "比例尺字号",
        "Nodes": "节点",
        "Node markers": "节点标记",
        "Show markers": "显示节点标记",
        "Shape": "形状",
        "Size": "大小",
        "circle": "圆形",
        "square": "方形",
        "triangle": "三角形",
        "Support Values": "支持率",
        # support-value colouring (0.18); 0.19: group title shortened to "着色"
        "Support color": "着色",
        "Metric": "指标",
        "Color target": "着色对象",
        "Both": "两者",
        "Color scheme": "配色方案",
        # 0.20: colormap names shown in the "Color scheme" combo.  Only the
        # first three are translated into Chinese; the remaining four
        # (cividis / viridis / plasma / spectral) keep their English names in
        # every locale (no translation entry -> Translator falls back to the
        # raw key).
        "heat": "热图",
        "coolwarm": "冷暖",
        "gray": "灰度",
        # 0.29: dedicated theta scheme (hard colour break at the 0.1 ILS threshold).
        "theta": "Theta(0.1阈值)",
        # 0.35: dedicated EQP-IC scheme (fixed [-1,1], hard breaks at 0 / 0.1).
        "eqp-ic": "EQP-IC(0/0.1阈值)",
        # 0.47 custom segmented scheme + no-data branch colour
        "custom": "自定义",
        "Segments": "分段数",
        # 0.48: the custom scheme colours the N+1 boundary NODES, not N bins;
        # colours ramp between neighbouring nodes and unset nodes are skipped.
        "Node colors": "节点颜色",
        "Clear color": "清除颜色",
        "Left-click a node to set its color; right-click to clear it. "
        "Cleared nodes are skipped and the gradient runs between the "
        "nearest colored nodes.":
            "左键设置节点颜色，右键清除；未设置的节点会被跳过，颜色直接由两侧最近"
            "的有色节点渐变。",
        "Node color: left-click to set, right-click to clear. "
        "Unset nodes are skipped in the gradient.":
            "节点颜色：左键设置，右键清除；未设置的节点在渐变中被跳过。",
        "Custom branch color": "自定义分支颜色",
        "Color for branches with no value (the legend's 'No data')":
            "无数据分支的颜色（图例中的 'No data'）",
        "Auto range": "自动区间",
        "Range min": "区间下限",
        "Range max": "区间上限",
        "Show legend": "显示图注",
        "Legend scale": "图例缩放",
        "Zoom the colour legend only (or scroll over it on the canvas)":
            "只缩放着色图例（也可在画布上将鼠标移到图例上滚动滚轮）",
        "Zoom the colour legend only (from the side panel)":
            "只缩放着色图例（在右侧面板调整）",
        "Legend position": "图注位置",
        "Show support": "显示支持率",
        "Decimals": "小数位",
        # multiple support metrics (1.8) — QuartetScores / IQ-TREE
        "Values to display": "显示指标",
        "Show metric names": "显示指标名称",
        "Editable metric name — shown when 'Show metric names' is on":
            "可编辑指标名称——开启“显示指标名称”时显示",
        "Choose which support values are drawn on the tree (multiple values "
        "are joined with /)":
            "勾选要在树上显示的支持率指标（多个指标之间用 / 连接）",
        "Show the metric name in front of every value":
            "在每个数值前显示指标名称（便于同时显示多个指标时区分）",
        "Original tree support": "原始树支持率",
        "QP-IC": "QP-IC",
        "LQ-IC": "LQ-IC",
        "EQP-IC": "EQP-IC",
        "Support 1 (before /)": "支持率 1（斜杠前）",
        "Support 2 (after /)": "支持率 2（斜杠后）",
        "Support 3": "支持率 3",
        "Support 4": "支持率 4",
        "Support 5": "支持率 5",
        "Support 6": "支持率 6",
        "Hide values below threshold": "隐藏低于阈值的支持率",
        "Per-metric threshold": "各指标阈值",
        "Threshold": "阈值",
        "Multiple support metrics detected — choose them in Support Values":
            "检测到多个支持率指标 — 可在「支持率」中勾选显示",
        "Labels": "标签",
        "Show labels": "显示标签",
        "Font Size": "字号",
        "Character Spacing": "字符间距",
        "Horizontal stretch": "横向拉伸",
        "Vertical stretch": "纵向拉伸",
        "Tree Operations": "树操作",
        "Root": "置根",
        "Root the tree on the branch above the selected clade: click a "
        "branch/node on the tree, then press here. The selected clade stays "
        "one intact clade and becomes the basal lineage.":
            "在选中支系基部的枝条上定根：先在树上点选一个分支或节点，"
            "再点击此按钮。该支系会完整保留为一个支系，并成为树的基部分支。",
        "Midpoint root": "中点置根",
        "Unroot": "取消置根",
        "Remove the rooting and restore the unrooted (trifurcating) tree":
            "取消置根，恢复为无根树（根部三分叉）",
        "Tree already unrooted": "当前已是无根树",
        "Float panel": "浮动面板",
        "Drag panel": "拖动面板",
        "Find the root at the midpoint of the longest path":
            "在最长路径的中点处定根",
        "Branch order": "分支排序",
        "Default": "默认",
        "Ascending": "升序",
        "Descending": "降序",
        "Branch ordering — sort clades ascending or descending by clade size":
            "分支排序——按支系大小（末端类群数）升序或降序排列各支系",
        "Root length": "根枝长",
        "Length of the stem drawn to the left of the root, in the same units "
        "as the branch lengths":
            "根左侧引出的根枝长度（单位与枝长一致）",
        "Select a branch/node first": "请先选中一个分支或节点",
        # rotation / collapse (1.4)
        "Flip": "翻转",
        "Flip — flip individual nodes or entire subtrees":
            "翻转——反转单个节点或整个子树（交换其下各子支系的上下顺序）",
        "Collapse": "折叠",
        "Collapse / expand — collapse clades to triangles with configurable "
        "height and labels":
            "折叠/展开——将支系折叠为三角形，高度与标签均可设置",
        "Expand": "展开",
        "Expand the selected collapsed clade": "展开选中的折叠支系",
        "Expand all": "全部展开",
        "Collapse all": "全部折叠",
        "Expand every collapsed clade": "展开所有折叠支系",
        # 0.61: panel scroll shortcuts
        "Back to top": "回到顶部",
        "Back to bottom": "回到底部",
        "Collapse height": "折叠高度",
        "Height of the triangle drawn for a collapsed clade, in units of the "
        "tip-to-tip spacing (0 = automatic, i.e. the span of the tips it "
        "replaces)":
            "折叠三角形的高度，以末端之间的间距为单位"
            "（0 = 自动，即沿用被折叠末端的跨度）",
        "Collapse label": "折叠标签",
        "Label drawn next to a collapsed clade's triangle":
            "折叠支系三角形旁边显示的标签",
        "Select a branching node first": "请先选中一个分叉节点",
        # label annotations (1.5) — tip labels from a spreadsheet
        "Label annotations": "标签注释",
        "Import label annotations": "导入标签注释",
        "Import Label Table": "导入标签表格",
        "Import table": "导入表格",
        "Reload table": "刷新表格",
        "Clear table": "清除表格",
        "Re-read the table from disk and refresh the labels":
            "重新读取表格并刷新树上的标签",
        # import support (0.07)
        "Import Support — choose the source tree file":
            "导入支持率 — 选择来源树文件",
        "Imported support from %s: %d matched, %d nodes marked *":
            "已从 %s 导入支持率：%d 个节点匹配，%d 个节点标记为 *",
        "Leaf names differ between the two trees; the import is partial.":
            "两棵树的样品名不一致，导入为部分匹配。",
        "Source tree has no support values to import.":
            "来源树没有可导入的支持率。",
        # 0.61: support panel import entry / imported-support badge
        "Delete imported support": "删除导入的支持率",
        "Imported from: %s": "导入来源：%s",
        "Removed imported support from %d nodes":
            "已从 %d 个节点移除导入的支持率",
        "Forget the table and restore the original labels":
            "清除表格，恢复原始标签",
        "Auto sync": "自动同步",
        "Watch the table file and refresh the labels when it changes":
            "监听表格文件，文件改动时自动刷新标签",
        "First row is header": "首行为表头",
        "The first row of the sheet holds the column titles instead of data":
            "表格第一行为列名，而不是数据",
        "Sheet": "工作表",
        "Separator": "分隔符",
        "Separator inserted between the selected columns":
            "多个显示列之间的分隔符（默认：一个空格）",
        "Current separator: %s": "当前分隔符：%s",
        "Columns to show on the tree (the first column matches the tip labels)":
            "在树上显示的列（第一列用于匹配末端标签）",
        "No table loaded": "未导入表格",
        "%d of %d tip labels matched": "末端标签已匹配 %d/%d",
        "%d unmatched - check column A or the header option":
            "%d 个未匹配 — 检查 A 列或「首行为表头」",
        "Failed to load table:": "加载表格失败：",
        "Labels updated from %s": "已根据 %s 更新标签",
        "Label table cleared": "已清除标签表格",
        "Spreadsheet files (*.xlsx *.xlsm *.csv *.tsv *.txt);;All files (*.*)":
            "表格文件 (*.xlsx *.xlsm *.csv *.tsv *.txt);;所有文件 (*.*)",
        "Drop a tree file or a label table here":
            "将树文件或标签表格拖拽到此处",
        # label formatting (1.6) — bold / italic / colour from the sheet
        "Sync table format": "同步表格格式",
        "Use the spreadsheet's bold, italic and colour for the tip labels "
        "(the font size stays under PhyloClear's control)":
            "采用表格中的加粗、斜体与颜色绘制末端标签（字号仍由本软件控制）",
        "Table formatting applied": "已应用表格格式",
        "Table formatting ignored": "已忽略表格格式",
        "Apply to": "应用到",
        "Whole tree": "整棵树",
        "Selected subtree": "选中子树",
        "Apply": "应用",
        "Selected Node": "选中节点",
        "Name": "名称",
        "Support": "支持率",
        "Branch length": "枝长",
        "Annotation": "标注",
        "Set color": "设置颜色",
        "Pick color": "选择颜色",
        "Save": "保存",
        "No selection": "未选中",
        "Click a branch or node to select it": "点击分支或节点进行选择",
        "Selected": "已选中",
        # status bar: tree-file name + search (0.08)
        "Current file:": "当前文件：",
        "No file": "未打开文件",
        "Click to open the folder containing this file":
            "点击打开该文件所在的文件夹",
        "Search": "搜索",
        "Search labels…": "搜索标签…",
        "Find previous": "上一个",
        "Find next": "下一个",
        "No match": "无匹配",
        "Match %d of %d": "第 %d / %d 个匹配",
        "Folder not found": "未找到文件夹",
        # about
        "Interactive phylogenetic tree viewer and editor": "交互式系统发育树查看与编辑器",
        "A from-scratch Python reimplementation of FigTree.": "基于 FigTree 功能、用 Python 从零重新实现的软件。",
        "Licensed under GPL-3.0-or-later.": "依据 GPL-3.0-or-later 许可证发布。",
        "OK": "确定",
        "About PhyloClear": "关于 PhyloClear",
        "Open": "打开",
        "Cancel": "取消",
        "Reset": "重置",
        # colour dialog (0.01): Qt's non-native QColorDialog builds these
        # labels in C++; they never pass through Translator on their own.
        "Select Color": "选择颜色",
        "&Basic colors": "基本颜色",
        "&Custom colors": "自定义颜色",
        "Hu&e:": "色相：",
        "&Sat:": "饱和度：",
        "&Val:": "明度：",
        "&Red:": "红色：",
        "&Green:": "绿色：",
        "Bl&ue:": "蓝色：",
        "A&lpha channel:": "透明度：",
        "&HTML:": "HTML：",
        "&Pick Screen Color": "拾取屏幕颜色",
        "&Add to Custom Colors": "添加到自定义颜色",
        # project / settings files (0.01)
        "Open Tree or Settings": "打开树文件或设置文件",
        "Tree files (*.nwk *.tre *.newick *.nex *.nexus *.nxs *.phy);;"
        "Settings files (*.phyloclear *.phcproj *.json);;All files (*.*)":
            "树文件 (*.nwk *.tre *.newick *.nex *.nexus *.nxs *.phy);;"
            "设置文件 (*.phyloclear *.phcproj *.json);;所有文件 (*.*)",
        "Settings files (*.phyloclear *.phcproj *.json);;All files (*.*)":
            "设置文件 (*.phyloclear *.phcproj *.json);;所有文件 (*.*)",
        "Tree file not found:": "工程文件引用的树文件不存在：",
        "Settings file is not a PhyloClear project":
            "该文件不是 PhyloClear 设置文件",
        "Project saved": "设置已保存",
        "Project loaded": "设置已加载",
        # 0.52 BioGeoBEARS ancestral-area pies
        "BioGeoBEARS pies": "生物地理饼图",
        "BioGeoBEARS": "生物地理",
        "BioGeoBEARS results": "生物地理结果",
        "BioGeoBEARS input": "生物地理输入",
        "Import BioGeoBEARS results": "导入 BioGeoBEARS 结果",
        "Import BioGeoBEARS results...": "导入 BioGeoBEARS 结果…",
        "Result files (res_*.rds):": "结果文件（res_*.rds）：",
        "Results folder:": "结果文件夹：",
        "Dated tree (.tre):": "带时间信息的树（.tre）：",
        "Folder...": "文件夹…",
        "Files...": "文件…",
        "Select results folder": "选择结果文件夹",
        "Select BioGeoBEARS result files": "选择 BioGeoBEARS 结果文件",
        "Select dated tree": "选择带时间的树文件",
        "Import": "导入",
        "Select at least one RDS result file.":
            "请至少选择一个 RDS 结果文件。",
        "Select the dated tree file.": "请选择带时间信息的树文件。",
        "models": "个模型",
        "areas": "个区域",
        "Failed to read tree:": "读取树失败：",
        "Failed to load tree:": "加载树失败：",
        "Node count mismatch: matrix has %d, tree has %d. "
        "Pies may be misaligned.":
            "节点数不匹配：矩阵有 %d 个，树有 %d 个。饼图可能错位。",
        "BioGeoBEARS: %d models, %d areas":
            "生物地理：%d 个模型，%d 个区域",
        "Model": "模型",
        "Pie size": "饼图大小",
        "Areas": "区域",
        "Area name": "区域名称",
        "Show percentage": "显示百分比",
        "Hide root-side pie": "隐藏靠根侧饼图",
        "Time scale (Ma)": "时间标尺（百万年）",
        "Time ticks": "时间刻度数",
        "Legend scale": "图例缩放",
    }
}


class Translator(QObject):
    """Holds the current language and translates source strings."""

    languageChanged = Signal(str)

    def __init__(self, language=ZH):
        super().__init__()
        self.language = language

    def tr(self, source):
        if self.language == ZH:
            return _TRANSLATIONS.get(ZH, {}).get(source, source)
        return source

    def set_language(self, language):
        if language not in (EN, ZH):
            language = EN
        if language != self.language:
            self.language = language
            self.languageChanged.emit(language)


# A module-level convenience instance.
_default = Translator()


def tr(source):
    return _default.tr(source)
