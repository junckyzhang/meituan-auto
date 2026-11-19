# B1 实施交付：本地工作台与多店框架

2026-11-12。状态：已编写服务、页面、迁移与运行配置，离线检查通过；受本机依赖和执行环境限制，尚未完成 PostgreSQL / Redis / 浏览器端到端联调，未启动可用服务，不能标记 B1 全部验收通过。

## 本批代码

| 范围 | 实现 | 页面入口 |
|---|---|---|
| 本地服务 | FastAPI 承载网页与 `/local/*` 本地通信，PostgreSQL 作为框架数据源 | 登录、初始化、运行状态 |
| 人员与权限 | 运营人员档案、门店分配；独立成员账号、管理员/运营/只读角色和实体店范围 | 运营人员、成员与权限 |
| 实体与渠道 | 新建、修改、归档；同工作空间/平台/平台店铺 ID 唯一；平台类型不可随意改挂 | 门店中心、渠道店详情 |
| cookie_id | 每店登记独立会话；数据库复合外键阻止跨店绑定；重复分配返回已有绑定 | 渠道店 → 分配独立 cookie_id |
| Agent 注册 | 七类实例目录、同店同类唯一、版本化备注配置 | Agent 中心 |
| 本地检查任务 | 只读检查本店原工作簿结构、行数和缺失状态，不创建空工作簿 | 渠道店 → 检查本地表结构 |
| 任务运行 | 事务 Outbox、Celery/Redis 投递、同店互斥、数据库租约、重复投递去重、失败/取消后重试 | 最近检查任务、详情与步骤 |
| 定时检查 | 每店 5–1440 分钟可配；错过时段合并，不重放全部历史任务 | 渠道店 → 检查计划 |
| 状态 | 数据库、Redis、调度与 Worker 实际心跳；框架本地访问 | 运行状态 |
| 部署 | PostgreSQL 16、Redis 7、Python 3.12 应用容器、一次性迁移、统一启动脚本 | 见下面启动说明 |

本批页面采用不依赖前端构建链的 HTML/CSS/JavaScript，先形成 B1 可操作的管理入口；没有将它标为 B2 的 React Flow 无限画布。B2 当前沿用原生 HTML/SVG 方案推进，核心画布和成员布局保存见 [B2 记录](../b2/README.md)；聚合订阅等仍待补齐。

新实例明确显示“待接入”，本批没有自动调价、采集、客服、采购或发送按钮。业务配置仅接受备注，不能通过任意配置/命令注入调用旧脚本。真实业务能力将在 B3–B5 等批次包装已有函数后开放。

## 现有实现与表结构保留

`login.py`、`collect_traffic.py`、`collect_promo.py`、`collect_products.py`、`collect_all.py`、`adjust_bid.py`、`analyze_today.py`、`data_store.py`、`setup_cron.sh` 九个原业务文件与 Git HEAD 逐字节一致。

新迁移只创建框架表，没有创建替代流量/推广/商品表。`data_store.py` 的三张表仍是 15/17/6 列，原字段、单位、去重规则和行构建不变。

框架登记的数据目录为 `DATA_ROOT/stores/<workspace_id>/<channel_store_id>/`；每店的工作簿仍命名 `meituan_data.xlsx`。目录按渠道店稳定编号，不因 cookie_id 更新而更换。B1 只登记目录和读取文件，不将根目录现有文件自动归属某店，也没有复制用户真实数据。B3 通过显式上下文将旧采集结果写到该店目录；文件和数据库之间使用批次对账，不能声称跨介质原子事务。

## 启动

本机需要可运行的 Docker Desktop 和首次构建下载镜像/依赖的网络。应用使用容器内 Python 3.12，不修改现有 Python 3.9/venv 或旧登录环境。

```bash
cd ~/meituan-auto
sh scripts/start_local.sh
```

脚本在缺失时创建权限为 0600 的 `.env`，写入随机数据库密码与 BOOTSTRAP_TOKEN。该文件已忽略提交。服务仅映射本机 `127.0.0.1:8000`，PostgreSQL/Redis 不暴露宿主机端口。

