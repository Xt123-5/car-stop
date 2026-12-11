# 智慧停车管理系统

校园 / 园区停车场的进出场、计费、月卡与异常处理一体化系统。单机可离线运行，不依赖外网 CDN、不依赖云服务。

- 后端：Django 4.2（Python 3.9 已验证）
- 数据库：MySQL 8（当前使用）/ SQLite（改 `.env` 一行即可退回）
- 前端：Bootstrap 5 + 原生 JS + ECharts 5（全部已本地化到 `static/vendor/`）
- 识别：车牌识别封装层可插拔，未安装 hyperlpr3 时自动降级为人工录入（合法分支，不是报错）

---

## 一、5 分钟跑起来

```powershell
cd C:\Users\xt333\projects\car-stop

# 1. 装依赖（用项目自带虚拟环境，里面已含 Django 与车牌识别库）
.venv\Scripts\python.exe -m pip install -r requirements.txt

# 2. 建表
.venv\Scripts\python.exe manage.py migrate

# 3. 灌演示数据（车场、车道、60 个车位、计费规则、18 台车、6 张月卡、118 条记录、9 台在场车、4 条异常）
.venv\Scripts\python.exe manage.py seed_demo --reset

# 4. 启动
.venv\Scripts\python.exe manage.py runserver 127.0.0.1:8000
```

> **必须用 `.venv` 里的解释器**。系统里的 `py -3.9` 只装了 Django，没有 `hyperlpr3 / onnxruntime / opencv`，用它启动会出现「引擎：未安装（降级人工）」。
> 最省事的方式：直接双击项目根目录的 **`启动.bat`**，它已经写好用 `.venv` 启动。

浏览器打开 <http://127.0.0.1:8000/login/>

| 账号 | 密码 | 角色 |
|---|---|---|
| `admin` | `admin123` | 管理员（可进 Django 后台 `/admin/`） |
| `cashier` | `cashier123` | 收费员 |

> 验证码是 4 位图形码，看不清点图片刷新。演示环境故意保留验证码，答辩时能讲"登录防爆破"。

---

## 二、目录结构

```
car-stop/
├─ manage.py
├─ requirements.txt
├─ .env.example               # 复制成 .env 后按需改，不提交
├─ config/
│  ├─ settings.py             # 环境变量驱动：DB、阈值、幂等窗口、超时判定
│  ├─ urls.py
│  └─ wsgi.py
├─ parking/
│  ├─ models.py               # 11 张业务表
│  ├─ views.py                # 页面 + Ajax 接口（约 800 行）
│  ├─ forms.py                # 服务端校验
│  ├─ middleware.py           # 全站登录拦截（带白名单）
│  ├─ urls.py                 # 路由表
│  ├─ admin.py
│  └─ management/commands/seed_demo.py
├─ utils/
│  ├─ billing.py              # 计费纯函数（可单测、可人工复算）
│  ├─ plate.py                # 识别封装 + 降级 + 车牌校验
│  ├─ excel.py                # 导入/导出
│  ├─ spaces.py               # 车位落位：进场分配、出场释放
│  └─ common.py               # 统一响应、车牌归一化
├─ templates/                 # 15 个模板（页面 + 局部片段）
├─ static/
│  ├─ css/app.css             # 主题：深墨蓝顶栏 + 仪表盘绿
│  ├─ js/app.js               # 请求封装 / Toast / Modal / 确认框
│  ├─ js/capture.js           # 摄像头抓拍
│  ├─ js/passage.js           # 进出场交互编排
│  └─ vendor/                 # bootstrap、echarts 本地文件（离线可用）
├─ scripts/smoke_test.py      # 30 项端到端冒烟测试
└─ db.sqlite3                 # 已 migrate + 已灌种子数据
```

---

## 三、数据模型（10 张表）

| 表 | 作用 | 关键设计 |
|---|---|---|
| `ParkingLot` | 车场 | 总车位 `total_spaces`，用于满位拦截 |
| `Lane` | 车道 | **`direction` 决定这是入口还是出口**，同一条车道不会两用 |
| `ParkingSpace` | 车位 | `zone` 分区 + `record` 绑定当前在场记录，进场占位、出场释放 |
| `Vehicle` | 车辆档案 | 车牌唯一；可绑月卡；临停车不建档也能跑 |
| `MonthlyCard` | 月卡/年卡 | 有效期区间 + 类型 + 状态，到期自动失效 |
| `BillingRule` | 计费规则 | 免费时长、首段价、后续单价、取整粒度、日封顶 |
| `ParkingRecord` | 通行流水 | 存 **车牌快照**，`vehicle` 外键可为空；四金额分列 |
| `PassageEvent` | 幂等占位 | `(车牌, 车道, 方向, 分钟桶)` 唯一约束，数据库级去重 |
| `Anomaly` | 异常台账 | 5 类异常，处理人/时间/备注可追溯 |
| `OperationLog` | 操作日志 | 谁在什么时候对哪台车做了什么 |

