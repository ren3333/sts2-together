# STS2 Together

在《杀戮尖塔 2》私人双人房里和当前 Codex 对话一起爬塔。你玩自己的角色，Codex 读取局面、决定队友怎么出牌，也能在游戏聊天框里商量下一步。

> 试着说「等我上易伤」「先打右边」「下一层走商店」。需要支持本机命令和持续工具调用的 Codex 会话，回复和动作会有延迟。

## 适用环境

| 项目 | 版本及范围 |
| --- | --- |
| 游戏 | Windows Steam 版 v0.111.1，构建 cc1f9462，中文界面，档位 1 |
| 上游 | [AiTeammate 2.5.1](https://github.com/YuWan886/STS2-AiTeammate/releases/tag/v2.5.1) 及其要求的 STS2-RitsuLib |
| 本项目 | TogetherLink 1.3.0 源码、Python 控制器、[Codex 技能](SKILL.md) |
| 工具 | Python 3.10+ 标准库、PowerShell 7.4+（开发环境为 pwsh 7.7） |

本项目为非官方实验。感谢一条鱼丸_ 的 [AiTeammate](https://github.com/YuWan886/STS2-AiTeammate) 提供队友席、游戏状态、聊天和动作接口。仓库不分发游戏、第三方模组、美术资源或存档。

## 安装

1. 下载源码，解压到独立的 sts2-together 文件夹。想让 Codex 发现技能，可放在用户目录下的 .codex/skills/sts2-together，确保 SKILL.md 直接位于其中。已有同名技能请另存，避免覆盖个人修改。
2. 备份自己的存档和模组配置。按上游说明安装依赖，运行一次游戏生成配置后退出。此版要求游戏根目录下有 mods/AiTeammate/lib/0.111.1/AiTeammate.Content.dll。仅放在工坊缓存目录的副本不适用，避免重复加载。
3. 按下节核对本机配置。在项目根目录打开终端，把路径换成 Steam「浏览本地文件」显示的游戏根目录。

~~~powershell
pwsh -NoProfile -File ./build.ps1 -Game "D:/Games/Slay the Spire 2"
python -B -m unittest discover -s tests -v
~~~

4. 把 **build/TogetherLink 整个目录**复制到游戏根目录的 mods 下。检查 mods/TogetherLink 里直接包含 TogetherLink.dll 和 TogetherLink.json。保留 build/local.json，它在本机保存安装路径与校验值。重新编译后需同步两个新文件。
5. 登录 Steam，在游戏关闭时运行以下检查。正常会返回 game 为 closed 和本地存档摘要。若版本或清单不匹配，请核对安装目录、版本和本次构建产物，不要跳过校验。

~~~powershell
python -B scripts/together.py status
~~~

## 本机设置和隐私

参见上游[外部控制说明](https://github.com/YuWan886/STS2-AiTeammate/blob/main/docs/dsh-agent-bridge.md)。设置文件通常位于 %APPDATA%/SlayTheSpire2/steam/当前账号目录/mod_data/AiTeammate/settings.json。通过上游设置界面或在游戏关闭时调整以下字段，保留其他配置。

| 值 | 字段 |
| --- | --- |
| true | EnableAgentBridge、AgentBridgeAllowActions、AgentChatToDsh |
| false | EnablePersonalityGrowth、EnableLongTermMemory、EnableDecisionLog、EnableTrafficLog、EnableVoice、EnableScreenshotTool、AgentChatFallbackToBackend、AutoLaunchAgentSession、EnableSoloClimb |
| 0 | AgentFallbackSeconds |
| 本机未占用的整数端口，例如 36477 | AgentBridgePort |
| 上游生成或自行在本机生成的独立随机值 | AgentBridgeToken |
| 留空 | 所有以 ApiKey 结尾的字段 |

仅在自己主持的私人双人房使用。控制器连接 127.0.0.1，请勿对外开放端口。不要公开设置文件、令牌或原始状态输出。无需额外模型密钥，游戏局面和聊天会进入当前 Codex 对话，消耗其额度。关闭模组记忆不会关闭 Codex 聊天记录或游戏存档。

## 开始玩

打开能访问本项目的 Codex 对话，说「使用 sts2-together，陪我玩一局杀戮尖塔 2」。首次启动时确认模组已启用，按需重启。自己创建多人标准房，添加 AI，等队友就绪后再准备。先试一句文字，再打一回合。结束时先保存退出游戏，再结束会话。

手动调试可在一个终端运行 python -B scripts/together.py start，在另一个终端用 status 和 look 检查状态。不要启动两份监听器。start 负责启动或连接游戏和保持通道，出牌与回复仍需要活跃会话。

## 限制与回退

- 游戏或模组更新可能改变接口，版本不匹配时会拒绝运行。请先在独立环境验证。
- 原模组在请求重叠、无有效回复时仍可能触发备用决策。counts 是进程累计统计，备用方案含出牌不代表已执行。队友不一定能看到玩家投票，改票限地图尚未结算时。
- 指定友方目标、附魔零费牌、自动结算的奖励仍有限制。不能保证零延迟或全程无接管。
- 开发环境的个人版完成过双人实战。公开源码版通过编译和离线测试，尚未在另一台电脑完成实战验证。
- 卸载时退出游戏，将 mods/TogetherLink 移出模组目录，恢复自己备份的上游配置，移走本项目技能即可。无需更改存档。
