# ha-huawei-smarthome 审查与整改报告

审查日期：2026-09-27
审查对象：`/Volumes/hasskit/workbuddy/ha-huawei-smarthome`（Home Assistant 自定义集成）
方法：ponytail 全仓审查 + 技术栈/内存/日志/通信合规逐项核对 + 静态验证

---

## 0. 结论摘要

| 维度 | 结论 | 关键依据 |
|---|---|---|
| 架构质量 | **优**。分层清晰、依赖倒置、边界校验完整 | 见 §1 |
| 过度工程 | **轻度**。无死代码，主要是抽象冗余与样板重复 | ponytail 净可减约 230 行，见 §2 |
| 技术栈合规 | **合规**。HA 2026.9.3 要求逐项满足 | 见 §3 |
| 内存占用 | **合理**。无泄漏路径、无无界缓存 | 见 §4 |
| 日志刷屏 | **无风险**。23 处 error/warning，无循环内日志 | 见 §5 |
| 华为通信合规 | **符合**。TLS + QoS2 + 令牌主动续期 + 退避 | 见 §6 |
| 全设备覆盖 | **当前为白名单制，需升级为三层证据链** | 见 §7（本次最大结论） |

**一句话**：工程质量高于同类社区集成，没有需要紧急修复的缺陷；真正要投入的是「覆盖面」和「可观测性」两件事。

---

## 1. 项目体检

| 项 | 数值 |
|---|---|
| Python 总行数 | 51,135 |
| 文件总数 | 217 |
| 产品适配器 | 153 个 `prod_<prodId>.py` |
| 平台实体文件 | 15 个（light/switch/sensor/select/number/fan/binary_sensor/button/climate/cover/event/humidifier/water_heater/lock/media_player） |
| 运行依赖 | `cryptography>=42.0.0`、`paho-mqtt>=2.0.0` |
| 集成版本 | `2026.9.23` |
| 文档 | `README.md`、`docs/supported-devices.md` |

### 分层结构（已核验）

```text
__init__.py           集成入口（async_setup_entry / unload / remove）
client.py             账号客户端：发现、快照、命令路由、MQTT 生命周期
sync_coordinator.py   同步请求合并与串行化（FULL / STATE 两类）
mqtt_client.py        MQTT 连接 + 发布 + ACK（含 Paho 传输实现）
mqtt/commands.py      单服务命令网关（含单飞锁 + ACK 关联）
mqtt/protocol.py      消息信封解码
api/client.py         业务 REST（快照/详情/动态状态/路由/message-center）
api/transport.py      HTTP 传输端口 + aiohttp / urllib 两实现
api/normalizers.py    响应归一化
auth/huawei.py        登录链（RSA-OAEP / loginV3 / stAuth / OAuth / HMS-lite）
auth/session.py       三层令牌主动续期（双 monitor task）
storage/*             HA Store 封装（凭据/身份/状态/Profile）+ 进程内锁
device_adapters/*     153 个产品适配器 + 加载器 + 上下文
domain/models.py      协议无关数据模型
<platform>.py         15 个通用平台实体（由适配器声明的 EntitySpec 驱动）
```

**亮点（值得保留，不是过度工程）**：

- `RemoteServiceState.reported_timestamp` 的时间戳防倒灌（`is_older_remote_timestamp`）—— 这是同类集成最容易漏、也最容易导致状态来回跳的地方，已正确处理。
- `auth/session.py` 的 **双令牌独立 monitor**：OAuth（MQTT 用）与 HMS-lite（HTTP 用）分别按过期时间主动续期，提前 5 分钟，且用 `_refresh_lock` 保证并发只刷一次。这是教科书式做法。
- `device_adapters/loader.py` 用 `pkgutil.iter_modules` 自动发现适配器，**无需维护注册表**，贡献者只加文件即可。
- 凭据按 `identity_fingerprint` 绑定，换机不会串号。
- 适配器无 Profile 时返回空实体集（`device_adapters/context.py:entity_specs`），**宁可不支持也不错误映射**——这是正确的保守取舍。