### 为什么流水要存车牌快照

`ParkingRecord.plate` 独立于 `vehicle` 外键：临停车没建档、事后才建档、档案被改名，历史流水都必须保持当时的车牌。台账是账，不是视图。

### 四金额分离

`base_amount`（应收原价）、`discount_amount`（优惠）、`payable_amount`（应收）、`paid_amount`（实收）。
**算钱和收钱是两件事**：出场只负责"算出应收"，状态置 `unpaid`；收款接口 `/api/pay/` 才置 `paid` 并落实收。这样"出场了但没付钱"是一种可统计、可催缴的正常状态，而不是脏数据。

---

## 四、核心业务逻辑

### 1. 进场 / 出场怎么判定（不靠猜）

三级校验，顺序固定：

1. **车道定方向** —— 入口车道收到的就是进场请求，出口车道收到的就是出场请求。方向不写在识别结果里，写在物理位置上。
2. **台账验状态** —— 进场时查"这台车有没有未结束的在场记录"；出场时查"有没有可配对的入场记录"。没配对就是 `NO_ENTRY` 异常。
3. **时间窗去重** —— 同车牌 + 同车道 + 同方向 + 同一分钟桶，`PassageEvent` 唯一约束兜底，重复抓拍直接返回上次结果，不重复建单。

三种结果的语义要分清：

| 返回 | 含义 | 触发条件 |
|---|---|---|
| `ENTRY` / `EXIT` | 正常通行 | 状态校验通过 |
| `IDEMPOTENT` | 同一次通行的重复抓拍 | 距上次 ≤ 60 秒（或同分钟桶） |
| `DUP_ENTRY` | 车还在场，又刷了一次进场 | 已在场 **且** 距入场 > 60 秒 |

> 为什么用数据库唯一约束而不是内存缓存：单进程演示看不出差别，但多进程部署（gunicorn 多 worker）时内存缓存必失效，唯一约束不会。

### 2. 临时停车怎么闭环

```
入场（不建档也能进） → 出场算钱 → unpaid（待缴费） → 收费 → paid（已收费）
                                    ↘ 未付款离场 → debt（欠费，可追缴）
```

- 免费时长（默认 15 分钟）**整单判定**：不足 15 分钟直接 `free`，一分不收。
- 出场不收款也能放行，落 `unpaid`；收费员随后在记录页点"收款"补记。系统不强迫"先付后出"，因为现实里出口堵车时先放行是常态。
- 已收款记录要作废，走 `/api/records/void/`，留痕不留账。

### 3. 买断车位 / 月卡 / 年卡怎么处理

**权益（Entitlement）和优惠（Promotion）分开建模**：

- 月卡 / 年卡 → `MonthlyCard`，在**出场结算**时按 `entry_time.date()` 判断当天是否在有效期内（不是按出场时间，避免跨零点到期误判）。
- 有效期内 → 直接 `monthly`，应收 0，不参与计费公式。
- 买断车位 → 本质是"有效期极长的月卡"，用同一张表，`card_type` 区分，不为它单开一张表。
- 活动 / 优惠 → `BillingRule` 的费率参数 + `discount_amount` 字段，落在流水上，事后能复盘"这笔为什么便宜了 5 块"。

### 4. 计费是纯函数

`utils/billing.py::calculate(entry, exit, rule, card=None)` —— 不碰数据库、不碰 request，输入时间与规则，输出账单：

- **跨自然日按 0 点切段**（不是按 24 小时整除）。22:00 进、次日 08:00 出 = 2 段，各自套日封顶。
- 每段：`首段一口价 + ceil(超出分钟 / 取整粒度) × 单价`，段内先封顶再累加。
- 返回 `Bill(minutes, base_amount, payable, detail_text, is_monthly, segments)`，`detail_text` 直接展示给收费员，可人工复算。

默认规则：免费 15 分钟 / 首 60 分钟 5 元 / 之后 2 元每小时 / 15 分钟取整 / 单日封顶 30 元。

### 5. 异常是一等公民

