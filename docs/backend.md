# 用 OpticalGraph v1 复算 0.7 光路

[兼容接口](../architecture/backend.py)接受 HKSOP/0.7 图，调用仓库内的 [OpticalGraph](../src/optical_graph/schema.py) 和[原追迹器](../src/optical_graph/simulator.py)。返回 `state`、`graph`、`issues`。只有转换可完成且追迹有效、至少有一段光束时才给 `pass`。它只说明该模型能运行，仍要读 `issues` 中的假设和警告。转换不确认器件选型、光机装配、耦合效率和制造状态。

## 新光路

下例给出位于束腰面的 532 nm 线偏振高斯光束，光高 62.5 mm、光束直径 1 mm、功率 10 mW。经过 150 mm 空气间隔后，在输出面读出功率。

```python
from architecture.backend import to_optical

doc = {
    "format": "HKSOP/0.7", "mode": "candidate", "id": "beam", "root": "Air",
    "units": {"lambda": "nm", "power": "mW", "s1": "mW", "s2": "mW", "s3": "mW",
              "height": "mm", "diameter": "mm", "m2": "1"},
    "vectors": {
        "I": {"v": {"lambda": 532, "power": 10, "s1": 10, "s2": 0, "s3": 0,
                    "height": 62.5, "diameter": 1, "m2": 1}},
        "O": {}
    },
    "maps": {"Air": {"op": "Propagation", "in": ["I"], "out": ["O"],
                     "params": {"length_mm": 150}}}
}
report = to_optical(doc)
assert report["state"] == "pass", report["issues"]
print(report["graph"]["trace"]["terminals"]["O"]["power_mw"])
```

- 以上输入约定指束腰处的直径和纯 P 或 S 偏振。缺少波长、功率、带功率单位的偏振分量、光高、直径、M² 或对应单位时不补值。另一种输入形式是无上游的 `LaserSource`，详见[合成双路示例](../tests/test_backend.py)。
- 外部操作 `HalfWaveplate`、`QuarterWaveplate`、`Lens`、`PBS`、`TargetPlane`、`BeamDump` 使用旧引擎同名元件参数。透镜需指定焦距、口径、种类、朝向和透过率。波片需指定快轴、口径、透过率、厚度和延迟误差。PBS 需指定口径、透过率、厚度和消光比。厚度大于零时指定折射率。PBS 以 p1 入射，输出顺序为透射 p3、反射 p2。
- 每段间隙均需用 `Propagation(length_mm)` 显式表示，或用 `bench_space` 给出 `length` 和有序 `fields=["lambda","power","s1","s2","s3"]`。距离为固定空气长度，禁止折叠。直接终止在根输出的间隙以该截面为观察面。波长、光高和孔径等数值按旧引擎浮点精度复算。
- 未表达的约束、覆盖契约、因素、外部坐标基准、实物绑定、输出断言和未知操作会得到 `unknown`，并保留原因。外部需求应在设计层另行检查。

## 旧项目回放

对 [migrate](migrate.md) 导入的光路，接口先从原文快照重新生成 0.7 意图图，按规范化数值和完整结构比较。图被修改后返回 `unknown` 和空 `graph`，防止旧数据掩盖新设计。比较一致后使用原光学输入重建旧引擎对象，重新计算所有传播、节点与终端读数。历史计算值仅保留在快照中。缺少几何定义或含未支持字段时会返回原因。只有板面摆放数据的文件不能直接转换为光路。

运行 `python3 -B -m unittest discover -s tests -p 'test_backend.py'` 可检查双路分光、往返转换、拒绝过期快照和输入完整性。