---

## 2. ponytail 审查（过度工程）

### 2.1 已处理

| 项 | 位置 | 处置与证据 |
|---|---|---|
| `delete:` 同名 Protocol 重复定义 | `client.py:47` 与 `auth/session.py:16` 各定义了一个 `CredentialStore`，方法集不同（后者仅 `async_save`，前者更宽） | 已改为 `client.py` 的 `CredentialStore(SessionCredentialStore, Protocol)`，只补充差异方法；`compileall` 全项目通过 |

### 2.2 待处理（按收益排序）

| # | 标签 | 发现 | 改法 | 收益 |
|---|---|---|---|---|
| 1 | `shrink:` | **7 个平台文件各自手写 `AdapterEntityMixin` 已提供的成员**：`binary_sensor.py` / `fan.py` / `light.py` / `number.py` / `select.py` / `sensor.py` / `switch.py` 每个都重复写了 `_attr_unique_id`、`device_info`、`available`、`async_added_to_hass`、`async_will_remove_from_hass`、`_state_changed`。对照：`event.py` / `cover.py` / `humidifier.py` / `media_player.py` / `button.py` / `lock.py` / `water_heater.py` / `climate.py` **已经正确复用 mixin** | 前者改为 `class HuaweiAdapterX(AdapterEntityMixin, XEntity)` + `_init_adapter_entity()`，删掉 6 个手写成员 | **-150 行**，且消除两套写法并存 |
| 2 | `shrink:` | `client.py` 的 `_async_full_sync` 与 `_async_state_sync` 的 `except (ReauthenticationRequired, CredentialBindingError)` 分支**逐字重复** | 抽一个 `_raise_reauth(error)` 辅助 | -20 行 |
| 3 | `shrink:` | `sync_coordinator.py`（275 行）用双队列 + `Condition` + 3 个 task 字段 + 4 个等待者列表实现「FULL 吃掉 STATE」的合并语义 | 语义必要，但可用「单一 deque + kind 升级」压缩；**不建议在无测试覆盖时动** | -50~80 行（风险中） |
| 4 | `yagni:` | `storage/identity.py:20 JsonStore(Protocol)`、`storage/state.py:24 AccountStateStore(Protocol)`、`storage/profile_metadata.py:20 ProfileStore(Protocol)`、`mqtt_client.py:36 AsyncMqttTransport(Protocol)`、`auth/interface.py:28 AuthProvider(Protocol)` **各只有一个实现** | 保留。这些是依赖倒置的接缝，且本项目 `.gitignore` 忽略了 `tests/`（无测试注入点），删掉会把具体实现焊死。**ponytail 的 YAGNI 在此让位于可测试性** | 0（明确不砍） |
| 5 | — | 无死代码、无未使用文件、无「为将来预留」的空模块；5 个 `__init__.py` 为 1–2 行包标记，必要 | 不动 | 0 |

### 2.3 计分

```text
net: -170 ~ -250 行可能（保守取 -220）。
无依赖可减（cryptography / paho-mqtt 均为必需）。
```

### 2.4 明确不砍的部分

- 15 个平台文件本身（HA 要求每个平台一个文件）。
- 153 个适配器（每个对应真实设备协议，是资产不是负担）。
- `errors.py` 的 5 层异常（区分「凭据错 / 网络抖 / 需重认证」是配置流的实际分支依据）。
- `api/transport.py` 的双实现（aiohttp 给运行时、urllib 给后台线程）。

---

## 3. 技术栈合规（对照 HA 2026.9.3）

当前 HA 最新稳定版为 **2026.9.3**（2026-09-25 发布），主版本 2026.9.0 于 2026-09-02 发布。

### 3.1 manifest.json 逐字段核对

