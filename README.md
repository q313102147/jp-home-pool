# jp-home-pool

日本家宽节点池订阅：VPN Gate 公开志愿者节点中筛选日本 TCP、非 public-vpn、ip-api proxy/hosting/mobile 全为 false 的节点，每 6 小时由 GitHub Actions 自动刷新。

方法参考 erick-hj010/vpngate-auto-sub 形态一（机场合并）：手机 FlClash → 机场前置 → 日本家宽出口。

## 订阅链接（节点池）
- https://cdn.jsdelivr.net/gh/q313102147/jp-home-pool@main/jp-pool.yaml
- https://raw.githubusercontent.com/q313102147/jp-home-pool/main/jp-pool.yaml

这是 Mihomo proxy-provider 节点池，不能单独当完整配置导入；配合 `flclash-jp-home-override.js` 套在自己的机场配置上使用（覆写脚本里已写好订阅地址）。机场订阅不进本仓库。

## 说明
- 节点为志愿者家庭宽带，会波动/失效；筛选干净不等于各检测库都标住宅，以客户端与 IPPure 实测为准。
- 重要账号、密码、支付不要走志愿者节点。
- `build_pool.py` 仅用 Python 标准库，只提取白名单 OpenVPN 字段，不执行节点配置中的任何指令；合格节点少于 2 个时保留旧池不覆盖。