不停机、不吞错，全部落 `Anomaly` 台账，10 分钟内同车牌同类型自动去重（避免刷屏）：

| 类型 | 场景 | 处理方式 |
|---|---|---|
| `no_entry` | 出口识别到车，但没有入场记录 | 补录入场时间后结算 |
| `dup_entry` | 车还在场，又进场 | 人工核实是否套牌 / 识别错 |
| `low_conf` | 识别置信度低于阈值 | 人工确认车牌后放行 |
| `lot_full` | 车位已满 | 拒绝入场并记录 |
| `timeout` | 在场超过 24 小时 | 手动扫描生成，催缴或拖车 |

低置信只在 `0 < confidence < 0.80` 时记录；识别引擎整个缺失（confidence=0）不刷屏，走人工录入分支。

### 6. 车位图：每一格都挂着一条记录

`ParkingSpace` 不是装饰表：`record` 外键直接指向那条在场记录，`occupied_since` 记录占用起始时间。

- **进场落位**：买断位按登记车牌留位（`owner_plate` 匹配且空闲）→ 其余车辆按"区域 + 编号"先到先得 → 无位可停时返回空，由满位拦截兜底。
- **出场释放**：结算时立即解绑，车位图不会留下"已离场还红着"的鬼影。
- **图上每个红格**：显示车牌与已停时长，点击直达 `/records/?q=车牌` 的流水。
- 页面 `/spaces/` 和接口 `/api/spaces/` 共用同一个装配函数 `_space_board()`，两边数据不可能不一致。

> 诚实说明：这里没有地磁 / 车位相机，落位是**软件引导分配**（进场即占位）。真实车场若已装车位传感器，把 `utils/spaces.py::allocate` 换成传感器回调即可，视图层不用动。

### 7. 车道管理：方向是物理事实，改不了

车道不是"参数表里随手改的一个下拉项"，而是**现场设备的物理归属**——东侧道闸只能进、西侧道闸只能出。所以系统把这条约束硬编码进业务层：

- **入口车道只进、出口车道只出**。方向存在 `Lane.direction`，进出场工作台的下拉框只列各自方向、且处于启用状态的车道。
- **停用即从下拉框消失**，但历史流水仍挂在这条车道上（`SET_NULL` 会丢追溯，所以删不得）。
- 页面 `/lanes/` 提供完整的增 / 改 / 停用 / 删除，不必再进 Django 后台。

三条硬约束（前端拦截 + 后端二次校验 + 冒烟测试覆盖）：

| 约束 | 触发后果 | 拦截话术 |
|---|---|---|
| 某方向最后一条启用车道不许停用 | 全车场无法进（或无法出） | "这是唯一启用的出口车道，关掉后所有车辆都无法出场" |
| 有通行流水的车道不许删除 | 历史记录失去车道追溯 | "该车道已有通行流水，删除会让历史记录失去车道追溯。请改为停用。" |
| 有通行流水的车道不许改方向 | 历史台账自相矛盾 | 拒绝保存，提示新增一条车道 |

> 通行量按 `ParkingRecord.lane_in / lane_out` 双反向外键聚合，`distinct=True` 是必须的：两条 JOIN 同时展开会做笛卡尔积，1 次通行会被算成 120 次。


---