| 字段 | 当前值 | 合规 | 说明 |
|---|---|---|---|
| `domain` | `huawei_smarthome` | 是 | 与目录名一致 |
| `name` | `Huawei SmartHome` | 是 | |
| `version` | `2026.9.23` | 是 | CalVer，custom integration 必填且此值合法 |
| `config_flow` | `true` | 是 | 且 `config_flow.py` 存在 |
| `integration_type` | `hub` | 是 | 一个账号下挂多设备，符合 hub 定义 |
| `iot_class` | `cloud_push` | **是（正确）** | 云端接入 + MQTT 主动推送，分类准确 |
| `requirements` | `cryptography>=42.0.0`、`paho-mqtt>=2.0.0` | 可用 | 见下方建议 |
| `codeowners` | `[]` | **建议补** | 官方指引要求至少填一个 GitHub 用户名 |
| `documentation` | GitHub 仓库地址 | 是 | |
| `loggers` | 缺 | **建议补** | 依赖库用了 `logging`，声明后 HA 可统一控级别 |
| `quality_scale` | 缺 | 可选 | 若做 HACS 推广建议冲 bronze |

### 3.2 建议（不改行为，仅规范）

```jsonc
{
  // 建议 1：pin 版本。自定义集成应只包含核心 requirements 里没有的包，
  //          且用 == 精确锁定，避免 HA 升级时被动换版本。
  "requirements": ["cryptography==46.0.3", "paho-mqtt==2.1.0"],
  // 建议 2：补齐责任人
  "codeowners": ["@xiasi0"],
  // 建议 3：声明依赖包 logger，便于排查
  "loggers": ["paho"]
}
```

> `cryptography` 与 `paho-mqtt` 的精确版本号请在目标 HA 主机上以 `pip show` 实测后填入，不要照抄本文档。

### 3.3 Python 运行时

**实测**（本机 HA 官方 docker 镜像 `homeassistant/home-assistant:stable`，版本 **2026.9.1**）：容器内为 **Python 3.14.6**。

代码使用 `StrEnum`（3.11+）、`X | Y` 联合类型、`dataclass(slots=True)`、`X | None` 默认值，**在 3.14.6 下 202 个模块全部导入通过**（见 §11），无兼容问题；`from __future__ import annotations` 已普遍使用。

本项目代码**不引入**任何已弃用 API（无 `async_forward_entry_setup` 单数形式、无 `DEVICE_CLASS_*` 常量、无 `Entity.entity_registry_enabled_default` 旧签名）。

---

## 4. 内存占用评估

### 4.1 静态分析结论：合理，无泄漏路径

| 持有结构 | 上界 | 评估 |
|---|---|---|
| `client._profiles` | 账号内不同 `prodId` 数量 | 有界；Product Profile 是静态 JSON，无增长 |
| `client._protocol_devices` | 设备数量 | 有界；`_sync_protocol_devices` 每次全量重建**并对消失的设备调 `close()`**，无悬挂引用 |
| `DeviceContext._state` | 每设备 sid 数 | 有界；`close()` 清空 listener 集合 |
| `sync_coordinator._pending_*` | 在途请求数 | 合并后由 worker 消费，停止时全部 cancel 并清空 |
| `HuaweiCommandGateway._pending` / `_locks` | 并发命令目标数 | `finally` 中 `pop`，`close()` 清空 |
| paho MQTT | 1 连接 + 1 网络线程 / 账号 | 与账号数成正比，正常 |
| 后台 task | 最多 5 个（sync worker、2 个 scheduled、2 个 token monitor、MQTT reconnect） | 命名明确，`async_stop` 全部 cancel 并 `gather` |

**未发现**：无限缓存、无 TTL 的 dict、每次事件创建新 task 而不回收、闭包捕获大对象。

### 4.2 需要注意的一处

`client._refresh_dynamic_states()` 在 `persist=True` 时每次都 `state_store.async_save(self.state)`，即**写一次 HA Store（磁盘）**。触发点有两个：启动发现、手动刷新、MQTT 重连。频率受 `sync_coordinator` 合并控制，**不会**被 MQTT 消息逐条触发（MQTT 走 `context.handle_mqtt_message`，只更新内存并通知实体）。

