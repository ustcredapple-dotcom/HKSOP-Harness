# 设计数据库与局部修改

[Design](../architecture/database.py) 把一份 [HKSOP/0.7](../language/HKSOP-0.7.md) 文档和原始需求作为设计依据。光学图、器件表、二维布局、三维复核和交付报告都可以作为派生结果登记。结构校验只证明图的语法和拓扑有效，仍需另做物理求解和制造验收。

## 一次可重放的编辑

在仓库根目录用 Python 运行。两个操作先合并为子组，再将组替换为等效的单步表达式。外部输入和输出仍叫 `I`、`O`。

```python
import json
from architecture.database import Design

source = {
    "format": "HKSOP/0.7", "id": "sample", "mode": "candidate", "root": "G",
    "units": {"s": "1"}, "vectors": {"I": {"v": {"s": 1}}, "X": {}, "O": {}},
    "maps": {
        "G": {"op": "group", "in": ["I"], "out": ["O"], "children": ["A", "B"]},
        "A": {"op": "expr", "in": ["I"], "out": ["X"], "expr": {"X.s": ["*", 2, "I.s"]}},
        "B": {"op": "expr", "in": ["X"], "out": ["O"], "expr": {"O.s": ["*", 3, "X.s"]}}
    }
}
db = Design(source, requirements={"purpose": "检查六倍增益"})
first = db.rev
db.record("schema", {"checked": True}, expected_rev=first)
grouped = db.merge(["A", "B"], "Gain", expected_rev=first)
assert db.view("schema") is None
part = {
    "format": "HKSOP/0.7", "id": "gain", "mode": "candidate", "root": "F",
    "units": {"s": "1"}, "vectors": {"a": {"v": {"s": None}}, "b": {}},
    "maps": {"F": {"op": "expr", "in": ["a"], "out": ["b"],
                   "expr": {"b.s": ["*", 6, "a.s"]}}}
}
changed = db.replace("Gain", part, expected_rev=grouped)
copy = Design.from_dict(json.loads(json.dumps(db.as_dict())))
assert copy.rev == changed
copy.rollback(first, expected_rev=changed)
assert copy.document == source
assert copy.view("schema") is None
```

## 编辑约定

- `merge(ids, name)` 选同一父级的兄弟映射，沿用原来的孩子顺序。输入是外部传进来的矢量，输出是传到组外的矢量。叶子、公式、器件及约束均保留。选择会引起组间循环时整体拒绝。
- `replace(map_id, subdocument)` 支持叶子和嵌套组。新文档的根接管原映射 ID，输入、输出分别按端口顺序绑定，端口数量必须匹配。子图输入用 `null` 让上游提供待定值。输入输出名称变化时重写表达式、约束及 `at`，不会改动文字标签。父图约束保留，子图约束去重追加。单位和周期按字段名合并，同名定义冲突会拒绝。
- 默认把子图的局部名称改为 `原映射ID__局部名`。例如 `bindings={"knob": "u", "mid": "X"}` 将模块中的 `knob` 绑定到已有因素 `u`，将内部截面 `mid` 对应到被替换组的旧截面 `X`。因素角色、单位、工作值和取值域必须一致。若外部约束依赖已消失的内部截面或子映射，需要显式绑定。边界取点、参考系、实物和同操作重名参数的冲突会阻止提交。覆盖契约不可隐式修改。
- `document`、`requirements` 和 `history` 提供独立副本。`as_dict()` 输出普通 JSON，精确分数使用语言的 `$q` 格式。版本取文档和需求的规范 JSON 的 SHA-256。历史保存旧文档、前后版本和失效阶段，`rollback` 恢复指定历史版本并保留新的回滚事件。切回相同内容后版本相同，旧结果仍须重算。
- `record(stage, payload, expected_rev=rev)` 将计算时读取的设计版本与当前版本比较，通过后记录来源版本和结果摘要。`view(stage)` 只返回当前有效的结果，缺失或过期返回 `None`。结构编辑或回滚先验证副本，再整体提交和清空所有派生值。操作失败不改变当前记录。
- `Design.from_dict` 检查存档摘要、版本链和结果来源。摘要能发现意外改写，不证明来源身份。单个对象内部用锁保护写入。多进程持久化时，调用方还需在同一次存储事务中比较最新版本并保存。含原始工程或器件表的存档与快照应沿用来源的访问权限。

运行 `python3 -B -m unittest discover -s tests -p 'test_database.py'` 检验[编辑与回滚用例](../tests/test_database.py)。
