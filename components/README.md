# LBTEK 器件选型与实体绑定

[选型目录](lbtek.json) 记录 2026-12-17 核对的 91 个条目。各条的 `source` 指向厂家产品表。光学件全为 LBTEK。三种 Kungshu 镜架保留原型号，`proxy_sku` 给出借用参数的 LBTEK 参考款。目录只用于筛选，具体装配通过 `HKSOP-Components/1` 进行绑定。

## 在项目根目录复算

```sh
python3 -B language/hksop_language.py solve components/steering.json --model ray1@2 --components components/steering-components.json
python3 -B -m unittest discover -s tests -p test_components.py
```

[单镜示例](steering.json) 用 [实体绑定](steering-components.json) 把 Kungshu LOUC1-DR 的一个机械轴关联到映射 M，镜片为 LBTEK BDM1-UVA。工作波长 399 nm。近轴展开计算中，镜面转动 10 µrad，反射光方向改变 20 µrad，传播 100 mm 后横向改变 2 µm。因此目标的名义解是 `tipA = 10`。示例主动限制局部扫描到 ±100 µrad，未做锁定稳定性或功率验收。

## 选择及绑定

```python
from components import catalog, select, native_lens, native_mount
from language.hksop06.lang_core import dumps

assert select("mirror", 399, diameter_mm=25.4) == ["BDM1-UVA"]
assert select("aom", 399, rf_mhz=100, min_clear_mm=1) == ["AOM10-399-100"]
assert select("aom", 556) == []
assert catalog()["LOUC1-DR"]["proxy_sku"] == "MT-AM1S5"

# 同一镜片去程、回程各有一个映射，共用实体。
lens = native_lens("CX20613-A", 399, ["L_out", "L_return"], instance="L1")
mount = native_mount("LOUC1-DR", ["M"], instance="holderA",
                     axis="tipA", turns=0, limit_urad=100)
print(dumps(mount))
```

- `select` 按型号排序。光学波段为闭区间，单线只匹配该波长。镜架可传 `None` 作为波长。普通字段精确匹配，数值条件可加 `min_` 或 `max_` 前缀。未知值不能满足筛选条件。
- `catalog()` 返回副本，小数由 Language 读为精确有理数。请用 `dumps` 写回。目录中的 `clear_mm` 表示有效通光尺寸。以比例给出的反射镜与宽带 PBS 按外径或边长乘以通光比例换算。斜入射另验束斑投影和机械遮挡。
- `native_lens` 和 `native_mount` 返回独立的原生器件包，传给 `compile07.compose(..., models=[ray_gain], catalogs=[...])`。映射的 `op` 分别为 `lens` 和 `mirror`。同一实物再次经过时把多个操作 ID 放到同一个 `maps` 列表。不同镜架要用独立的 `instance` 和 `axis`。不要在映射中重复定义绑定包已经提供的参数。

## 参数边界

| 类别 | 采用范围 |
|---|---|
| [介质反射镜](https://lbtek.com/product/77) | `r_avg_gt` 是指定波段及入射角范围的平均反射率下限。不能用作各激光线实测反射率。399 nm 在 UVA 膜系内，低于 A 膜系的 400 nm 下限。 |
| [N-BK7 平凸透镜](https://www.lbtek.com/product/18)与 [UVFS 平凸透镜](https://www.lbtek.com/product/25) | 绑定使用厂家设计波长 587.6 nm 的标称焦距。波段筛选不补偿色散，实际焦距、主平面与机械距离须单独核定。 |
| 波片和 PBS | 波片的 `sleeve` 是套筒接口。PBS 的 `edge_mm` 是棱镜边长。消光比 `extinction_gt` 对应 Tp/Ts。以 `_gt` 结尾的量是严格下界，带 `avg` 的量描述平均值。 |
| [AOM](https://en.lbtek.com/product/494) | 记录额定射频和通光孔径，调谐范围、指定级次效率留空。532±20 nm 系列上限为 552 nm，不覆盖 553 或 556 nm。369、553、556、935 nm 均暂无本目录匹配的 AOM。 |
| [准直器](https://www.lbtek.com/product/986) | FC/APC。直径为外壳直径。表列焦距无法单独决定模式匹配效率、偏振或光纤远端功率。 |
| [LBC1](https://lbtek.com/product/578?path=147%2F159) 与 [LBT1](https://www.lbtek.com/product/286?fid=147&sid=159) | 仅列连续光。LBC1 从 400 nm 起，369/399 nm 仅筛到 LBT1。型号和功率只是初筛，仍需校核光斑、照射条件、散热和安装空间。 |
| 镜架 | LOUC1-DR 和 LOUC1-LL 参考 [MT-AM1S5](https://www.lbtek.com/product/384?path=36%2F103%2F202)，LOUC2-DL 参考 [MT-AM2S5](https://m.lbtek.com/product/1267)。调节量为机械轴每转的度数，反射倍数由光线模型处理。角度范围 ±4° 为参考款机械行程，远离中心时单平面近轴近似需复核。`turns` 按螺杆转数计。电机步数、回程差与锁紧误差未标定。 |

选型结果只代表所填条件与资料表相符，不构成采购或制造放行。

## 从设计结果生成初筛清单

调用 `components.selection.suggest(data, project)`。输入为实际排板后复算的 OpticalGraph 和布局，输出按器件 ID 列出候选、待确认事项及未匹配原因。记录光束直径（mm），按原设计的 1.5 倍直径加 0.2 mm 计算通光需求，45° 转向镜还考虑束斑投影。双波片的两个 `required_groups` 都要选。未知的通光尺寸会列入复核。若硬件明确指定了孔径且候选参数缺失，则不通过该条件。

[10:90](https://en.lbtek.com/product/430) 和 [50:50](https://en.lbtek.com/product/432) 均为非偏振立方，`reflect_ratio` 为名义反射份额。这类候选用于 NPBS，不能按相同分光比替换取样平板。光源、目标面和预留快门空间不参与选型。缺失波长、目录无匹配、射频或通光不符时，记录为 `unresolved`。
