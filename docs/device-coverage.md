# 设备覆盖策略与缺口核对

本文件说明本集成**如何从「白名单」演进为「全设备可见」**，以及用户如何确认自己账号里的设备是否被支持。

---

## 1. 当前设计：白名单

`device_adapters/context.py` 的 `entity_specs` 在 `adapter is None or profile is None` 时返回空元组：

```python
@property
def entity_specs(self) -> tuple[EntitySpec, ...]:
    if self.adapter is None or self.profile is None:
        return ()
    return self.adapter.entities(self)
```

即**没有适配器就不创建实体**。这是安全但封闭的取舍：避免错误映射，代价是冷门设备接入后「什么都没有」。

已接入清单见 [supported-devices.md](supported-devices.md)。

---

## 2. 可用的官方映射数据（新增覆盖的杠杆）

`.claude/skills/huawei-hilink-adapter/references/official/` 下预置了从官方 App 提取的两份映射表（`versionCode: 11`）：

| 文件 | 内容 | 实测规模 |
|---|---|---|
| `deviceServiceHelp.json` | 设备类型 → 服务组合模型：`deviceTypeId`（如 `01B` 智能照明、`01C` 窗帘、`012` 智能空调、`02D` 净水器）+ `serviceId` 组合表达式（`switch&brightness`、`motor&openLevel`）+ `trustProdIds` | 8 类 / 34 条 / 112 个 `prodId` |
| `profileDataHelp.json` | 标准数据名 → 数据来源与换算：`serviceName`（`switch` `brightness` `temperature` `humidity` `PM25` `opener` `targetTemperature` …）+ `rule`（如 `{airDetector/temperature}/10`、`pm25/current`） | 6 类 / 18 个标准数据名 / 86 个 `prodId` |

两者并集覆盖 **113 个 `prodId`**，与现有 153 个适配器的交集为 85 个 —— 互补的 28 个正是当前「看不到实体」的盲区。

`{}` 表示缩放，`/10` `/100` 为除数；`{sid/characteristic}/10` 意思是「取该 sid 下的该 characteristic，再除以 10」。

---

## 3. 目标架构：三层证据链

证据优先级（与 `huawei-hilink-adapter` 技能一致）：

```text
1. 真实设备捕获 / 现有白名单适配器   → 读写全开
2. 官方映射表自动推导               → 命中即可建实体；写权限按组合表达式判定
3. Profile 特征兜底                 → 严格只读（sensor / binary_sensor）
4. 全部落空                         → 不建实体，只建设备条目并记录缺口
```

判定流程：

```text
有 prod_<prodId>.py？
  ├─ 有 -> 第 1 层（现状不变）
  └─ 无
      ├─ deviceServiceHelp 命中 prodId 或 deviceTypeId？
      │    ├─ 组合语义明确 & 缩放唯一 -> 第 2 层（可写）
      │    └─ 有歧义               -> 第 2 层（只读）
      └─ Profile 有可识别特征 -> 第 3 层（只读）
           └─ 都没有 -> 第 4 层（记录缺口）
```

### 失败关闭（必须遵守）

出现以下任一情况，**停止自动写入**并记录缺口：

- Profile 没有目标 `sid` 或 characteristic
- 设备实际服务清单没有目标 `sid`
- 只有组合信息、没有命令顺序证据
- 同一字段在不同 `prodId` 上缩放或枚举含义不同
- ACK 成功但没有可验证的 `deviceDataChanged` / 状态快照
- 只能根据名称、`st` 或 MQTT 数组顺序猜测写逻辑

---

## 4. 确认自己账号内的设备是否被支持

集成已内置 Home Assistant 标准诊断导出。

**操作**：

```text
设置 -> 设备与服务 -> Huawei SmartHome -> 右上角菜单 -> 下载诊断
```

**导出内容**（`dev_id` / `home_id` / 账号名均已哈希脱敏；不含任何令牌、密码、完整 Profile）：

| 字段 | 说明 |
|---|---|
| `coverage` | 总数 / 命中适配器 / 未命中 / 已创建实体数 / 未命中且无 Profile 数 |
| `coverage.missing_by_prod_id` | 未命中适配器的 `prodId` 出现次数排行 |
| `devices[]` | 每台设备：`prod_id`、`device_type_id`、`node_type`、`model`、`manufacturer`、`online`、`service_ids`、`adapter`（matched / missing）、`profile_cached`、`entities` |
| `profiles_cached` | 已缓存的 `prodId` 列表 |

**拿它做覆盖比对**：

```bash
# 1) 列出仓库已支持的 prodId
ls custom_components/huawei_smarthome/device_adapters/prod_*.py \
  | sed 's/.*prod_//;s/\.py$//' | tr 'A-Z' 'a-z' | sort -u > /tmp/supported.txt

# 2) 与诊断 JSON 求差集
python3 - <<'PY'
import json, pathlib
diag = json.load(open('/tmp/diag.json'))["data"]
supported = set(pathlib.Path('/tmp/supported.txt').read_text().split())
gaps = sorted({d["prod_id"] for d in diag["devices"]
               if d["adapter"] == "missing" and d["prod_id"]})
print("未覆盖设备：", len(gaps))
for p in gaps:
    hit = "有Profile" if p.lower() in {x.lower() for x in diag["profiles_cached"]} else "无Profile"
    print(f"  {p}  {hit}")
PY
```

---

## 5. 提交一个新设备适配器

1. 按 `supported-devices.md` 确认该 `prodId` 尚未接入。
2. 在诊断 JSON 里找到该设备，看它有哪些 `service_ids`。
3. 对照官方映射表判定分层（可写 / 只读 / 不支持）。
4. 新增 `device_adapters/prod_<prodId>.py`，导出 `ADAPTER`（实现 `HuaweiProductAdapter`，含 `prod_id` 与 `entities()`）；可参考 `prod_100z.py`。
5. **用真实设备验证每个读写动作**，不要复用未验证的其他产品规则。
6. 同步更新 `supported-devices.md`。

参考：`device_adapters/api.py` 定义了 `EntitySpec`（`platform` / `key` / `name` / `state` / `actions` / `metadata` / `event_decoder` / `availability`）。