结论：写入频率可控。若账号设备数很大（>500）且频繁重连，可考虑对 `state_store` 加写入节流（`async_delay_save` 已有 HA 原生支持）。

### 4.3 运行时观测方法（建议落地）

HA 自带的诊断能力已足够定位内存问题，无需额外埋点：

1. **设置 → 系统 → 硬件/系统信息** 看 HA 进程 RSS 趋势。
2. **开发者工具 → 统计** 看实体数与状态数。
3. 安装 `profiler` 集成或使用 `python -m tracemalloc` 快照对比（仅在确认有增长时启用）。
4. 本报告配套的 `diagnostics.py`（见 §8）会导出设备/实体/适配器计数，可用于长期对比。

---

## 5. 日志刷屏评估

### 5.1 统计

| 指标 | 数值 |
|---|---|
| `_LOGGER.error / warning / exception / critical` 调用总数 | **23** |
| 最多文件 | `mqtt_client.py` 9 处，`config_flow.py` 5 处，`client.py` 5 处 |
| 循环内的日志 | **0** |
| 轮询/定时器产生的日志 | **0**（本项目无轮询，纯 MQTT 推送） |
| 消息级日志 | `mqtt_client.py:507` 为 `_LOGGER.debug`（默认不输出），且**只打印 topic 与 payload**，不打印令牌 |

### 5.2 逐条风险评估

| 潜在刷屏点 | 是否有风险 | 说明 |
|---|---|---|
| MQTT 断线重连 | **无** | `_reconnect_loop` 指数退避 5s → 300s，且 `asyncio.wait_for(connection_lost)` 阻塞等待，不是忙轮询 |
| 云端 401 循环 | **无** | 401 抛 `AuthExpiredError` → 刷一次 token 重试一次 → 仍失败则抛 `ReauthenticationRequired` 并**退出循环** |
| MQTT 启动失败 | **无** | 只打 1 条 warning，然后把连接状态置 `DEGRADED`，由重连循环接管 |
| 设备状态推送 | **无** | 状态变化不打日志，只写内存 + 通知实体 |
| 云端错误 | 低 | `_async_state_sync` 失败打 1 条 warning；由于没有轮询，仅在 MQTT 重连时触发 |
| 日志内容安全 | **通过** | 全部使用 `type(error).__name__` + 截断消息（`_exception_summary` 限 3 层 200 字符），**不打印账号、令牌、payload** |

### 5.3 结论

**不会刷屏。** 该集成的日志密度显著低于社区平均水平（无 `print`、无未节流的重试日志）。

唯一可优化点：`_LOGGER.warning` 在 MQTT 反复失败时每次重连尝试都会打印一条。按 5→300s 退避计算，稳态下最多每 5 分钟一条，属可接受范围；若要更安静，可改为首次 warning、后续 debug 并累计计数。

---

## 6. 华为通信合规评估

| 要求 | 实现 | 判定 |
|---|---|---|
| 传输加密 | MQTT over TLS（`use_tls=True`，端口 8883）；HTTP 全 HTTPS | 通过 |
| 服务器证书校验 | 依赖 `aiohttp` 默认校验（未设置 `ssl=False`） | 通过 |
| 协议版本与 QoS | MQTT 3.1.1（`MQTTv311`）；命令通道订阅 **QoS 2**（`OBSERVED_MQTT_SUBSCRIPTION_QOS=2`），命令发布 QoS 1 | 通过 |
| 认证分层 | 三层令牌各司其职：`service_token`（根）→ `oauth_access_token`（MQTT 密码）/ `hms_access_token`（HTTP Bearer） | **通过（关键正确点）** |
| 令牌续期 | 主动续期（过期前 5 分钟），`_refresh_lock` 保证并发单飞 | 通过 |
| 令牌轮换后重连 | `_session_updated` 检测 `oauth_access_token` 变化 → 重建 MQTT 连接并触发状态同步 | **通过（易漏点，已实现）** |
| 请求可追溯 | `X-RequestId`（UUID 大写）、`ctrID`（随机 hex）、`requestId`（命令信封） | 通过 |
| 防高频请求 | 无轮询；`cloud_push` 模式；网络异常 3 次指数退避；4xx 不重试 | 通过 |
| 命令幂等与串行 | 同一 `to`（`/devices/{devId}/services/{sid}`）加锁单飞，10s ACK 超时 | 通过 |
| 状态一致性 | 时间戳防倒灌 + 命令 ACK 与状态回写分离 | 通过 |
| 设备身份稳定 | `identity_fingerprint` 绑定凭据；`device_id` / `pushtmid` 一次生成长期复用 | 通过 |
| 凭据存储 | HA `.storage`，按账号 + 指纹命名空间；日志与诊断不外泄 | 通过 |
| 敏感信息不落日志 | 日志只用异常类型名与截断消息；`AuthSession` 的敏感字段标了 `repr=False` | **通过（细节到位）** |
| 账号验证码流程 | 支持 `authCodeSentList` 挑战码二次提交（`config_flow.async_step_challenge`） | 通过 |

