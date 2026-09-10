# Funding Lab

资金费模拟网页版。FastAPI 同时提供网页和计算接口，支持 Vercel Git 自动部署和 Docker 单容器部署，无需 Node 构建、数据库、Nginx 或币安 API Key。

## Vercel 自动部署

项目已提供 `vercel.json`、`.python-version` 和 `.vercelignore`，可以通过 Vercel 的 Git 集成自动部署。

### 首次关联仓库

1. 将项目推送到 GitHub、GitLab 或 Bitbucket 仓库。
2. 在 Vercel 选择 **Add New → Project**，导入该仓库。如果已经关联，无需重复导入。
3. **Root Directory** 选择项目根目录，即包含 `server.py` 和 `vercel.json` 的目录，不是 `web/`。
4. **Framework Preset** 使用 **FastAPI**。Build Command、Output Directory、Install Command 保持框架默认，不要填写 Docker 命令或手动指定 `web/` 为输出目录。
5. 点击 **Deploy**。首次成功后获得 `https://项目名.vercel.app` 地址和自动 HTTPS。

Vercel 中的 **Production Branch** 指定生产分支。之后推送该分支会自动更新正式网站；其他分支和 Pull Request 通常生成预览部署。无需额外的 GitHub Actions、Docker 镜像仓库或 Vercel Token。

### 已配置的部署参数

| 参数 | 当前配置 |
| --- | --- |
| 应用入口 | `server.py` 中的 `app` |
| Python | 3.12，与 Docker 镜像版本一致 |
| 单次函数运行上限 | 120 秒 |
| 函数区域 | 法兰克福 `fra1`，可修改 `vercel.json` 中的 `regions` |
| 网页文件 | `web/`，通过现有 `StaticFiles` 挂载并显式包含在函数文件中 |
| 数据源 | 默认 `https://fapi.binance.com`，无需设置 API Key |

Vercel 使用原生 FastAPI/Python 部署流程；Docker 配置供单独的 Docker 部署使用。不要在 Vercel 设置本机的 `HTTP_PROXY` 或 `HTTPS_PROXY=http://127.0.0.1:7897`，云端无法连接你电脑的回环地址。

### 部署后检查

- 打开网站首页，确认表单和图表资源正常加载。
- 打开 `/api/health`，应返回 `{"status":"ok"}`。
- 输入 `BTC`，选择近 7 天，执行模拟，验证云端到币安的连接。

### 使用 Cloudflare 托管的域名

1. 在 Vercel 项目的 **Settings → Domains** 添加域名或子域名，例如 `funding.example.com`。
2. 在 Cloudflare 的 **DNS** 中，按 Vercel 页面实际给出的类型、名称和目标值添加记录。无需更换域名的 Nameserver。
3. 初次配置建议使用 **DNS only（仅 DNS，灰云）**，确认 Vercel 域名验证和 HTTPS 证书正常后再考虑其他代理设置。
4. 域名绑定完成后，生产分支的自动部署会更新同一个域名，无需每次修改 DNS。

健康检查正常不等于币安可达。如果模拟报 502、503 或 504，在 Vercel 的 Logs 中检查错误。当前配置不保证所选区域或云端出口一定被币安允许；应按实际网络条件及交易所访问要求配置部署区域或可达的代理。环境变量或部署配置变更后需重新部署。

历史数据缓存仅存在于函数实例内存中，不同实例不共享，实例回收后缓存失效。Git 自动部署需要先完成仓库关联，单纯把文件推送到 Git 并不会自动创建 Vercel 项目。

