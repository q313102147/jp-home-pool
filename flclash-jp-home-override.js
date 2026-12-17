// FlClash 日本家宽订阅覆写 v3（2026-12-17）
// 修 v1 的坑：机场节点是内联 proxies（没有 proxy-providers）时，前置组为空报错。
// 用法：套在现有机场配置上（长按配置 → 扩展 → 选本脚本 → 立即应用），旧家宽脚本不要同时用。
// 链路：手机 → 前置（机场，手动选）→ 日本家宽（订阅池自动刷新，手动选）→ 网站
// 家宽全灭走 REJECT，不降级机场；机场订阅只留手机本地。
function main(config) {
  var POOL_URL = "https://raw.githubusercontent.com/q313102147/jp-home-pool/main/jp-pool.yaml";
  var providers = config["proxy-providers"] || {};
  Object.keys(providers).forEach(function (k) {
    if (providers[k] && providers[k]["health-check"]) providers[k]["health-check"].enable = false;
  });
  var airportProviders = Object.keys(providers).filter(function (k) { return k !== "jp-home"; });
  providers["jp-home"] = {
    type: "http",
    url: POOL_URL,
    interval: 21600,
    proxy: "前置",
    path: "./providers/jp-home.yaml",
    "health-check": { enable: false }
  };
  config["proxy-providers"] = providers;
  // 机场节点：内联 proxies 里带 server 的真实节点（去掉旧家宽 openvpn 节点）
  var airportNodes = [];
  config.proxies = (config.proxies || []).filter(function (p) {
    if (!p || p.type === "openvpn" || /^JP-HOME-/.test(p.name || "")) return false;
    if (p.server && p.name) airportNodes.push(p.name);
    return true;
  });
  var front = { name: "前置", type: "select", "empty-fallback": "REJECT" };
  if (airportNodes.length) front.proxies = airportNodes;
  if (airportProviders.length) front.use = airportProviders;
  if (!airportNodes.length && !airportProviders.length) front.proxies = ["REJECT"];
  config["proxy-groups"] = [
    front,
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
