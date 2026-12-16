# 光学参数与验收

`trace_graph(g)` 返回可序列化的追迹结果。`valid` 表示所有已执行的规则都没有 ERROR。缺参时沿用原有理想模型，`model_assumptions` 按节点列出主要假设。即使全部设参，这些计算也无法代替实测、三维净空复核和制造验收。以下数值只作演示。

## 光斑、探测器和保偏耦合

- `TargetPlane(target_waist_um=10, waist_tolerance_um=0.5, max_abs_defocus_mm=0.1)` 指定 1/e² 强度束腰**半径**和轴向偏差上限。读取 `trace["terminals"][id]["beams"]` 的 `waist_radius_um` 和 `defocus_mm`，后者为靶面相对束腰沿传播方向的有符号距离。只指定半径时，默认半径容差 ±5%，轴向容差为目标瑞利长度的 10%。可单独指定轴向容差。每束分别检查，超限报 `target_waist_mismatch` 或 `target_defocus`。
- `Photodiode(bandwidth_mhz=1)` 对同源同波长且矢量场重叠非零的每条拍频做上限检查。5 MHz 拍频仍显示在 `beats` 中，同时触发 `pd_bandwidth_exceeded`。未模拟频响滚降、跨阻放大和探测噪声。
- `FiberCoupler(mode_waist_um=500, mode_defocus_mm=0, min_overlap=0.90, required_pol="P", min_per_db=20)` 在耦合头**入射参考面**匹配等效接收模。束腰半径需将光纤基模经耦合光学反向折算到同一侧。只给旧字段 `design_diameter_mm` 仍仅检查直径和准直。指定接收模后，`mode_overlap` 是归一化空间功率重叠，`coupled_power_mw` 是入射功率乘重叠，未扣除连接器、偏振和未建模损耗。多束分别读取 `beams`。M²≠1 时拒绝由二阶矩推断基模重叠。
- 同轴 TEM₀₀ 情况下，η = 4 Im(q₁) Im(q₂) / |q₁ − q₂*|²。可用 `mode_offset_um` 与 `mode_tilt_mrad` 指定接收模相对入射模在同一横向轴上的偏移和近轴倾斜，直接积分两高斯场。默认同轴。低于 `min_overlap` 报 `fiber_mode_mismatch`。指定 `min_per_db` 后按 P/S 目标轴功率比检查，未指定仍按偏振类型检查。理想零漏光或零目标功率时 `per_db` 为 null，用 `per_passed` 区分。

## 传播、分光和损耗

`PBS`、`AOM`、三种波片、隔离器、透镜、窗片和回返镜均可给出 0 至 1 的 `transmission`，代表每次沿所用路径保留的功率比例，回返镜取功率反射率。双程逐次应用。节点的 `insertion_loss_mw` 汇总指定损耗。隔离器额定波长与光束不一致时报错。

`PBS(extinction_db=30, transmission=0.98, thickness_mm=10, refractive_index=1.5)` 对两偏振采用对称消光模型，主端与漏端的功率比为 10^(ER/10)。暗口出现非零漏光时应检查其终端。单片波片用 `retardance_error_deg`，组合波片用 `qwp_error_deg` 和 `hwp_error_deg` 叠加延迟误差。波片自动角度仍以理想目标求解，可读取实际出射 Jones 场。

PBS、波片与 AOM 默认零厚度。指定正的 `thickness_mm` 时必须同时给出 `refractive_index`。沿光线的有效几何厚度 d 在 span 内计入一次，逐次通过时 q 增加 d/n，相位按 nd 计算。假设等效平行平板，PBS 各路径采用相同厚度。未模拟离轴像差、各向异性走离和温漂。

## 双程 AOM 和离散扫描

```python
from dataclasses import replace
from optical_graph import scan_aom
from optical_graph.laser import build_graph

g = build_graph()
node = "DP1_AOM"
g.nodes[node] = replace(g.nodes[node], acoustic_velocity_m_s=4200,
                        thickness_mm=6, refractive_index=2, transmission=.9)
for t in scan_aom(g, node, [75, 80], efficiencies=[.7, .8]):
    print(t["rf_mhz"], t["terminals"]["DP1_FC"]["power_mw"], t["nodes"][node]["passes"])
```

- 在每个频点重算整个图，效率数组逐点对应，省略时使用元件的 `efficiency`。两级模型把透过功率按 η 与 1−η 分给选定衍射级和零级，忽略其他级次。缺效率时沿用理想选定级，零级功率为 null。示例 80 MHz 点双程后为 22.5 × (0.9 × 0.8)² = 11.664 mW，频移 +160 MHz。
- 每程记录入射端、插损、两束的方向、功率、频移和出射 q。水平对称布拉格模型外偏角为 2 asin(m λ f / 2v)，反向穿过同一器件取相反角增量，频移仍为 m f。未知声速时角度和相应未知方向为 null。扫描使用相同的理想回返和共轴假设，忽略透镜对离轴主光线的再成像。角度估计仅用于分析，排板使用标称 k。若已知扫描引起的纤端偏移和倾斜，需按各工况另填接收模参数。
- `zero_order_blocked` 仅声明挡光要求。每个 `passes` 条目的 `zero_order_path_verified` 固定为 false。需按实物安装和扫描范围复核零级的路径、截获点与吸收能力。

## 双镜谐振腔

```python
from optical_graph import two_mirror_cavity

r = two_mirror_cavity(length_mm=100, radius1_mm=200, radius2_mm=200,
                      wavelength_nm=780, reflectivity1=.99, reflectivity2=.99,
                      detuning_mhz=0)
print(r["waist_radius_um"], r["fsr_mhz"], r["linewidth_mhz"], r["buildup"])
```

独立解析器假设空气中球面镜、无损、完全模式匹配和单频稳态。凹面半径为正，平面用 None，反射率为功率比例。检查 0 < g₁g₂ < 1，对称共焦点单列规范对称解，其他不稳定或临界情况拒绝。用高斯本征模给出相对第一面镜的束腰位置和瑞利长度，以 Airy 函数计算功率透射、反射、腔内单向功率增强、自由光谱范围及半高全宽。低反射率时若一周期内没有半高交点，线宽和精细度为 null。此函数独立于图追迹，图内有向环路仍触发 `optical_cycle`。未求解多镜环腔、锁频动力学或热效应。

从仓库根目录运行 `python3 -B tests/physics_checks.py` 验证上述接口和负例。