参考：[Vercel FastAPI 部署](https://vercel.com/docs/frameworks/backend/fastapi)、[Python 版本配置](https://vercel.com/docs/functions/runtimes/python/python-version)。

## Docker 部署

服务器需安装 Docker Engine 和 Docker Compose v2。在项目根目录运行：

```sh
docker compose up -d --build
docker compose ps
docker compose logs -f --tail=100
```

浏览器访问 `http://服务器IP:8000`。服务器防火墙需允许该端口。

修改端口：在根目录 `.env` 文件中设置 `PORT=8080`，然后重新执行 `docker compose up -d`。容器内部端口保持 8000。

更新代码后执行 `docker compose up -d --build`。停止服务使用 `docker compose down`。

容器使用非 root 用户、只读文件系统、健康检查、日志轮转以及 `unless-stopped` 重启策略。没有持久化卷；缓存保存在内存中，重启后重新获取数据。健康检查仅验证本地服务，不代表币安可连接。

## 网络要求

**部署服务器必须能够访问 `https://fapi.binance.com`。** 浏览器不直接访问币安。连接超时、币安限流或地区限制会在网页中显示错误，不会退回示例数据。`BINANCE_BASE_URL` 是服务端环境变量，默认使用上述官方地址。

需要通过已有的合规网络代理访问时，可在 Compose 的 `environment` 中配置 `HTTPS_PROXY` 和 `NO_PROXY=localhost,127.0.0.1`。容器中的 `127.0.0.1` 指容器自身，代理地址须在容器内可达。

此版本没有账号系统，适用于个人或受控网络访问。若要开放公网域名，可在现有反向代理上配置 HTTPS、访问认证和限流，并将上游读取超时设置为至少 120 秒。

## 计算口径

- 数据来自币安 USDⓈ-M 的 `GET /fapi/v1/fundingRate`，按日期范围分页获取，不再限制为最新 1000 条。
- 日期统一使用 UTC+8；结束日期包含当天，最多选择到昨天，单次最多 366 天。
- 默认用实际返回的首条结算标记价作为模拟开仓价，也支持自定义。
- 金额模式：固定持仓数量 = 投入金额 / 模拟开仓价。数量模式直接使用输入数量。
- 每次资金费 = 固定数量 × 当次标记价 × 当次费率；空头取正方向，多头反向。
- 收益率分母是开仓名义价值。日均收入按实际首末结算记录之间的自然日计算。
- 显示实际返回记录的首末时间；查询完成表示分页结束，不保证交易所数据没有历史缺口，也不假定固定结算频率。
- 任何一页失败或标记价缺失，本次计算报错；不会用部分记录生成新报告。
- 价格盈亏以区间内最后一条结算记录的标记价估值，页面显示对应时间，不使用实时价格或假定的当日收盘价。
- 做多价格盈亏 = 数量 ×（期末标记价 - 模拟开仓价）；做空取反。合计盈亏 = 价格盈亏 + 累计资金费，合计收益率以开仓名义价值为分母。未模拟平仓成交、手续费、杠杆或复投。
- CSV 中的价格盈亏和合计盈亏为每次结算时点的累计快照，不能逐行相加；末行对应最终盈亏。
- 成功的相同历史查询缓存 5 分钟，最多保留 64 个区间。

## 本地运行

Python 3.12 或更新版本：

```sh
python -m venv .venv
# Linux / macOS
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m uvicorn server:app --host 127.0.0.1 --port 8000
```

Windows PowerShell：

```powershell
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe -m uvicorn server:app --host 127.0.0.1 --port 8000
```

打开 `http://127.0.0.1:8000`。网页版需通过服务端打开，不再支持双击 HTML 离线计算。

本地通过 `127.0.0.1:7897` 的 HTTP 代理启动（先停止已运行的本地服务）：

```powershell
$env:HTTP_PROXY = "http://127.0.0.1:7897"
$env:HTTPS_PROXY = "http://127.0.0.1:7897"
$env:NO_PROXY = "localhost,127.0.0.1"
.venv\Scripts\python.exe -m uvicorn server:app --host 127.0.0.1 --port 8000
```

这些环境变量仅影响当前终端及其启动的进程，不修改系统代理。Docker 容器访问宿主机代理需使用容器可达的宿主机地址，不能直接使用此处的 `127.0.0.1`。

## 接口与测试

- `GET /api/health`：容器健康检查。
- `GET /api/config`：可选日期范围和时区。
- `POST /api/simulate`：历史查询和资金费模拟。
- `/api/docs`：交互式接口文档。

```json
{
  "symbol": "BTCUSDT",
  "direction": "short",
  "input_mode": "amount",
  "capital": 10000,
  "entry_price": null,
  "start": "2025-01-01",
  "end": "2025-01-31"
}
```

```sh
python -m pip install -r requirements-dev.txt
python -m unittest discover -s tests -v
```

测试使用模拟的上游响应，不依赖币安网络。原 `funding_rate_calculator.py` 命令行入口仍可独立运行，服务端复用其中的单次资金费公式。