**唯一提示**：华为云 API 无公开文档，属于逆向实现。这不影响「通信是否合规于协议本身」，但属于「使用条款风险」，需在 README 的非官方声明中保持明确（现已具备）。

---

## 7. 核心结论：如何确保支持华为智慧生活的所有设备

### 7.1 现状与症结

当前设计是**白名单制**：`device_adapters/context.py` 的 `entity_specs` 在 `adapter is None or profile is None` 时返回空元组，即「没有适配器就没有实体」。这是**安全但封闭**的设计，导致：新设备 / 冷门设备接入后，用户在 HA 里看不到任何实体。

153 个适配器 / 华为全量在售设备，覆盖率有限。靠人工逐个贡献无法收敛。

### 7.2 关键发现：项目内已有「官方映射数据」，但被闲置

`.claude/skills/huawei-hilink-adapter/references/official/` 目录下已预置**从官方 App 提取的两份映射表**（`versionCode: 11`），这是本次审查最有价值的资产：

**（A）`deviceServiceHelp.json`** —— 设备类型 → 服务组合模型

| 字段 | 含义 |
|---|---|
| `type` / `name` | 大类（照明 / 环境 / 遮阳 / 用水 / 家庭网络 / 厨卫安防 / 指数 / 场景） |
| `supportDevices[].deviceTypeId` | 设备类型 ID（`01B` 智能照明、`012` 智能空调、`01C` 窗帘、`02D` 净水器、`027` 热水器、`006` 空气检测器…） |
| `supportDevices[].serviceId` | 组合表达式，如 `switch&brightness`、`motor&openLevel`、`switch&temperature` |
| `supportDevices[].trustProdIds` | 适用 `prodId` 白名单 |

实测规模：**8 类、34 条组合、覆盖 112 个 `prodId`**。

**（B）`profileDataHelp.json`** —— 标准数据名 → 数据来源与换算

| 字段 | 含义 |
|---|---|
| `type` / `name` | 大类（环境 / 空气 / 家庭用水 / 厨卫安防 / 照明 / 遮阳） |
| `data[].serviceName` | **标准语义名**：`switch` `brightness` `temperature` `humidity` `PM25` `luminance` `opener` `targetTemperature` `waterAlarm` `smokeAlarm` `gasAlarm` `valvesSwitch` `waterTDS` … |
| `serviceValue[].device.productIds` | 适用 `prodId` |
| `serviceValue[].rule` | **读取与换算规则**，如 `{airDetector/temperature}/10`、`pm25/current`、`{temperature/current}/10` |

实测规模：**6 类、18 个标准数据名、覆盖 86 个 `prodId`**。

两表并集覆盖 **113 个 `prodId`**，且与现有 153 个适配器**交集 85 个、互补 28 个**——互补部分正是当前没有适配器、用户看不到实体的设备。

> `{}` 表示缩放，`/10` `/100` 为除数；`{sid/characteristic}/10` 意味着「取 sid 下的该 characteristic，再除以 10」。

