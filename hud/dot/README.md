# Astra Dot 对话指纹（Windows x64 本地预览）

右键 Astra 浮窗或点击齿轮，选择「Dot 对话指纹…」。它紧邻原有的「模型指纹…」，打开面板不会发起抽检。重复选择会唤回同一窗口。最小化可保留样本，关闭或按 Esc 会退出面板。

本地定制的 Astra 1.4.1-beta.7 与 Dot 0.1.2 配套使用。面板随浮窗配色更新，未提供色板时使用独立版深色样式。菜单名称支持中英文，面板正文为中文。官方更新可能覆盖本地菜单，仍可从 Windows 开始菜单打开「Astra Dot 对话指纹」。

Dot 安装包位于 `installer/dist/dot/AstraDot-Setup.exe`。安装到独立空目录，不能覆盖 Astra 主目录。再次运行同一安装程序可原位覆盖，换目录请先从「已安装的应用」卸载 Dot 面板。面板依赖同一 Windows 用户已安装、正在自动跟随的 Astra 浮窗，无独立在线更新源。

1. 在 Dot 打开目标本地会话，等 Astra 完成识别，再核对面板里的会话名称、ID 尾号、模型和推理档位。标题取自本地索引，可能缺失或过期。浮窗记录对应它最后识别的会话。
2. 点击「复制第 1 题」并核对锁定的会话。若剪贴板忙，可选中面板里的完整题目手动复制，或点「再次复制当前题」，两种方式保留同一道题。把题目单独发送到该会话。只接受纯数字回答，等待本机排名后再继续下一题。不要追加说明、图片或中途插话。
3. 每发一题会产生正常对话用量。面板不会替你发送、启动 CLI 抽检或改变 Astra 的抽检配置。若不希望 Astra 另外触发抽检，请先在主程序中核对自动抽检设置。
4. 可以只测一题，也可以在同一会话继续到三题。切换会话会暂停，切回原对话可继续。重新开始、切换模型或重启 Astra 后使用「清空并跟随」。
5. 若当次未被识别，请确认正在查看的对话与锁定对象一致。不要重复发送同一道题。缺少可用日志、轮次被取消或缺少请求模型时无法给出对应结论。

## 结果与边界

- 上方是 Astra 浮窗的近期记录。中间是本批实际收到的回复。底部是 Astra 关联的独立抽检，可能在不同时间、不同档位进行，不能代替对话取样。
- 只读取选定本机活动 JSONL 在复制题目之后新增的记录，核对会话、轮次、模型及档位。使用题目要求数量截断，少于 80 个数字、超出 1–355、含说明、同轮追加消息或工具调用均不采纳。缺失系统指纹不代表一致，已记录的系统指纹发生变化时不合并。
- 同一会话上下文会影响后续回复，三组并不保证相互独立。首选和库内相对概率只描述与 Dubias 样本库的相似度。单组、两组和未校准的结果不显示百分比。出现「无法判定」不会改用独立抽检填充。
- 会话目录取 `CODEX_HOME/sessions` 或当前用户的 `.codex/sessions`。不支持远程会话、归档或仅有压缩日志的会话。本批数字保留在内存，计分时将数字和题长写到独立的临时目录，调用已安装的 `AstraHUD.exe --run-dubias --input numbers.json`，结束后清理输入和报告。原对话及 Astra 原有的历史记录不会被删除。

## 构建与回归

使用 Windows 的 .NET Framework 4.8、PowerShell 7 和 NSIS 3 Unicode。在仓库根目录执行以下命令。图标来自本机 Astra 安装目录，取样模板来自 [astra_watch.py](../astra_watch.py)。若注册位置不可用，可向构建脚本传入 `-AstraApp` 指定包含 AstraHUD.exe 的目录。

```powershell
$nsis = (Get-Command makensis.exe).Source
& ./installer/dot/Build.ps1 -Check -MakeNsis $nsis
$location = (Get-ItemProperty 'HKCU:/Software/Microsoft/Windows/CurrentVersion/Uninstall/Astra_Take_me_away').InstallLocation
$env:ASTRA_TEST_EXE = Join-Path $location 'app/AstraHUD.exe'
& ./installer/dist/dot/DotChecks.exe
```

默认测试使用合成日志与注入的剪贴板接收器，操作真实 WPF 控件和离线计分器。可选传入一个已有三组历史抽检结果的会话 ID，额外检查当前浮窗和本地日志绑定、历史样本首选与两位小数概率回放。均不向聊天发送新请求。