## 五、路由与接口

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/login/`、`/logout/`、`/captcha/` | 登录 / 注销 / 图形验证码 |
| GET | `/` | 数据看板（ECharts 趋势 + 车型分布 + KPI） |
| GET | `/api/stats/` | 看板聚合数据（今日入场、在场、占用率、今日收入、待处理异常） |
| GET | `/vehicles/` | 车辆档案 |
| POST | `/api/vehicles/save/`、`/api/vehicles/delete/` | 车辆增改 / 删除 |
| GET | `/cards/` | 月卡管理 |
| POST | `/api/cards/save/`、`/api/cards/import/` | 月卡增改 / Excel 批量导入（车牌无档案自动建档为临时档案，非法车牌仍拦截） |
| GET | `/api/cards/template/` | 下载导入模板 |
| GET | `/lanes/` | 车道管理（入口/出口车道清单 + 今日/累计通行量） |
| POST | `/api/lanes/save/`、`/api/lanes/toggle/`、`/api/lanes/delete/` | 车道新增/编辑、启停用、删除 |
| GET | `/entry/`、`/exit/` | 入场 / 出场工作台（摄像头 + 人工录入） |
| GET | `/api/engine/status/` | 识别引擎可用性探测 |
| POST | `/api/recognize/` | 单张图识别 |
| POST | `/api/passage/` | **唯一通行入口**：进场/出场/幂等/异常都由它返回 |
| POST | `/api/pay/` | 收款 |
| POST | `/api/supplement/` | 无入场记录时补录 |
| GET | `/records/`、`/records/export/` | 流水台账 / 导出 Excel |
| POST | `/api/records/void/` | 作废记录 |
| GET | `/spaces/`、`/api/spaces/` | 车位实况图 / 车位数据接口（分区、占用、落位车辆） |
| GET | `/anomalies/` | 异常台账 |
| POST | `/api/anomalies/handle/`、`/api/anomalies/scan-timeout/` | 处理异常 / 扫描超时 |
| GET | `/logs/` | 操作日志 |

统一返回格式：`{"status": true, "data": {...}}` / `{"status": false, "error": "人话错误提示"}`。

---

## 六、切换到 MySQL

MySQL 8 已装在本机（服务名 `MySQL157`）。只需要：

```powershell
copy .env.example .env
```

编辑 `.env`：

```ini
DB_ENGINE=mysql
DB_NAME=smart_parking
DB_USER=root
DB_PASSWORD=你的root密码
DB_HOST=127.0.0.1
DB_PORT=3306
```

建库后重新 migrate + seed：

```sql
CREATE DATABASE smart_parking DEFAULT CHARSET utf8mb4 COLLATE utf8mb4_unicode_ci;
```

```powershell
.venv\Scripts\python.exe manage.py migrate
.venv\Scripts\python.exe manage.py seed_demo --reset
```

`mysqlclient` 已装好，切库不需要改任何代码。

> 当前本机已完成切换：`.env` 已指向 MySQL `smart_parking`（连接账号见 `.env`，不入库），migrate + seed + 冒烟 30/30 均在 MySQL 上验证通过，服务跑的就是 MySQL。想退回 SQLite，把 `.env` 里的 `DB_ENGINE` 改成 `sqlite`（或删掉 `.env`）即可，`db.sqlite3` 里的旧数据仍在。

---

## 七、真实车牌识别

**本机已经装好了，不需要再装任何东西**：`hyperlpr3 0.1.3 + onnxruntime 1.19.2 + opencv` 都装在项目内的 `.venv` 里，模型权重已在 `C:\Users\<用户>\.hyperlpr3`（9 个文件），断网可用。

只要用 `.venv` 启动（或双击 `启动.bat`），`/api/engine/status/` 就返回 `{"available": true}`，抓拍即识别。

实测：对一张带车牌的图片识别出 `粤BC32H3`、置信度 0.9406、耗时 61ms。

> **为什么会出现「引擎：未安装（降级人工）」**：用系统里的 `py -3.9` 启动了。那个解释器只装了 Django，没有识别三件套。系统会自动降级为人工录入，功能不受影响，但看不到自动识别。
>
> 要换机器部署时，`pip install hyperlpr3 onnxruntime opencv-python`，首次调用会联网下权重，务必提前跑一次。

---

## 八、验证

```powershell
.venv\Scripts\python.exe manage.py check
.venv\Scripts\python.exe scripts/smoke_test.py
```

冒烟脚本走 Django 测试客户端，覆盖 30 项：11 个页面渲染、看板接口、车位图接口、进场与落位、60 秒幂等、重复入场拦截、出场结算与释放车位、待缴费状态、确认收款、非法车牌拦截、Excel 导出，以及 6 项车道约束（新增 / 编号唯一 / 停用 / 有流水禁删 / 唯一出口禁停用 / 无流水可删）。全部通过后自动清理测试数据。

当前状态：`manage.py check` 0 issues；冒烟 30/30 通过（MySQL）。

---

## 九、已知边界

- 识别层是**封装好的可选依赖**，不是核心链路；没有它系统依然完整可用（人工录入是需求文档允许的分支）。
- 开发服务器用 `runserver`，仅供演示。要上生产需换 gunicorn/uwsgi + 静态资源由 Nginx 托管 + `DJANGO_DEBUG=0` + 换 `DJANGO_SECRET_KEY`。
- 计费规则同时只启用一条（`is_active`），改规则请新增一条并停用旧的，历史流水不重算——**账不能被规则变更改写**。
- 车位图的落位是**软件引导分配**（无地磁 / 车位相机）。真实车场若已装车位传感器，把 `utils/spaces.py::allocate` 换成传感器回调即可，视图层不用动。