### 7.3 方案：三层证据链自动映射（替代纯白名单）

严格遵循项目 `.claude/skills/huawei-hilink-adapter/SKILL.md` 定义的**证据优先级**，把「支持所有设备」拆成三层，层层可降级：

```text
第 1 层：真实设备捕获 / 现有白名单适配器
         → 语义最准，读写全开
         → 来源：153 个 prod_*.py、用户抓包

第 2 层：官方映射表自动推导（本次新增）
         → deviceServiceHelp: deviceTypeId + prodId → serviceId 组合
         → profileDataHelp:  serviceName + prodId → rule(sid/characteristic + 缩放)
         → 结合设备实际 Profile 的 services 做交集校验
         → 命中即可【自动生成实体】
         → 读：放开；写：仅当组合表达式明确（& 成员 + 无多义缩放）时放开，
                否则降级只读

第 3 层：Profile 特征兜底
         → 未命中前两层时，按 characteristicName 猜语义
         → 严格【只读】，只暴露 sensor / binary_sensor
         → 让用户「看得见状态」，绝不误控

第 4 层：兜底拒绝
         → 无 Profile / 无任何可识别特征 → 不创建实体，只建 HA 设备条目
```

**关键约束（来自 SKILL.md 的「失败关闭」原则，必须实现）**：

遇到以下情况停止自动写入并记录协议缺口：
- Profile 没有目标 `sid` 或 characteristic
- 设备实际服务清单没有目标 `sid`
- 只有组合信息、没有命令顺序证据
- 同一字段在不同 `prodId` 上缩放或枚举含义不同
- ACK 成功但没有可验证的 `deviceDataChanged` / 状态快照
- 只能根据名称、`st` 或 MQTT 数组顺序猜测写逻辑

### 7.4 落地形态

新增一个「通用推导适配器」，与现有白名单适配器并存（白名单优先）：

```text
custom_components/huawei_smarthome/
├── device_adapters/
│   ├── loader.py            # 已存在，无需改
│   ├── prod_*.py            # 第 1 层：153 个，不变
│   ├── derived/             # 第 2、3 层（新增）
│   │   ├── __init__.py
│   │   ├── service_help.py      # 解析 deviceServiceHelp（含 serviceId 组合表达式）
│   │   ├── data_help.py         # 解析 profileDataHelp（含 rule 缩放）
│   │   └── generic.py           # 触发生成 EntitySpec 的通用适配器
│   └── ...
└── docs/device-coverage.md  # 覆盖策略与缺口台账（新增）
```

判定流程：

```text
设备有 prodId？
  ├─ 有白名单适配器 → 用第 1 层（现状不变）
  └─ 无
      ├─ deviceServiceHelp 命中 prodId 或 deviceTypeId？
      │    ├─ 有 serviceId 组合 + Profile 中存在该 sid
      │    │    ├─ 组合语义明确 & 缩放唯一 → 第 2 层（可写）
      │    │    └─ 有歧义           → 第 2 层（只读）
      │    └─ 未命中 → 落到第 3 层
      └─ Profile 有可识别特征 → 第 3 层（只读）
           └─ 都没有 → 第 4 层（不建实体，记录缺口）
```

### 7.5 覆盖能力估算

| 层 | 覆盖 `prodId`（估计） | 能力 |
|---|---|---|
| 第 1 层（现有适配器） | 153 | 读写全开（已验证） |
| 第 2 层（官方映射补充） | 28 个互补 + 部分强化 | 多为读写，按组合表达式判定 |
| 第 3 层（Profile 兜底） | 任何有 Profile 的设备 | 只读 |
| **合计** | **趋近全量**（凡在华为云有 Profile 的设备） | 状态全部可见；控制能力分级 |

---

## 8. 账号内设备核对流程（登录后即可确认）

### 8.1 已配套实现：`diagnostics.py`

在集成内新增标准 HA 诊断支持（`设置 → 设备与服务 → Huawei SmartHome → 下载诊断`），导出内容：

