#!/usr/bin/env python3
"""Reproduce the four model explanations using the local tanksim implementation.

Run: .venv/bin/python scripts/make_figures.py
Only the optional --qa-tools mode needs PyMuPDF and external audit helpers.
The normal PNG/SVG export requires matplotlib and the project's dependencies.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import sys
import warnings

ROOT = Path(__file__).resolve().parents[1]
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT))
CACHE = ROOT / ".tmp" / "matplotlib"
CACHE.mkdir(parents=True, exist_ok=True)
os.environ["MPLCONFIGDIR"] = str(CACHE)

import matplotlib as mpl
mpl.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager
from matplotlib.ft2font import FT2Font
from matplotlib.patches import Circle, FancyArrowPatch, FancyBboxPatch, Rectangle
from matplotlib.path import Path as MplPath
from matplotlib.text import Text
import numpy as np

from tanksim.config import default_config
from tanksim.models import four_tank
from tanksim.models.params import preset
from tanksim.sim.runner import Runner

OUT = ROOT / "docs" / "figures"
QA = ROOT / ".tmp" / "figure-qa"
INK, MUTED = "#203447", "#536575"
BLUE, ORANGE, TEAL = "#256BA3", "#C16A28", "#238078"
PALE_BLUE, PALE_ORANGE, PALE_TEAL = "#EDF5FB", "#FBF1E8", "#EAF5F2"
NAMES = ["fig1_four_tank_structure", "fig2_coarse_aggregation",
         "fig3_cross_scale_estimation", "fig4_pminus_vs_pplus"]
CLAIMS = [
    "两泵交叉分流至上下层，上箱3/4再排入同列下箱1/2。",
    "列体积等效聚合把四维压为二维，参考比例提升不能恢复丢失分量。",
    "聚合观测来自目标本身；独立源观测来自另一个动力系统，估计器待接入。",
    "相同PRBS扰动下，两预设的四个水位响应及参考I/O传输零点不同。",
]


def configure_font():
    """Require actual Chinese glyphs; never silently substitute empty squares."""
    for family in ("PingFang SC", "Heiti SC", "Heiti TC", "Arial Unicode MS",
                   "Noto Sans CJK SC", "Source Han Sans SC"):
        try:
            path = font_manager.findfont(family, fallback_to_default=False)
        except ValueError:
            continue
        face = FT2Font(path)
        if all(face.get_char_index(ord(c)) for c in "四水箱粗尺度聚合估计泵流量"):
            mpl.rcParams.update({
                "font.family": [family, "DejaVu Sans"], "font.size": 13,
                "axes.unicode_minus": False, "mathtext.fontset": "dejavusans",
                "svg.fonttype": "none", "svg.hashsalt": "tanksim-figures-v1",
                "pdf.fonttype": 42, "axes.spines.top": False,
                "axes.spines.right": False, "axes.labelcolor": INK,
                "xtick.color": MUTED, "ytick.color": MUTED,
                "text.color": INK, "savefig.facecolor": "white",
            })
            return family, path
    raise RuntimeError("缺少中文字体，请安装 PingFang SC / Heiti SC / Noto Sans CJK SC 后重跑。")


def label(ax, x, y, text, size=14, color=INK, ha="center", **kwargs):
    return ax.text(x, y, text, fontsize=size, color=color, ha=ha,
                   va="center", **kwargs)


def canvas(title, subtitle):
    fig, ax = plt.subplots(figsize=(14.4, 8.5))
    fig.subplots_adjust(left=.025, right=.975, bottom=.025, top=.975)
    ax.set(xlim=(0, 16), ylim=(0, 10))
    ax.axis("off")
    label(ax, .35, 9.5, title, 23, ha="left", weight="bold")
    label(ax, .35, 8.94, subtitle, 12.5, MUTED, ha="left")
    return fig, ax


def box(ax, x, y, w, h, fill=PALE_BLUE, edge=BLUE, dashed=False):
    patch = FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.025,rounding_size=0.12",
                          facecolor=fill, edgecolor=edge, linewidth=1.35,
                          linestyle="--" if dashed else "-")
    ax.add_patch(patch)
    return patch


def arrow(ax, points, color=INK, width=1.9, dashed=False):
    path = MplPath(points, [MplPath.MOVETO] + [MplPath.LINETO] * (len(points)-1))
    patch = FancyArrowPatch(path=path, arrowstyle="-|>", mutation_scale=15,
                            linewidth=width, color=color,
                            linestyle="--" if dashed else "-", joinstyle="round")
    ax.add_patch(patch)
    return patch


def tank(ax, cx, bottom, index, water=.55):
    w, h = 2.3, 1.45
    ax.add_patch(Rectangle((cx-w/2, bottom), w, h*water,
                           facecolor="#D8EAF5", edgecolor="none"))
    ax.plot([cx-w/2, cx-w/2, cx+w/2, cx+w/2],
            [bottom+h, bottom, bottom, bottom+h], color=INK, lw=2)
    ax.plot([cx-w/2, cx+w/2], [bottom+h*water]*2, color=BLUE, lw=1)
    label(ax, cx, bottom+1.19, f"水箱 {index}", 15, weight="bold")
    label(ax, cx, bottom+.39, rf"$h_{index}$", 18)


def fig1():
    fig, ax = canvas("01  四水箱：两泵分流，上箱接下箱",
                      "蓝色为泵 1，橙色为泵 2；管线交叉且无节点处不连通。水位为示意，不按比例。")
    for cx, i, j in [(5, 3, 1), (11, 4, 2)]:
        tank(ax, cx, 5.75, i)
        tank(ax, cx, 2.65, j, .66)
        arrow(ax, [(cx, 5.75), (cx, 4.15)])
        label(ax, cx+.35, 4.97, rf"$q_{i}=a_{i}\sqrt{{2gh_{i}}}$", 15, ha="left")
        arrow(ax, [(cx, 2.65), (cx, .83)])
        label(ax, cx+.35, 1.95, rf"$q_{j}=a_{j}\sqrt{{2gh_{j}}}$", 15, ha="left")
    ax.add_patch(Rectangle((.6, .5), 14.8, .3, facecolor="#DCE6EC", edgecolor="none"))
    label(ax, 8, .22, "储水池 / 下箱排水回流", 12, MUTED)
    for cx, idx, color in [(1.55, 1, BLUE), (14.45, 2, ORANGE)]:
        arrow(ax, [(cx, .8), (cx, 1.3)], color)
        ax.add_patch(Circle((cx, 1.68), .36, facecolor="white", edgecolor=color, lw=2))
        label(ax, cx, 1.68, rf"$v_{idx}$", 16, color)
        label(ax, cx, 2.27, f"泵 {idx}", 13, color)
        arrow(ax, [(cx, 2.52), (cx, 3.42)], color)
        box(ax, cx-.36, 3.43, .72, .55, "white", color)
        label(ax, cx, 3.70, rf"$\gamma_{idx}$", 17, color)
    arrow(ax, [(1.92, 3.7), (3.83, 3.7)], BLUE)
    label(ax, 2.87, 4.18, r"$\gamma_1 k_1 v_1$", 16, BLUE)
    arrow(ax, [(14.08, 3.7), (12.17, 3.7)], ORANGE)
    label(ax, 13.13, 4.18, r"$\gamma_2 k_2 v_2$", 16, ORANGE)
    arrow(ax, [(1.55, 4.0), (1.55, 8.12), (11, 8.12), (11, 7.25)], BLUE)
    label(ax, 6.2, 8.47, r"$(1-\gamma_1)k_1v_1$", 16, BLUE)
    # A visible gap denotes an unconnected crossover, not a mixing junction.
    ax.plot([14.45, 14.45, 11.16], [4.0, 7.62, 7.62], color=ORANGE, lw=1.9)
    arrow(ax, [(10.84, 7.62), (5, 7.62), (5, 7.25)], ORANGE)
    label(ax, 13.0, 8.05, r"$(1-\gamma_2)k_2v_2$", 16, ORANGE)
    label(ax, 8.0, 3.45, r"$x=(h_1,h_2,h_3,h_4)^\mathsf{T}$", 14)
    label(ax, 8.0, 2.92, "液位：cm　流量：cm³/s", 11.5, MUTED)
    return fig


def matrix(ax, values, cx, cy, dx=.74, dy=.5, size=16, digits=4):
    values = np.asarray(values)
    rows, cols = values.shape
    for i in range(rows):
        for j in range(cols):
            value = values[i, j]
            text = "0" if value == 0 else (f"{value:.{digits}f}".rstrip("0").rstrip("."))
            label(ax, cx+(j-(cols-1)/2)*dx, cy+((rows-1)/2-i)*dy, text, size)
    x0, x1 = cx-cols*dx/2-.11, cx+cols*dx/2+.11
    y0, y1 = cy-rows*dy/2, cy+rows*dy/2
    for x, d in [(x0, .14), (x1, -.14)]:
        ax.plot([x+d, x, x, x+d], [y0, y0, y1, y1], color=INK, lw=1.4)


def fig2(runner):
    fig, ax = canvas("02  粗尺度聚合：四个水位变成两个列水位",
                      "默认 column_volume 保留每列总水量对应的等效水位；当前同列面积相等，数值恰好是平均值。")
    for x, side, lo, hi in [(.55, "L", 1, 3), (4.2, "R", 2, 4)]:
        box(ax, x, 6.25, 3.05, 1.6)
        label(ax, x+1.525, 7.35, f"{'左' if side=='L' else '右'}列：水箱 {lo} + {hi}", 14, weight="bold")
        label(ax, x+1.525, 6.73, rf"$(h_{lo},\ h_{hi})$", 17)
        box(ax, x+.3, 2.7, 2.45, 1.4, PALE_TEAL, TEAL)
        label(ax, x+1.525, 3.64, rf"$z_{side}$", 21, TEAL)
        label(ax, x+1.525, 3.05, "等效水位（cm）", 12, TEAL)
        arrow(ax, [(x+.65, 6.22), (x+.65, 4.15)], BLUE)
        label(ax, x+.12, 5.2, r"$\Pi$", 20, BLUE)
        arrow(ax, [(x+2.42, 4.15), (x+2.42, 6.22)], ORANGE, dashed=True)
        label(ax, x+2.99, 5.2, r"$\Lambda$", 20, ORANGE)
        # Separate numerator and denominator for reliable rendered-text audits.
        label(ax, x+.4, 2.06, rf"$z_{side}=$", 16)
        label(ax, x+1.96, 2.34, rf"$A_{lo}h_{lo}+A_{hi}h_{hi}$", 15)
        ax.plot([x+.98, x+2.94], [2.06, 2.06], color=INK, lw=1.0)
        label(ax, x+1.96, 1.79, rf"$A_{lo}+A_{hi}$", 15)
    box(ax, 8.0, 1.65, 7.45, 6.55, "#F7F9FB", "#CFD9E1")
    label(ax, 8.35, 7.76, r"聚合：$z=\Pi x$，$x=(h_1,h_2,h_3,h_4)^\mathsf{T}$", 14, ha="left")
    label(ax, 9.0, 6.7, r"$\Pi=$", 20)
    matrix(ax, runner.Pi, 12.05, 6.7, dx=1.07, dy=.55, size=18)
    label(ax, 8.35, 5.69, r"提升：$z\in\mathbb{R}^2\ \longrightarrow\ \widetilde{x}=\Lambda z\in\mathbb{R}^4$", 14, ha="left")
    label(ax, 9.0, 4.27, r"$\Lambda=$", 20)
    matrix(ax, runner.Lambda, 12.05, 4.27, dx=1.9, dy=.56, size=17)
    label(ax, 11.73, 2.7, "P−；参考电压 (3, 3) V；按参考水位比例分配", 11.5, MUTED)
    label(ax, 11.73, 2.13, r"$\Pi\Lambda=I_2,\qquad \Lambda\Pi\ne I_4$", 18)
    box(ax, .55, .42, 14.9, .65, PALE_ORANGE, ORANGE)
    label(ax, 8, .75, "Λ 不能恢复被平均掉的分量：同一列里，谁高了多少、谁低了多少，单靠 z 已经分不清。", 14, ORANGE)
    return fig


def fig3():
    fig, ax = canvas("03  跨尺度估计：用两类观测约束四个状态",
                      "实线为已实现的数据生成；虚线框与虚线箭头为估计器接入示意，当前项目尚未实现估计器。")
    box(ax, .45, 5.1, 3.0, 2.05)
    label(ax, 1.95, 6.58, "真实四水箱", 18, weight="bold")
    label(ax, 1.95, 5.9, r"$x=(h_1,h_2,h_3,h_4)^\mathsf{T}$", 13)
    label(ax, 1.95, 5.42, "同一目标系统", 12, MUTED)
    box(ax, 4.3, 6.8, 4.4, 1.45)
    label(ax, 6.5, 7.86, "细测量：只量部分水箱", 16, BLUE, weight="bold")
    label(ax, 6.5, 7.25, r"$y_f=C_fx+\varepsilon_f$；默认量 $h_1,h_2$", 14)
    box(ax, 4.3, 4.15, 4.4, 1.7, PALE_TEAL, TEAL)
    label(ax, 6.5, 5.43, "粗观测 A：聚合模式", 16, TEAL, weight="bold")
    label(ax, 6.5, 4.85, r"$y_c=\Pi x+\varepsilon_c$", 17)
    label(ax, 6.5, 4.42, "仍然来自真实四水箱", 12, MUTED)
    box(ax, .45, 1.6, 3.0, 1.8, PALE_ORANGE, ORANGE)
    label(ax, 1.95, 2.96, "独立两水箱源域", 16, ORANGE, weight="bold")
    label(ax, 1.95, 2.41, r"$z_s=(z_{s,L},z_{s,R})^\mathsf{T}$", 13)
    label(ax, 1.95, 1.93, "同泵电压，单独积分", 12, MUTED)
    box(ax, 4.3, 1.6, 4.4, 1.8, PALE_ORANGE, ORANGE)
    label(ax, 6.5, 2.96, "粗观测 B：独立源模式", 16, ORANGE, weight="bold")
    label(ax, 6.5, 2.39, r"$y_c=z_s+\varepsilon_c$", 17)
    label(ax, 6.5, 1.93, r"一般 $z_s\ne\Pi x$；存在动态差异 / 参数失配", 11.6, MUTED)
    arrow(ax, [(3.45, 6.5), (3.85, 6.5), (3.85, 7.5), (4.27, 7.5)], BLUE)
    arrow(ax, [(3.45, 5.6), (3.85, 5.6), (3.85, 5.0), (4.27, 5.0)], TEAL)
    arrow(ax, [(3.45, 2.5), (4.27, 2.5)], ORANGE)
    label(ax, 6.5, 3.77, "A / B 按配置二选一", 12, MUTED)
    box(ax, 10.0, 4.15, 2.25, 2.0, "#F5F2FA", "#7B639D", dashed=True)
    label(ax, 11.125, 5.64, "估计器", 19, weight="bold")
    label(ax, 11.125, 5.03, "模型 + 两类观测", 12)
    label(ax, 11.125, 4.53, "待接入", 14, "#7B639D")
    arrow(ax, [(8.73, 7.5), (11.1, 7.5), (11.1, 6.18)], BLUE, dashed=True)
    arrow(ax, [(8.73, 5.0), (9.98, 5.0)], TEAL, dashed=True)
    arrow(ax, [(8.73, 2.5), (11.1, 2.5), (11.1, 4.12)], ORANGE, dashed=True)
    box(ax, 13.15, 4.15, 2.4, 2.0, "#F5F2FA", "#7B639D", dashed=True)
    label(ax, 14.35, 5.64, "四水箱状态估计", 14, weight="bold")
    label(ax, 14.35, 5.03, r"$\widehat{x}=(\widehat h_1,\widehat h_2,\widehat h_3,\widehat h_4)^\mathsf{T}$", 12)
    label(ax, 14.35, 4.53, "不是直接用 Λ 复原", 11.5, MUTED)
    arrow(ax, [(12.28, 5.15), (13.12, 5.15)], "#7B639D", dashed=True)
    label(ax, 8, .72, "默认：细测量每 1 s、粗观测每 5 s；测量噪声标准差均为 0.03 cm。独立源仅匹配名义平衡点。", 12, MUTED)
    return fig


def simulate():
    runs, datasets = {}, {}
    for key in ("p_minus", "p_plus"):
        config = default_config(key)
        # Model parameters always come from models/params.py, through default_config.
        assert config["params"] == preset(key).to_dict()
        runs[key] = Runner(config)
        datasets[key] = runs[key].run()
    minus, plus = datasets["p_minus"], datasets["p_plus"]
    np.testing.assert_array_equal(minus["data"]["t"], plus["data"]["t"])
    np.testing.assert_allclose(minus["data"]["u_target"]-runs["p_minus"].u_ref,
                               plus["data"]["u_target"]-runs["p_plus"].u_ref,
                               atol=1e-14, rtol=0)
    np.testing.assert_allclose(runs["p_minus"].Pi @ runs["p_minus"].Lambda, np.eye(2), atol=1e-12)
    return runs, datasets


def fig4(runs, datasets):
    fig, axes = plt.subplots(2, 2, figsize=(14.4, 9), sharex=True)
    fig.subplots_adjust(left=.08, right=.965, top=.77, bottom=.27, hspace=.32, wspace=.21)
    fig.text(.035, .95, "04  P− 与 P+：同一 PRBS 扰动下的真实水位", fontsize=23, weight="bold")
    config = runs["p_minus"].config
    fig.text(.035, .894, f"运行器默认：{config['duration']:g} s，dt = {config['dt']:g} s，seed = {config['seed']}，trial_id = {config['trial_id']}；各自从稳态起步，过程噪声关闭。", fontsize=12.5, color=MUTED)
    fig.text(.035, .85, "PRBS：幅值 0.25 / 0.20 V，保持 10 / 13 s；P− 偏置 3 V，P+ 偏置 3.15 V（绝对电压不同）。", fontsize=12.5, color=MUTED)
    for i, ax in enumerate(axes.flat):
        for key, color, style, display in [("p_minus", BLUE, "-", "P−"), ("p_plus", ORANGE, "--", "P+")]:
            data = datasets[key]["data"]
            ax.plot(data["t"], data["target_state"][:, i], color=color,
                    linestyle=style, lw=2.0, label=display)
        ax.set_ylabel("液位（cm）", fontsize=12)
        ax.set_title(f"水箱 {i+1}  ·  {'下层' if i < 2 else '上层'}", loc="left", fontsize=14, pad=10)
        ax.set_xlim(0, config["duration"])
        ax.grid(axis="y", color="#DDE4EA", lw=.65)
        ax.tick_params(labelsize=11)
        ax.margins(y=.15)
        if i >= 2:
            ax.set_xlabel("时间（s）", fontsize=12)
    fig.legend(*axes[0, 0].get_legend_handles_labels(), loc="upper right", bbox_to_anchor=(.97, .82),
               ncol=2, frameon=False, fontsize=13)
    zminus = np.sort(four_tank.transmission_zeros(runs["p_minus"].x_ref, runs["p_minus"].u_ref, runs["p_minus"].p))
    zplus = np.sort(four_tank.transmission_zeros(runs["p_plus"].x_ref, runs["p_plus"].u_ref, runs["p_plus"].p))
    fig.text(.08, .165, f"P−：γ = (0.70, 0.60)；零点 {zminus[0]:+.6f}，{zminus[1]:+.6f} s⁻¹　｜　最小相位", fontsize=13.5, color=BLUE)
    fig.text(.08, .12, f"P+：γ = (0.43, 0.34)；零点 {zplus[0]:+.6f}，{zplus[1]:+.6f} s⁻¹　｜　非最小相位", fontsize=13.5, color=ORANGE)
    fig.text(.08, .067, "零点定义：各自参考平衡点线性化后，(v₁, v₂) → (h₁, h₂) 的连续时间传输零点。", fontsize=12, color=MUTED)
    fig.text(.08, .03, "曲线为单次完整仿真真值，无统计汇总；正零点表示非最小相位，不表示水位发散。各面板纵轴范围不同。", fontsize=11.5, color=MUTED)
    return fig


def check_alignment(fig, name):
    """Record final rendered axes geometry, and enforce the response grid."""
    fig.canvas.draw()
    width, height = fig.get_size_inches()*72
    rectangles = [[p.x0*width, p.y0*height, p.x1*width, p.y1*height]
                  for ax in fig.axes for p in [ax.get_position()]]
    if len(rectangles) == 4:
        r = np.asarray(rectangles)
        for indices, coords in [([0, 1], [1, 3]), ([2, 3], [1, 3]),
                                ([0, 2], [0, 2]), ([1, 3], [0, 2])]:
            assert np.max(np.ptp(r[indices][:, coords], axis=0)) < 1.5
        assert np.ptp(r[:, 2]-r[:, 0]) < 1.5
        assert np.ptp(r[:, 3]-r[:, 1]) < 1.5
    return {"name": name, "rectangles_pt": rectangles,
            "alignment": "pass" if len(rectangles) == 4 else "single schematic; not applicable"}


def export(fig, name, dpi, qa_tools=None):
    # Any missing glyph in the actual render is a blocking error.
    with warnings.catch_warnings():
        warnings.filterwarnings("error", message=r"Glyph .* missing from font")
        geometry = check_alignment(fig, name)
        if qa_tools:
            from audit_panel_alignment import require_matplotlib_panel_alignment
            QA.mkdir(parents=True, exist_ok=True)
            require_matplotlib_panel_alignment(fig, json_out=QA/f"{name}.alignment.json", strict=True)
        fig.savefig(OUT/f"{name}.png", dpi=dpi)
        fig.savefig(OUT/f"{name}.svg", metadata={"Date": None})
        if qa_tools:
            fig.savefig(QA/f"{name}.pdf", metadata={"CreationDate": None})
    plt.close(fig)
    return geometry


def write_source_data(runs, datasets, font, dpi, geometry):
    columns = [datasets["p_minus"]["data"]["t"]]
    header = ["time_s"]
    report = {"font": font, "png_dpi": dpi, "svg_text": "editable text; same Chinese font as PNG",
              "claims": dict(zip(NAMES, CLAIMS)), "geometry": geometry, "runs": {}}
    for key, runner in runs.items():
        data = datasets[key]["data"]
        columns.extend(data["u_target"].T)
        columns.extend(data["target_state"].T)
        header.extend([f"{key}_v{i}_V" for i in (1, 2)] + [f"{key}_h{i}_cm" for i in range(1, 5)])
        zeros = four_tank.transmission_zeros(runner.x_ref, runner.u_ref, runner.p)
        report["runs"][key] = {"config": runner.config, "x_ref": runner.x_ref.tolist(),
            "Pi": runner.Pi.tolist(), "Lambda": runner.Lambda.tolist(),
            "transmission_zeros_per_s": np.sort(zeros).tolist(),
            "zero_io": "continuous-time local (v1,v2) -> (h1,h2)",
            "records": len(data["t"]), "quality": datasets[key]["quality"]}
    report["core_sha256"] = {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
                             for p in sorted((ROOT/"tanksim").rglob("*.py"))}
    np.savetxt(OUT/"fig4_response_data.csv", np.column_stack(columns), delimiter=",",
               header=",".join(header), comments="", fmt="%.17g")
    (OUT/"figure_metadata.json").write_text(json.dumps(report, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dpi", type=int, default=240, help="PNG resolution; at least 200")
    parser.add_argument("--qa-tools", type=Path, help="optional directory containing rendered-figure audit helpers")
    args = parser.parse_args()
    if args.dpi < 200:
        parser.error("PNG dpi 必须至少为 200")
    if args.qa_tools:
        sys.path.insert(0, str(args.qa_tools.resolve()))
    OUT.mkdir(parents=True, exist_ok=True)
    font, _ = configure_font()
    runs, datasets = simulate()
    figures = [fig1(), fig2(runs["p_minus"]), fig3(), fig4(runs, datasets)]
    geometry = [export(fig, name, args.dpi, args.qa_tools) for fig, name in zip(figures, NAMES)]
    write_source_data(runs, datasets, font, args.dpi, geometry)
    print(f"已导出 4 张 PNG（{args.dpi} dpi）与 4 张 SVG；中文字体：{font}")
    print(f"输出目录：{OUT}")


if __name__ == "__main__":
    main()
