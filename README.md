# 美团多门店 Agent 运营工作台

最新版本：Chrome 扩展 **1.7.32**，美团登录绑定从门店资料页读取「门店ID」后的数字编号。当日订单采集包含编号旁标有“用户已收货”的已完成预约单。订单逐单保存进度，任务中断时可从采集详情下载含当前订单已读字段的诊断表，见 [订单采集说明](docs/order-collection.md)。保留平台浮层关闭与 40/50/60 秒加载重试。项目包含多门店工作台、AI 店长 / AI 分析师 / AI 投手、Chrome 自动采集、飞书播报及对应设计文档。版本范围与验证状态见 [1.6.6 版本说明](docs/releases/1.6.6.md)。

- AI 店长：配置飞书机器人、播报窗口与立即播报，查看按日期筛选的推送记录。
- AI 分析师：采集全店流量、推广和商品数据，生成时段报告、经营总结及库存采购建议，支持查看采集详情。
- AI 投手：配置每日预算、推广出价及自动调价条件，自动打开推广操作页面、保存修改并回读核验；店长等待执行结果明确后播报。
- 多门店：按工作区和渠道门店隔离数据、Chrome 绑定、报告和导出表。

不同 Chrome 资料绑定的门店默认全部并行采集，同店任务依次执行。重启连接程序生效，详见 [并行采集说明](docs/agent-collection.md)。

流量和推广页面统一采用“等待最多 40 秒 → 刷新 → 再等最多 50 秒 → 再刷新 → 再等最多 60 秒”。仍失败则继续其他采集任务，由店长播报本轮失败原因。手动和自动采集均刷新取数。

## 启动与更新

需要 Docker Desktop、Python 和已登录对应门店的 Chrome 资料。

1. 在项目目录执行 `sh scripts/start_local.sh`，更新后台和工作台。
2. 在各门店 Chrome 资料的 `chrome://extensions` 加载或重新加载 `chrome-extension` 目录，确认版本 **1.7.32**。
3. 在另一终端执行 `sh scripts/start_browser.sh`，程序自动读取本机连接配置，无需输入管理员登录凭据；升级时先停止旧连接程序再启动。
4. 打开 `http://127.0.0.1:8000`，配置门店与 Agent，保持连接程序运行。

若更新停在 `load metadata for docker.io/library/python:3.12-slim`，可在本机已有工作台镜像时运行：

```sh
sh scripts/start_local.sh --offline
```

此方式先核对本地镜像中的 Python 和依赖版本，再只读挂载当前项目代码，执行数据库迁移并核验网页版本；不会下载镜像或安装依赖。缺少镜像或依赖不一致时停止，需要恢复 Docker Hub 连接后普通构建。使用此模式后请保留当前项目目录；后续更新仍可使用同一命令。

详细步骤见 [Agent 采集说明](docs/agent-collection.md)与 [Chrome 绑定说明](docs/chrome-bindings.md)。最新代码已通过本地回归；数据库集成与真实商家页面执行仍需在可运行服务的环境中验证。

## 方案与数据说明

- [总体设计方案](docs/多门店Agent运营平台-总体设计方案.md)
- [三个 Agent 基础能力差异设计](docs/三个Agent基础能力差异设计.md)
- [Agent 业务接入与更新记录](docs/agent-operations.md)
- [分析师数据字段字典](docs/ai-analyst-data-dictionary.md)
- [门店数据隔离检查](docs/store-isolation-review.md)
- [Mac 熄屏持续运行方案](docs/screen-off-operation.md)
- [基础服务](docs/b1/README.md)与 [画布实施说明](docs/b2/README.md)

## 原版独立脚本

下面保留原版脚本的安装与使用方法；工作台使用上面的启动流程。

# 美团商家后台自动化工具

Chrome 连接扩展 **1.6.0** 会在绑定账号内自动建立采集标签页，直接跳转流量、推广和商品页面，刷新后读取数据；无需人工选页、标记门店 ID 或绑定推广入口。更新时需重新加载 `chrome-extension` 并重启 `sh scripts/start_browser.sh`。自动采集流程与更新步骤见 [Agent 采集说明](docs/agent-collection.md)，账号绑定见 [Chrome 绑定说明](docs/chrome-bindings.md)。

美团 AI 店长、分析师、投手新增单次只读采集入口，支持结果入库和按店导出；运行方式与待联调限制见 [Agent 采集说明](docs/agent-collection.md)。

三类 Agent 后续职责、飞书播报、半小时分析、库存建议及投放配置见 [基础能力差异设计](docs/三个Agent基础能力差异设计.md)。目标设计与实际实现分开记录；本次接入范围、更新步骤和未完成项见 [Agent 业务接入记录](docs/agent-operations.md)。

多门店本地工作台已推进至 B2 无限画布第一阶段，新增代码与原脚本分开存放。画布功能、升级与验证限制见 [B2 实施说明](docs/b2/README.md)，基础服务和登录方式见 [B1 实施说明](docs/b1/README.md)。原登录、采集、页面操作与三张采集表结构继续沿用；服务和浏览器联调仍待完成。

自动化登录和操作美团商家后台的工具。

## 功能

- ✅ 自动登录（首次需手动，之后自动）
- 💾 保存登录状态，避免重复登录
- 🔄 自动检测登录状态

## 安装依赖

```bash
# 安装 Python 依赖
pip install playwright

# 安装浏览器驱动
playwright install chromium
```

## 使用方法

### 1. 首次登录

```bash
python login.py
```

**操作步骤：**
1. 脚本会自动打开浏览器并访问美团商家后台
2. 在浏览器中手动输入账号密码
3. 完成验证码验证
4. 登录成功后，脚本会自动保存登录状态
5. 下次运行时会自动使用保存的登录状态

### 2. 后续使用

再次运行 `python login.py`，脚本会自动使用保存的登录状态，无需再次手动登录。

## 文件说明

- `login.py` - 主脚本
- `meituan_cookies.json` - 保存的登录状态（自动生成）
- `browser_data/` - 浏览器用户数据目录（自动生成）

## 注意事项

⚠️ **安全提示：**
- `meituan_cookies.json` 包含登录凭证，请勿分享给他人
- 建议将 `meituan_cookies.json` 和 `browser_data/` 添加到 `.gitignore`

⚠️ **使用建议：**
- 如果登录状态失效，删除 `meituan_cookies.json` 重新登录
- 建议定期更新登录状态（每周运行一次）
