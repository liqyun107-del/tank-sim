# 任务卡：画图解释四水箱/两水箱跨尺度模型

工作目录：~/Documents/tank-sim（已有实现，模型以 tanksim/ 中代码为准，参数取自 tanksim/models/params.py 的预设）。
用项目内 .venv 的 Python 与 matplotlib（若未安装，装进 .venv 并写入依赖）。输出到 docs/figures/，每张图同时导出 PNG（dpi≥200）和 SVG；中文字体要能正常显示（macOS 可用 PingFang SC / Heiti SC），不能出现方框乱码。画图脚本放 scripts/make_figures.py，可重复运行。

需要的图：
1. fig1_four_tank_structure：四水箱结构图——上层 3、4，下层 1、2，两台泵、两个分流阀 γ1/γ2，箭头标水流方向，并标出各股流量（γ1k1v1、(1−γ1)k1v1、γ2k2v2、(1−γ2)k2v2、a_i√(2gh_i)）。
2. fig2_coarse_aggregation：粗尺度聚合图——左列(1+3)→z_L、右列(2+4)→z_R，列出默认 Π（列体积等效）矩阵，以及 Λ 的提升方向与 P− 下的数值，注明"Λ 不能恢复被平均掉的分量"。
3. fig3_cross_scale_estimation：跨尺度估计流程图——真实四水箱 → 细测量（部分水箱）+ 粗观测（Πx+噪声，或独立两水箱源域）→ 估计器 → 四水箱状态估计；注明聚合模式与独立源模式的区别。
4. fig4_pminus_vs_pplus：用 tanksim 实际仿真，P− 与 P+ 在默认 PRBS 激励下 h1–h4 的响应对比（同一种子、同一时长），并附两种工况传输零点数值。

再写 docs/model_explained.md：中文大白话，每张图一段（嵌入 PNG），总共不超过一页半。
完成后在 进度.md 追加一行；不要修改 tanksim/ 核心代码和本目录以外的文件；最后用中文给出每张图的路径和一句话说明。
