# B0 实施交付与验证记录

2026-11-12，V0.5，执行中。按 20–50 家实体门店规划，平台接入走浏览器/Cookie；**美团已有登录、读取采集、页面控制及采集落表结构沿用，新增数据另行设计**。

## 当前交付

| 项目 | 结果 | 文件 |
|---|---|---|
| 总体框架同步 | V0.5 沿用原浏览器链路和采集落表，增加 cookie_id 与多店隔离 | [总体方案](../多门店Agent运营平台-总体设计方案.md) |
| 美团复用清单 | 逐脚本说明保留内容、仅需参数化的边界和前端模块 | [浏览器流程映射](../美团已有能力-浏览器流程与数据映射.md) |
| 架构与数据模型 | 11 条架构决策、ER 图、旧表兼容边界、会话/任务状态、页面清单 | [架构决策与数据模型](./架构决策与数据模型.md) |
| 浏览器任务契约 | JSON Schema，定义会话创建/打开/验证、采集和已有动作执行的任务信封 | [任务契约](./browser-command.schema.json) |
| 指标字典 | 12 项现有字段的展示解释，原存储字段/单位不变；新分析规则只是后续设计 | [指标字典](./metric-catalog.json) |
| 落表兼容基线 | 从源码提取三表 15/17/6 列、顺序与去重规则，按店分文件且不增旧表列 | [沿用约定](./现有采集落表沿用约定.md) · [结构快照](./legacy-table-schema.json) |
| cookie_id 原型 | 按店登记、归属校验、独占锁、私有存储、版本化保存 | [会话原型](../../scripts/b0/browser_sessions.py) |
| 本机诊断 | 复用原 launch/new_context/add_cookies 模式，显式导入旧 Cookie，可补 DOM 身份检查 | [诊断工具](../../scripts/b0/diagnose_meituan.py) |

任务契约是本地框架内部通信，不是商家平台 HTTP 接口。命令不包含 Cookie 明文、用户任意 URL/JS 或任意平台请求参数；动作只引用已记录的 action_request_id。command_id 重复且内容一致返回原任务，不一致报冲突；执行时再次核对工作空间、门店、cookie_id 和配置版本。

## 已完成检查

- 原 `login.py`、流量/推广/商品采集、`adjust_bid.py` 等已跟踪业务脚本没有修改；新原型不自动调用旧 `collect_all.py`，避免诊断触发调价或飞书发送。
- 会话/DOM 身份核验的 11 项离线测试通过：跨店访问拒绝、重复绑定拒绝、会话互斥、路径隔离、私有状态存储、模糊/隐藏/错域/错店识别失败关闭等。
- 检测到 Python 3.9.6、Playwright 1.60.0 和已有 Cookie 文件；本批工具兼容现有 Python。B1 服务环境仍需 Python 3.11/3.12、PostgreSQL、Redis；本机尚未发现这些运行组件或 Docker。
- 实际运行诊断得到 `network_unavailable`，当前执行环境无法解析 `shangoue.meituan.com`，`identity_verified=false`。
- 尝试离线启动 Chromium 做页面读取冒烟验证，返回 `TargetClosedError`；当前执行环境未通过浏览器启动验证。没有将纯逻辑测试标为真实浏览器联调通过。

诊断报告保存在 `.local/diagnostics/` 并由 Git 忽略；无 Cookie 值、页面原始响应或异常堆栈中的敏感 URL。生成的旧中间诊断只作为本地记录，不代表最终设计路线。

## 尚待验证，不能标记为已完成

1. 当前 Chrome 登录态实际对应的美团门店 ID、名称与账号可切换店铺范围。
2. 同账号多店切换是否影响其他 BrowserContext；若影响，需账号级串行化。
3. 原推广固定入口中的账号参数如何通过现有浏览器页面为每店取得。
4. 原采集脚本在当前页面版本的成功率、耗时、分页完整度与最大内存。
5. Cookie 跨 Worker 注入后的登录/身份有效性，以及机器/设备绑定限制。

因此 **B0 的架构/复用设计与离线原型已交付，真实门店验证尚未完成**。不能仅凭 Cookie 文件存在或未过期宣布真实多店可运行。后续已开始 [B1 框架和基础页面实现](../b1/README.md)，实际数据库迁移与完整联调仍未执行。

## 本地使用方式

在项目根目录执行离线测试和无业务操作的环境诊断：

```bash
venv/bin/python -m unittest discover -s tests -p 'test_b0_*.py' -v
venv/bin/python -m scripts.b0.diagnose_meituan
```

无参数诊断只检查环境，不创建虚假业务门店；未完成身份验证时退出码为 2，并保存报告。原 `venv/bin/python login.py` 仍照常使用。

进入真实门店联调时，由框架提供真实 workspace_id/channel_store_id；然后创建会话（以下变量由实施时填入，勿把示例当真实门店）：

```bash
venv/bin/python -m scripts.b0.diagnose_meituan --create-session \
  --workspace-id "$WORKSPACE_ID" --channel-store-id "$CHANNEL_STORE_ID" \
  --external-store-id "$MEITUAN_STORE_ID" --expected-store-name "$MEITUAN_STORE_NAME"
```

命令返回 cookie_id。随后将原登录脚本生成的 Cookie 显式导入该会话，并在可见浏览器核验：

```bash
venv/bin/python -m scripts.b0.diagnose_meituan \
  --cookie-id "$COOKIE_ID" --workspace-id "$WORKSPACE_ID" \
  --channel-store-id "$CHANNEL_STORE_ID" --import-legacy-cookies --login \
  --observe-seconds 30
```

此原型不重新提取钥匙串，直接复用原 `login.py` 生成的文件。没有经过真实页面评审的 DOM 规则时只能保存状态，仍标记 identity_unverified；原来的 URL 登录判断继续作为初筛，后续增加真实门店证据。需要 DOM 增强验证时通过 `--page-profile` 指定已核对的规则；[示例文件](./page-profile.example.json) 标记 example_only，工具会拒绝把它当成真实规则。

正式任务的 session.open / collect / action.execute 尚未实现，原型 CLI 不代表 B1/B3 任务中心已上线。后续包装保留函数调用兼容，单店旧命令与新调度切换时避免重复定时执行。
