# 光束管与三维坐标

采用实际 STEP 固体和按波长、光斑与 q 传播的保守分段光束管。默认检查外包络 1.5 倍 1/e² 半径。校验同一冻结工程的 SHA256 和原生追迹；逐段计算相邻支架、板面与孔壁的距离。光学交互面在有明确启动/接收光口的有限范围内按有效口径处理。缺少空间登记、重选支柱后的几何或处理复合段所需数据时返回待补证。定位矩阵按源到套件、套件到载板、载板到世界的顺序复合。

[保留装配层级与坐标实测依据](design-guides/zzlab-optics-json-to-3d/zzlab-optics-json-to-3d.md)

## 补充实测几何

换柱、非零滑台位移和未登记的坐标系可随 `--geometry geometry.json` 提供。根对象以 `projectSha256` 锁定当前工程。`instances` 按实例 ID 索引，每条记录给出实际 STEP 文件 `step`、`sha256`、毫米制刚体矩阵 `sourceToKit3x4` 和定位依据 `datumEvidence`。异形主板用 `mainBoard`、`sourceToBoard3x4` 和相同的资产凭据。穿板孔用 `cutouts` 列出板坐标 `center` 与 `diameterMm`。登记实体已有的孔直接随 STEP 验证。

透光介质按实际叶件的 `index` 和 `name` 唯一指定。每个 `transmissiveOpticalLeaves` 条目都需要源 CAD 坐标系中的 `centerSourceMm`、`normalSourceXYZ`、`clearRadiusMm`、`halfThicknessMm`。仅在对应光学交互端点且整个高斯光束管落在已测有效口径时允许穿过。支架、滑台、立柱与板材逐一参与实体距离计算。

`spatialSegments` 可追加已确认的板外光段。每条带有唯一 `id`、端点身份 `source`、`hit`、毫米世界坐标 `a`、`b`、`rangeMm`、`wavelengthNm`、`m2`、折射率 `index` 与子午、弧矢两个复 q 数组 `q`、`qSagittal`。退出码 0 为通过，1 为光束管干涉，2 为占位或证据不全。加工包会核对三维回执中总装和板件 STEP 的 SHA256。

## 波段与调焦头

`HKSOP_FOCUS_ASSETS/head-registration.json` 可继续使用原有 532 nm 单项，也可提供 `{"bands":[... ]}`，每项包含完整的实模登记。每个 MFT 实例的相邻原生光段必须恰好匹配其中一项。各波段以闭区间 `wavelengthRangeNm` 描述，例如 `[555,557]`。缺省适用 531.99–532.01 nm。超出该范围须附 `lensModel`、`calibrationEvidence`、对应 STEP 和实测或设计的 `focus.bflMm`、`focus.lensFrontYmm`。沿用 MFT 的 9.55 mm 基面与插芯、光纤键位及 1 mm 行程的子件约定。其他安装结构需要单独建模。

变更波段后重跑 `prepare_geometry.py`。前镜段继承当前光段波长、M²、介质折射率及两个方向的 q，同时复验前镜位置与端面间距。程序不推算缺失的镜片色散，也不会自动把 532 nm 的数据改标到其他波长。

## 制造前的实体检查

在本技能目录执行下列命令。只给工程和 STEP 路径可复用普通光束净空检查。提供几何附件时，程序还会自动校验其中的副光端点和已声明的机械检查，正式制造仍需完整证据。

```sh
python3 scripts/check_3d_beam_clearance.py project.zzoptics.json \
  --geometry geometry.json --requirements requirements.json --selection selection.json \
  --assembly assembly.step --board-step board.step -o clearance.json
```

三份输入都需包含同一工程原始字节的 `projectSha256`。登记示意见仓库 `tests/manufacturing_checks.py` 的 `fixture()`。示例只用于接口测试。

- `requirements.json` 的 `valid` 须为 true，`assumptions` 为空数组，`checks` 至少包含一个有名称且 `passed:true` 的验收结果，所有结果都须通过。`coverage` 列出 `sweeps`、`reservations`、`sideBeams` 三组必查 ID。无相应结构时给空数组，并在 `coverage.notApplicable` 的同名字段说明原因。
- `selection.json` 逐实例提供 `mechanicalCandidates`。键为实际工程实例 ID，值含对应 `kitId` 和 `count:1`。所有缺件处理完、选型已核定后才可采用 `review:[]` 和 `manufacturing_released:true`。
- `geometry.json` 的 `spatialSegments` 追加零级光及副光，分别标记 `kind` 为 `zeroOrder` 与 `secondary`。每条给出 `datumEvidence`，起点与终点分别落在对应叶件登记的有效区域内。AOM 必须补齐零级光。双程的各次衍射分别登记，并在 `coverage.sideBeams` 锁定清单。
- `geometry.json` 的 `audit.reservations` 为单独的占位体，逐条给 `id`、世界坐标下左下后角 `minMm` 与 `sizeMm`。这些空间参与碰撞及通光检查，STEP 中无实体。实际允许通光的光闸需要用带孔模型表示。
- `audit.sweeps` 逐条给 `id`、`moving` 叶件 ID 数组、`kind`。平移 `translation` 和插拔 `insertion` 使用世界坐标位移向量 `deltaMm`，旋转 `rotation` 使用 `pivotMm`、`axis`、`angleDeg`。起点均为模型中的姿态，正反行程分别登记。每次检查一组刚性联动件与其余静止件之间的全程距离。多轴同步运动、柔性尾纤形变和随动光束仍需另行核实。
- `audit.clearanceMm` 是机械净空间距下限，默认 0。程序对全部叶件两两检查，包围盒只排除能证明分离的情况。接触面用 `audit.mates` 中的 `pair` 明确两个叶件 ID，`reason` 说明配合依据。叶件写作 `实例ID/序号:源名称`，序号从 0 起算，板为 `main-board`。仅允许静态无正体积交叠的接触，持续接触的导轨等无法通过此自由扫掠检查，需另行核实。

检查回执中的 `releaseEvidence` 锁定全部输入，`mechanicalAudit` 记录配合、最小净空下界及运动检查。退出码 1 也涵盖碰撞和无法证明全程满足净空要求的运动区间。回执只证实已登记的范围。对照原理图和设备资料复核清单完整性，仍需执行[激光板验收](laser-board-review.md)中的其余检查。
