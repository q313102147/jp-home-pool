// FlClash 日本家宽订阅覆写（2026-12-17）
// 用法：套在你现有的机场配置上（长按配置 → 扩展 → 导入本脚本并勾选），旧家宽脚本不要同时勾。
// 链路：手机 → 前置（机场，手动选）→ 日本家宽（订阅池自动刷新，手动选）→ 网站
// 家宽池每 6 小时自动更新；前置与家宽都是手动 select，无自动测速切换；
// 家宽全灭走 REJECT 断开，不降级成机场出口。机场订阅只留在手机本地，不进公开仓库。
function main(config) {
  var POOL_URL = "https://cdn.jsdelivr.net/gh/q313102147/jp-home-pool@main/jp-pool.yaml";
  var providers = config["proxy-providers"] || {};
  // 机场 provider 全部保留；关掉主动健康测速，避免自动切换前置
  Object.keys(providers).forEach(function (k) {
    if (providers[k] && providers[k]["health-check"]) providers[k]["health-check"].enable = false;
  });
  var airportUse = Object.keys(providers).filter(function (k) { return k !== "jp-home"; });
  providers["jp-home"] = {
    type: "http",
    url: POOL_URL,
    interval: 21600,
    path: "./providers/jp-home.yaml",
    "health-check": { enable: false }
  };
  config["proxy-providers"] = providers;
  // 去掉旧脚本写死的家宽节点，避免和订阅池重名/混杂
  config.proxies = (config.proxies || []).filter(function (p) {
    return p && p.type !== "openvpn" && !/^JP-/.test(p.name || "");
  });
  config["proxy-groups"] = [
    { name: "前置", type: "select", "empty-fallback": "REJECT", use: airportUse },
    { name: "日本家宽", type: "select", use: ["jp-home"] },
    { name: "家宽出口", type: "select", proxies: ["日本家宽", "REJECT"] },
    { name: "节点选择", type: "select", proxies: ["家宽出口"] }
  ];
  config.rules = ["MATCH,节点选择"];
  if (config.dns) {
    ["nameserver", "fallback", "direct-nameserver"].forEach(function (k) {
      if (Array.isArray(config.dns[k])) config.dns[k] = config.dns[k].map(function (v) {
        return typeof v === "string" && v.indexOf("#") >= 0 ? v.slice(0, v.indexOf("#")) + "#家宽出口" : v;
      });
    });
    delete config.dns["nameserver-policy"];
  }
  return config;
}