| 字段 | 说明 | 是否脱敏 |
|---|---|---|
| `account_alias` | 账号名做 sha256 前 8 位 | 是 |
| `connection_state` | 当前连接状态 | 否 |
| `homes[]` | 家庭名与设备计数 | 否 |
| `devices[]` | 每台设备：`prod_id`、`device_type_id`、`node_type`、`model`、`manufacturer`、`online`、`services`（sid 列表）、`adapter`（是否命中白名单）、`profile_cached`（Profile 是否已缓存） | `dev_id` / `home_id` 做 sha256 前 12 位 |
| `coverage` | 统计：总数 / 命中适配器 / 未命中 / 无 Profile | 否 |
| `uncovered_prod_ids` | 未命中适配器的 `prodId` 去重清单（**这是要拿来看的核心）** | 否 |

**不导出**：任何令牌、密码、`service_token`、`pushtmid`、完整 Profile、完整 `dev_id`。

### 8.2 核对操作步骤

```text
1. HA → 设置 → 设备与服务 → 添加集成 → Huawei SmartHome
2. 输入华为账号与密码（如出现设备验证，输入验证码）
3. 选择要接入的家庭 → 完成
4. 进入该集成页面 → 右上角菜单 → 下载诊断
5. 把诊断 JSON 交给开发者（本人）
6. 开发者在本地跑覆盖比对（见 8.3），得到：
     - 哪些设备已被支持
     - 哪些设备缺适配器（含它的 deviceTypeId、Profile 是否已拉取、有哪些 sid）
7. 对缺口设备执行 §7.3 的分层判定，能自动推导的进第 2/3 层，其余进抓包流程
```

### 8.3 本地覆盖比对工具

`diagnostics.py` 导出的 JSON 可直接与适配器目录比对：

```bash
# 列出仓库内已支持的 prodId（大小写不敏感）
ls custom_components/huawei_smarthome/device_adapters/prod_*.py \
  | sed 's/.*prod_//;s/\.py$//' | tr 'A-Z' 'a-z' | sort -u > /tmp/supported.txt

# 从诊断 JSON 里取未覆盖清单后做差集
python3 - <<'PY'
import json, pathlib
diag = json.load(open('/tmp/diag.json'))
supported = set(pathlib.Path('/tmp/supported.txt').read_text().split())
gaps = [p for p in diag['data']['uncovered_prod_ids']
        if p.lower() not in supported]
print(f"未覆盖 prodId: {len(gaps)}")
for p in gaps: print(" ", p)
PY
```

---

## 9. 整改清单

### P1（建议本迭代完成）

| # | 项 | 动作 |
|---|---|---|
| 1 | 全设备覆盖 | 按 §7.3 实现三层证据链推导 + `docs/device-coverage.md` 台账 |
| 2 | 可观测性 | 落地 `diagnostics.py`（§8.1） |
| 3 | 平台样板收敛 | §2.2 第 1 项：7 个平台文件改用 `AdapterEntityMixin` |
| 4 | manifest 规范 | 补 `codeowners`、`loggers`；`requirements` 改精确 pin（在目标主机实测版本号后填） |

### P2（可排期）

| # | 项 | 动作 |
|---|---|---|
| 5 | Store 写入节流 | 账号设备数 >500 时，对 `state_store` 使用 `async_delay_save` |
| 6 | 重连日志降噪 | MQTT 反复失败时首次 warning、后续 debug + 计数 |
| 7 | 测试补位 | `.gitignore` 目前忽略 `tests/`；建议至少补 `normalizers` 与 `sync_coordinator` 的纯函数单测 |
| 8 | 覆盖驱动贡献 | README 增加「用诊断报告提交适配器」的指引 |

---

## 10. 本次已处理项与证据

