# E20_emuvistasim

Alice、Bob、Carol、Dave 和 Erin 使用 E99 的身份与 LangChain AgentService，在同一张地图上自主行动。每人拥有独立的位置和背包，共享地面的可拾取物品。游戏后端由 [EmuVistaSim](../../services/EmuVistaSim/README.md) 安装。本目录包含示例地图、生成脚本、单人试玩页面，以及五位居民的部署和监控入口。

在 WSL 的 `emuvista` 根目录运行一次即可启动实验、工具调用监控和 Windows 角色桥接。

```bash
.venv/bin/python experiments/E20_emuvistasim/start.py
```

要单独预览地图，可以运行 `python3 experiments/E20_emuvistasim/play.py`，然后打开 `http://127.0.0.1:8088/`。

首次启动会生成 Compose 配置、构建镜像，等游戏和时钟服务就绪后再启动居民。已有部署会复用当前游戏会话和正在运行的进程。命令返回后可以关闭终端，稍后再打开 UE。启动器创建的 monitor 和桥接日志位于实验目录的 `.runtime/` 下。

要结束观察，可在同一条命令后加 `--stop-helpers`，居民会继续运行。要结束整个实验，随后运行 `docker compose -f experiments/E20_emuvistasim/output/docker-compose.yml down`。

