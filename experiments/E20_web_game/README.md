# E20 网页游戏

Alice、Bob、Carol、Dave 和 Erin 使用 E99 的身份与 LangChain AgentService，在同一张地图上自主行动。每人拥有独立的位置和背包，共享地面的可拾取物品。游戏服务运行相邻 `world` 项目的 `example/play.py`，读取 `example/map.json`。

从 `emuvista` 根目录启动：

```bash
.venv/bin/python experiments/E20_web_game/experiment.py
cd experiments/E20_web_game/output
docker compose up -d --build
```

打开 [游戏观察页](http://127.0.0.1:8090/)。地图、五人的坐标、背包和最近 100 条游戏命令每秒刷新。点击命令可以展开游戏返回的原文。观察页仅提供读取接口。游戏状态保存在游戏进程内，重启游戏会重新加载初始地图。

模型设置由本实验的 `.env` 提供。首次独立部署时，从 `.env.example` 复制并填写 `LLM_API_KEY`、`LLM_BASE_URL` 和 `LLM_MODEL`。游戏项目默认在 `emuvista` 同级的 `world/`，可在生成时用 `--world-dir /绝对路径/world` 指定 Docker 主机上的其他位置。

五个 agent 通过内网的 `game.command` 发送 `look`、`move x y z`、`inspect 物品ID`、`get 物品ID` 或 `inventory`。服务根据名册中的固定节点地址识别玩家，命令统一交给 `Player.execute` 处理。`life.rest` 使用 E99 的休息机制。
