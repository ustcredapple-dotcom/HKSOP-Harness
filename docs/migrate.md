# 从旧项目恢复光路意图

[导入器](../architecture/migrate.py)接受 `hksop-optical-graph-v1` 及版本 1 的 `zzlab-optics-project`。它生成符合 [HKSOP/0.7](../language/HKSOP-0.7.md) 的 `intent` 文件，并保存可恢复的原始数据。导入只检查结构、端口与拓扑。光学、机械和实物验收仍须另做。

## 在项目根目录执行

以下示例读取一个光路文件。也可将输入换成 `project.zzoptics.json`。输出路径须空闲，以免覆盖已有数据。

```python
from pathlib import Path
from architecture.migrate import migrate, restore
from language.hksop07 import period_core as core

source = core.loads(Path("trace.json").read_text(encoding="utf-8-sig"))
result = migrate(source)
core.validate(result)
info = result["meta"]["migration"]
print(info["connectivity"], info["unresolved_routes"])
print([(k, s["bench_op"], s["visits"]) for k, s in info["devices"].items()])
serialized = core.dumps(result)
assert restore(core.loads(serialized)) == source
with Path("intent.json").open("x", encoding="utf-8") as out:
    out.write(serialized)
```

`restore` 返回导入时的原文档数据。它不会将导入后的修改合并回旧文件，也不承诺保留原缩进或字节序。迁移文件中的 `meta.migration.original_json` 含完整输入，包括可能存在的内部备注、器件和路径。应按原项目的保密范围保存，发布示例请单独构造匿名数据。

## 如何判读导入结果

| `connectivity` | 依据 | 后续处理 |
|---|---|---|
| `declared` | 原设计明确给出节点、端口及连接 | 检查往返路径、暗端口和实际尺寸 |
| `planning_only` | 板面文件含 `layout.planningConnections` | 核图后补齐真实端口、局部坐标、传播长度 |
| `unknown` | 无连接，或检测出未展开的环路 | 保留资料和器件索引，等待补充光路 |

- `devices` 按原 ID 建索引。旧节点参数保存在 `params`，板面实例的其余字段保存在 `placement`，包括存在的 `kitId`、位置、姿态及子板关联。原板面、子板和型号清单分别见 `board`、`subBoards`、`catalogReferenced`。迁移不根据零件之间的直线距离推断连线。
- `visits` 记录一个实物的各次作用。双向链在折返点展开，正反程使用不同映射和矢量，同一实物沿用同一 `hardware`。有去程和返程的支路出口依据原有序光束记录判断归属，缺少证据的出口独立留空，列入 `unresolved_routes`。只有规划边时，显式成对的相反连接按首次出现方向作候选去程，仍需核实方向。若路径包含无法展开的反馈，保留原始数据并返回 `UnresolvedLayout`。
- 每一方向的物理连接只建一个 `Propagation`。原端口在 `params.from` 与 `params.to`，原链接见 `link_id`，板面规划边按原数组从零编号。优先保留已解析的空气长度，其次取原来的精确距离，资料不足时 `length_mm` 为 `null`。同一段上的多个波长或光束均可通过 `beam_indices` 找回，不把这些记录当成多根独立通道。原约束、跨度和历史模拟值保留在原始快照中，不直接当成新验收条件。
- `bench_op` 是 [bench@1](models.md) 中的候选映射。确认基底、正负号、T/R 端口顺序、波长、损耗、硬件型号与共享调节因素后再绑定。板面映射带 `Planned_` 前缀。无连接时只有一份库存记录，不产生光束。迁移结果只作设计输入，`geometry` 和 `physics` 均为 `unknown`，`manufacturing_released` 为 `false`。

可用 `python3 -B -m unittest discover -s tests -p 'test_migrate.py'` 运行[合成示例测试](../tests/test_migrate.py)。