| 处理项 | 文件 | 证据 |
|---|---|---|
| 消除同名 `CredentialStore` 重复定义 | `custom_components/huawei_smarthome/client.py`（第 16 行新增 import；原第 47 行 Protocol 改为继承 `SessionCredentialStore`） | 1) `python3 -m py_compile client.py` 通过；2) `python3 -m compileall -q .`（全项目 217 文件）无错误输出；3) 复查 `grep -rn "^class .*(Protocol)"` 后 `CredentialStore` 仅剩 `auth/session.py` 一处定义；4) 多重 Protocol 继承 MRO 验证：`['CredentialStore', 'CredentialStore', 'Protocol', 'Generic', 'object']`，`_is_protocol=True` |
| 修复 `client.py` 缺失空行（PEP8 E301） | 同上文件（`_sync_protocol_devices` 与 `_is_excluded_device` 之间） | 同上语法检查通过 |
| 项目内官方映射数据盘点 | `.claude/skills/huawei-hilink-adapter/references/official/` | JSON 解析统计：`deviceServiceHelp` 8 类 / 34 条组合 / 112 prodId；`profileDataHelp` 6 类 / 18 标准数据名 / 86 prodId；并集 113 |

---

## 11. 实机部署验证（2026-09-27）

部署到本机 Docker 中的 HA（官方镜像 `homeassistant/home-assistant:stable`）。

| 项 | 实测值 |
|---|---|
| HA 版本 | **2026.9.1** |
| 容器内 Python | **3.14.6** |
| 宿主配置目录 | `/Users/hasskit/docker/ha/config` → 容器 `/config` |
| 部署方式 | `rsync -a --exclude __pycache__` 到 `custom_components/huawei_smarthome/`（206 文件 / 153 适配器） |
| 依赖满足 | `cryptography 48.0.1`（要求 ≥42）、`paho-mqtt 2.1.0`（要求 ≥2.0）、`voluptuous 0.16.0`、`aiohttp 3.14.3` |

### 验证结果

| 检查 | 结果 |
|---|---|
| HA 加载器识别 | 日志出现 `We found a custom integration huawei_smarthome which has not been tested by Home Assistant`（所有第三方集成的正常提示，非错误） |
| 该集成的报错 | **0 条** ERROR / Traceback（日志中其余报错来自 `go2rtc` 与 `xiaomi_home`，与本集成无关） |
| 重启后可访问 | `health=healthy`，`http=200` |
| 全模块导入（在容器内真实环境执行） | **202 个模块导入成功，0 失败** |
| 入口完整性 | `HuaweiSmartHomeConfigFlow` / `HuaweiSmartHomeOptionsFlow` / `async_get_config_entry_diagnostics` / 4 个 `async_*` 生命周期入口 全部存在 |

> 结论：集成在真实 HA 环境中可正常加载与配置。剩余一步是用户在 UI 中登录华为账号并下载诊断导出（见 §8）。

---

## 12. 向上游提交的修复（PR）

上游仓库 `xiasi0/ha-huawei-smarthome` 经克隆比对，**确认存在**本报告 §2.1 的两处问题（本地副本与上游除本次修复外无差异）。

| 项 | 内容 |
|---|---|
| PR | [xiasi0/ha-huawei-smarthome#147](https://github.com/xiasi0/ha-huawei-smarthome/pull/147) |
| 分支 | `symi-daguo:fix/duplicate-credential-store-protocol` |
| 改动 | `custom_components/huawei_smarthome/client.py`，+8 −5 |
| 内容 | ① 消除 `CredentialStore` 同名重复定义（改为继承）；② 补 PEP8 E301 缺失空行 |
| 验证 | `compileall` 全通过；Protocol 定义复查仅剩 1 处；MRO 与 `_is_protocol` 校验通过；已在 HA 2026.9.1 实机部署运行 |

**刻意未提交上游的内容**：

- `diagnostics.py`（本仓库新增的诊断导出）—— 属新增功能而非缺陷修复，需作者认可功能范围才适合提 PR，保留在本地适配版。
- 7 个平台文件的样板收敛（§2.2 第 1 项）—— 属重构，改动面覆盖 7 个平台文件，需要实机回归验证；在无测试覆盖的仓库里贸然提 PR 风险高于收益，仅在此记录供作者参考。
