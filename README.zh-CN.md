# Panasonic PAPAGZ BLE（Home Assistant 集成）

[English](README.md)

> **注：** 本简体中文 README 由 AI 翻译。如有歧义，请以[英文版 README](README.md)为准。

使用 PAPAGZ 协议，通过本地低功耗蓝牙（BLE）控制受支持的中国大陆松下（Panasonic）空调。最初完成硬件实机验证的型号为 `CS-Y18KT10N`。

本仓库是一个兼容 HACS 的自定义集成。可安装代码仅位于 `custom_components/panasonic_papagz_ble/` 目录中；开发文件、测试与部署工具不会被复制到 Home Assistant 中。

## 状态与安全性

本集成会发现名称为 `PAPAGZ-CS*`、`PAPAGZ-CZ*` 或 `PAPAGZ#*` 的可连接蓝牙广播，通过 GATT 获取稳定的 DevID，并暴露已确认的电源开关、运行模式以及整度目标温度。相同型号的设备会附带 DevID 末尾标识字符，便于用户选择目标空调。初始版本有意拒绝支持小数温度步进的能力集，以避免对未验证的写入进行缩放或暴露误导性的 climate 元数据。本集成不会暴露虚拟的室内温度。所有指令均通过匹配的 `0xA1` 指示（indication）进行确认，并且绝不会在写入尝试后自动重放。

自动化测试使用模拟 GATT 边界，从不访问真实蓝牙或物理空调。独立探针工具默认以只读模式运行。实机写入是一个独立的、显式受保护的人工操作流程；任何测试、部署命令或常规冒烟测试都无法隐式触发实机写入。

GitHub Actions 会在推送和 Pull Request 时自动运行 `./scripts/check`、Home Assistant 的 `hassfest` 以及 HACS 验证。本地开发仍支持直接从源码检出进行部署。

## 安装

### HACS 自定义仓库

1. 在 HACS 中，将 `https://github.com/jon-walton/ha-panasonic-papagz-ble` 添加为自定义 **Integration（集成）** 仓库。
2. 安装 **Panasonic PAPAGZ BLE**。
3. 重启 Home Assistant，然后在设备蓝牙广播可见时，前往 **Settings → Devices & services**（设置 → 设备与服务）添加 **Panasonic PAPAGZ BLE**。

Home Assistant 会从仓库的 `custom_components/` 目录安装自定义集成。HACS 安装由 HACS 托管，请勿同时使用源码检出部署脚本同步同一个集成。

### 从源码检出直接部署

如需在本地进行私有迭代开发，请在开发用 Mac 上克隆本仓库，并仅配置已加入 `.gitignore` 的本地连接文件：

```bash
cp .env.example .env
# 填写 .env 中的每一项；请勿将密码或令牌写入该文件。
```

请确认所选的 `HA_HOST` 和 `HA_USER` 已可通过 Mac 的 SSH 密钥或 SSH 配置直接登录，无需交互式密码提示。然后执行部署：

```bash
./scripts/deploy-to-home-assistant.sh
```

如果 `.env` 缺失、配置项为空或不安全、`ssh`/`rsync` 不可用，或继承的环境变量可能提供回退主机，该脚本会在执行 SSH 或 rsync 之前直接失败退出。脚本使用非交互式的现有 SSH 认证方式，并仅将 `custom_components/panasonic_papagz_ble/` 同步到已配置的 `custom_components` 目录。`--delete` 仅作用于这一个集成目标目录内部。

有关近端 Mac / 远程 Mac 工作流、重载与重启规则，以及受保护的实时探针工作流，请参阅[本地开发与部署](docs/local-development.md)。

## 升级

- **源码检出：** 更新或切换到目标提交（commit），重新运行部署脚本，并按照下方的重启指引操作。这是当前的私有开发方式，不依赖于 tag 或 release。
- **HACS 检出 / 自定义仓库安装：** 通过 HACS 更新，并在 HACS 提示文件已替换后重启 Home Assistant。切勿将其与直接 rsync 部署混用。
- **未来的带标签（tag）发布：** 发布归档包为可选项，目前尚未自动化。如果后续发布了带标签的版本，请通过 HACS 的版本选择进行安装/升级，或仅从所选归档包中复制 `custom_components/panasonic_papagz_ble/` 目录。当显式部署源码提交时，绝不会静默替换为某个 tag。

## 开发变更后的重载或重启

- **完整重启 Home Assistant：** 首次安装、修改集成 Python 文件、`manifest.json` 的依赖声明或蓝牙元数据后，必须执行完整重启。Python 自定义集成模块无法安全热替换。
- **重载集成条目：** 修改选项流（options flow）支持的配置项后，仅执行集成条目重载即可，因为该修改无需调用蓝牙。在发生瞬时初始化失败后，也可以对已加载的条目执行单条目 **Reload**（重新加载）以重试。
- **HACS 更新无快捷重载方式：** HACS 替换代码后，请执行完整重启。重载实体或自动化不能替代加载新的自定义集成代码。

## 开发测试

在公开协议、模拟 GATT、部署脚本以及探针 CLI 边界上运行仓库完整的离线检查门禁：

```bash
./scripts/check
```

该脚本会验证 `uv.lock`，然后运行所有单元测试、Python 编译检查、JSON 解析检查、Shell 语法检查以及 `git diff --check`。提交的锁文件可保证可选的 `papagz-probe` 工具链具备可复现性；Home Assistant 仍会从自定义集成的 `manifest.json` 安装运行时依赖。测试覆盖了发出的指令字节、配置流行为、Home Assistant climate 实体行为、事务失败处理、脚本配置安全性以及探针写入保护。这些测试绝不会接触真实蓝牙硬件。

## 恢复不可用的空调

每个已配置的空调都会在其 Home Assistant 设备上暴露一个 **Rescan BLE route**（重新扫描 BLE 路由）按钮。当切换过空调的 Wi-Fi/蓝牙模式，或因无线电竞争导致集成变为不可用时，可以使用此按钮。该操作会发起新的主动蓝牙扫描，建立短生命周期的只读 GATT 会话，并且仅在读取到的 B1 DevID 与 A1 已确认状态均与现有配置条目匹配时才接受新路由。它不会创建新条目，也不会更改任何空调设置。

按下该按钮前，请先关闭微信或任何可能已连接到该空调的单客户端 BLE 会话。空调上的 Wi-Fi 指示灯状态仅作指示用途；切换或观察该指示灯本身并不是恢复指令。如果重新扫描失败，集成会保留原有的地址和已确认状态不变，并在 Home Assistant 中报告失败原因。

## 实时探针（Live probe）

安装单独的可选依赖并运行安全的默认只读检查：

```bash
python3 -m pip install -e '.[probe]'
papagz-probe
```

只读路径会发现设备、建立连接、读取能力/身份信息/已确认状态，然后断开连接。如需执行受控且可逆的温度测试，请遵循完整的[实时探针工作流](docs/local-development.md#reversible-live-temperature-check)。探针会记录并保护原始温度和电源状态。如果空调原本处于关机（OFF）状态，则需要一个由人工分两步触发的恢复方案；物理显示屏上的状态不一致是停止操作信号，而不是继续发送下一条指令的提示。

## 协议参考

脱敏后的协议说明、证据标签以及精确捕获的基准帧（golden frames）见[协议参考文档](docs/papagz-protocol-reference.md)。厂商 JavaScript 代码、临时解包路径以及机器特定路径均未提交到仓库中。
