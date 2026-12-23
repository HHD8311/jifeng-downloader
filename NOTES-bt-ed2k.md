# BT / 磁力 / eD2k 现状说明

实测环境：Windows 本机，libtorrent 2.1.3。

## 1. BT：能下，但依赖节点来源

| 场景 | 实测结果 |
|---|---|
| 带 tracker 的 `.torrent`（sintel） | 1 秒内连上 peer，稳定 1 MB/s 左右上下载 |
| 磁力链（纯 DHT，无 tracker） | DHT 节点数长期为 0，拿不到种子信息 |

原因：当前网络对 DHT 使用的 UDP 基本不通（多次探测 `dht_nodes = 0`），而磁力链在没有 tracker 时
只能靠 DHT 找 peer，于是永远停在“获取种子信息”。这不是引擎写错，是网络侧被挡。

v1.1 做的三件事：

1. 磁力链没带 `tr=` 时自动补 10 个公共 tracker（`bt_engine.DEFAULT_TRACKERS`，可用
   `config.bt_trackers` 覆盖），绕开 DHT。
2. DHT 引导改为 libtorrent 2.x 的 `dht_bootstrap_nodes` 设置项（不再调用已弃用的
   `add_dht_node`，那条路径在 2.1.3 上有崩溃风险）。
3. 新增状态「获取种子信息」：等不到种子信息时，界面明确显示已等待多少秒、连到几个节点；
   超过 `config.bt_meta_timeout`（默认 40 秒）仍未连上任何节点，就弹出橙色提示条说明原因，
   而不是像 v1.0 那样停在“下载中 0%”什么也不说。

结论：能拿到种子/带 tracker 的资源正常下；纯磁力链在这类网络上大概率下不动，建议优先用
`.torrent` 文件或带 tracker 的磁力链。

## 2. eD2k：本版没有实现

`ed2k://` 走的是 eDonkey2000 网络（服务器列表 + 源交换 + 自己的分块协议），和 HTTP/BT 完全不同。
v1.0 只是把这类任务标成“出错”，提示藏在状态列的悬浮说明里，看起来就像“没反应”。

v1.1 改成：在新建任务时直接拦下 eD2k 链接并弹窗说明，同批次里的其他链接照常添加。
需要 eD2k 时请用 eMule 一类客户端，或换同资源的 HTTP 直链 / BT 种子。

## 3. 如何自检

```bash
python tests/bt_meta_test.py --seconds 20   # BT 状态流转 + 磁力超时提示
python tests/bt_test.py                     # 种子连通性与速率
python tests/accelerator_test.py            # 加速源/慢速检测（不联网）
python tests/switch_local_test.py           # 换源续传（本地起服务，确定性）
```