1. 访问 `http://127.0.0.1:8000`，选择“首次初始化”。
2. 打开项目 `.env`，把 BOOTSTRAP_TOKEN 的值填入初始化口令，再输入工作空间和管理员名称。
3. 初始化完成后保存页面显示的管理员登录凭据，后续使用该凭据登录。工作台凭据不等于美团密码或 Cookie。
4. 新建实体门店、渠道店、运营人员；在渠道店详情分配 cookie_id、添加 Agent、执行本地结构检查。
5. 当前没有采集文件时应显示“暂无数据/未采集”；分配会话应显示“待登录”，不能出现已验证的模拟经营数据。

```bash
docker compose ps
docker compose logs --tail=80 web worker scheduler migrate
docker compose stop
```

停止会保留数据卷。不要用 `down -v` 作为普通停止步骤。当前启动脚本没有安装 Docker，也不会运行商家业务脚本或系统 cron。

登录凭据丢失时，在本机显式执行恢复命令。它使首个有效管理员的旧凭据失效，并在该终端输出新凭据：

```bash
docker compose exec web python -m backend.app.cli reset-admin-token
```

## 主机 Python 开发方式

容器启动是首选。若选择主机方式，需要另行准备 Python 3.11/3.12、PostgreSQL 和 Redis，设置 `DATABASE_URL=postgresql+psycopg://...`、`REDIS_URL`、`BOOTSTRAP_TOKEN`、`DATA_ROOT`。服务依赖在 `backend/requirements.txt`，Alembic 迁移通过 `python -m backend.app.cli migrate`，Web 通过 `uvicorn backend.app.main:app --host 127.0.0.1 --port 8000`，Worker 和 Scheduler 命令与 compose.yaml 相同。

新增 `.venv-service` 是本次创建的独立尝试环境；依赖安装未成功，不影响原 `venv`。不能直接把它描述为已可启动。

## 验证结果

已运行：

```bash
venv/bin/python scripts/check_b1.py
venv/bin/python -m unittest discover -s tests -v
sh -n scripts/start_local.sh
```

- 21 项离线测试通过（B0 11 项 + B1 10 项）。B1 覆盖权限策略、请求指纹、周期检查、旧表字段匹配、两店同 ts 文件隔离、读取不改文件、异常列不自动修复和符号链接隔离。
- Python 源码、JavaScript 语法、JSON 文档、九个旧业务文件一致性检查通过。启动 shell 语法检查通过。
- 5 项真实 PostgreSQL 集成用例已编写，当前因未设置测试数据库而跳过，未算通过。覆盖跨店访问、数据库错店 cookie 外键、任务/Outbox 原子登记与幂等、配置版本/归档、重复消费与过期租约。
- 运行 `sh scripts/start_local.sh` 时检测到缺少 Docker，脚本按预期退出。当前没有数据库迁移执行证据。
- 服务端依赖安装尝试失败，pip 未能取得 FastAPI 指定版本；未宣称服务端模块运行验证通过。
- Chromium 页面冒烟检查返回 `TargetClosedError`。没有完成页面视觉检查或浏览器端到端交互验证；JS 语法通过不代表界面已实测。

### PostgreSQL 集成验证命令

在具备服务依赖且已完成迁移的**独立测试数据库**环境中：

```bash
export B1_TEST_DATABASE_URL='postgresql+psycopg://TEST_USER:TEST_PASSWORD@127.0.0.1:5432/TEST_DB'
python -m unittest discover -s tests -p 'test_b1_postgres.py' -v
```

测试创建独立测试工作空间，结束后删除测试记录；运行租约恢复测试会调用调度器周期，因此不可把生产数据库当测试库。真实 Redis 投递、进程崩溃恢复和 50 店容量仍需具备环境后完成，不能由离线测试替代。

## 本批限制与后续验收

本地通信使用管理员生成的凭据和服务端门店范围校验。人员负责关系与账号访问范围分开设置；前端会说明区别。当前只支持本机访问，公网/局域网部署与账号完整生命周期需后续按部署要求补齐。

当前后台只实现有界、只读的 `dataset.inspect`。租约过期可重新派发仅适用于此任务；今后外部调价/发送/采购任务必须采用结果核实状态，不能直接套用本批自动重试。

上线验收待完成：实际迁移和全部集成测试、重复消息/Redis 重启/Worker 终止恢复、成员权限前后端端到端检查、UI 视觉验收、日志/备份检查和容量压测。B0 的真实美团身份核验另有网络/浏览器阻塞，B3 前必须补齐。