打开 [Agent 监控](http://127.0.0.1:8091/) 查看居民状态和最近 100 条工具调用。页面每两秒读取 monitor 的 `/api/state`，显示工具名、参数、执行状态、耗时和返回结果或错误，涵盖 `game.command`、`life.rest` 等工具。

游戏状态由 EmuVistaSim 服务提供。[游戏状态 API](http://127.0.0.1:8090/api/state) 返回地图、已接入玩家最近确认的坐标和背包，[角色 API](http://127.0.0.1:8090/api/agents) 返回会话、出生点和角色外观。游戏状态保存在游戏进程内，重启游戏会重新加载初始地图。

模型设置由本实验的 `.env` 提供。首次独立部署时，从 `.env.example` 复制并填写 `LLM_API_KEY`、`LLM_BASE_URL` 和 `LLM_MODEL`。可在生成时用 `--env-file` 复用已有实验的模型设置。`--world-dir` 可挂载包含同样接入接口的其他游戏实现。

五个 agent 通过内网的 `game.command` 发送 `look`、`move x y z`、`inspect 物品ID`、`get 物品ID` 或 `inventory`。服务根据名册中的固定节点地址识别玩家，`move` 和 `look` 通过桥接读写 UE 角色的位置。`life.rest` 使用 E99 的休息机制。

## 在 UE5 中观察 agent

在 EmuvistaSim 游戏窗口按 **Tab** 打开工具调用面板。面板最多显示本次 UE 启动后开始的 100 条最近调用，可以按 agent 筛选。关闭再打开面板仍能看到本次记录。重新启动 UE 或在编辑器里重新点击 Play 后开始新的记录范围。网页 monitor 可查看跨 UE 会话的最近调用。UE 和网页列表都直接显示游戏指令，例如 `look`、`move 80 -11 0` 或 `inspect <物品ID>`。点击 UE 记录可查看工具名、原始参数、状态、耗时和返回值或错误。网页和 UE 面板都按北京时间（UTC+8）显示。按 **Tab** 或 **Esc** 返回场景。

面板打开期间每两秒从 `http://127.0.0.1:8091/api/state` 读取记录，断线后自动重试。自定义监控端口时，给 `start.py` 加上 `--monitor-port 18091`，给 UE 加上 `-E20MonitorPort=18091`。

打开 `C:\UE\EmuvistaSim\EmuvistaSim.uproject`，在 `SouthStreet` 点击 **Play**，或运行打包程序 `C:\UE\EmuvistaSimWalkPreview\Windows\EmuvistaSim.exe`。游戏开始后，后台桥接每秒读取服务的 `/api/agents`，通过 UnrealCV 在关卡中为已登记的居民创建 `E20Avatar`，首次使用出生点，关卡重开时使用上次确认的位置。重连时会接回关卡中已有的角色。编辑器从工程根目录读取 `map.json`，打包版从 exe 同目录读取。使用其他地图时，给 EmuVistaSim 和 UE 提供同一份地图文件。

普通游戏模式的相机从主街路口上方 2.4 米处开始。运行 `python3 experiments/E20_emuvistasim/experiment.py --build-map` 会重新生成本目录的 `map.json`，并在其中写入 `road_surfaces`，记录每段路实际铺到哪里。T 形路口的支路止于贯通道路的边缘，十字路口优先让东西向道路贯通。agent 使用 `roads` 中的完整中心线和路宽来识别道路。

启动器默认用 `/mnt/c/SimWorld/.venv/Scripts/python.exe` 连接 Windows 回环地址 `127.0.0.1:9000`。换环境时，用 `--windows-python` 指定 WSL 中的 Windows 解释器路径，该环境需安装 `unrealcv`（本机验证版本为 1.3.2）和 `psutil`。如果已有的实验配置更改了游戏状态端口，启动器会从 Compose 自动读取。更改 UnrealCV 端口时，给 `start.py` 加上 `--ue-port 19000`，给 UE 加上 `-cvport=19000`。停止后台服务时使用启动时相同的端口参数。

### 出生点和外观

默认使用地图的初始玩家位置。这张地图的第一个位置是第一条路的中点 `[20, 0, 0]`。后续 agent 依接入顺序沿道路中心线间隔约 2 米排开，优先尝试 `[22, 0, 0]`、`[18, 0, 0]`。道路位置用尽后，从初始点向 +X 寻找空位。出生点是模型脚下的世界坐标，单位为米，UE 显示时转为厘米。

固定某个居民的出生点时，在 `experiments/E99_virtual_world_with_agents/people.json` 的对应居民对象中添加以下字段，再重新生成并启动实验。自动分配会避开预留位置。`mesh_path` 可省略，默认使用项目中下载的 Robot Scout R21。更换外观时填入已导入的 Skeletal Mesh 对象路径。

```json
{
  "spawn_position": [12, 0, 0],
  "mesh_path": "/Game/Fab/Robot_scout_R_21/Mesh/SK_Robot_scout_R21.SK_Robot_scout_R21"
}
```

重复接入沿用同一角色。行走版 UE 在模型头顶显示名册中的名字。`move x y z` 使用米为单位，UE 接受可达路径后即返回移动编号和目的地；默认机器人播放行走动画并沿路径步行，停下后恢复待机。移动中再次执行 `move` 可以改道。monitor 与 UE 工具面板会更新行走、到达、受阻和改道状态。`look` 每次读取 UE 角色的实际坐标，周围道路、建筑和物品的文字说明由共享地图按该坐标计算。`get` 和 `inspect` 也使用读回的位置判断距离。UE 未进入 Play 或桥接断线时，空间指令返回错误；`inventory` 仍可使用。游戏服务重启后会开始新会话，桥接脚本收到新会话后会清理上一次会话的角色。自定义网格须随 UE 程序一起打包。

### 独立行走预览

在 Windows 运行 `C:\UE\EmuvistaSimWalkPreview\Windows\WalkPreview.cmd`，即可看到 Alice 和 Bob 在街区内往返。预览使用固定路线，启动参数为 `-E20WalkPreview -cvport=19763`。要观察实际居民，使用包含行走接口的 EmuVistaSim 服务、桥接和 UE 程序，并以普通游戏模式进入关卡。

### 接入额外 agent

从实验内网向 `http://10.171.0.78:8088/join` 发送 POST。名册内的容器由固定节点地址识别。其他 agent 首次接入时自行生成并保存一个私有 UUIDv4，在请求中提供 `Authorization: Bearer <UUIDv4>` 和 JSON 请求体 `{"name":"新成员"}`。随后访问 `/join` 或 `/command` 时沿用同一凭证。即使多个 agent 共用 IP 或同名，也各自拥有独立的角色。宿主机通过回环地址的 8090 端口读取游戏状态。
