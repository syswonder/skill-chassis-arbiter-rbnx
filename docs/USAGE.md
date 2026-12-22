# 使用说明：多命令源底盘仲裁

面向需要让多个导航能力共用一台底盘的集成工程师。完成后，Nav2、VLN 等命令源各自
发布到自己的请求话题，由本服务选出一个所有者，统一写 `/cmd_vel`。

<div class="procedure-meta">
  <div><strong>仓库</strong><code>syswonder/skill-chassis-arbiter-rbnx</code></div>
  <div><strong>能力约定</strong><code>robonix/service/chassis_arbiter/status</code>（MCP）</div>
  <div><strong>适用硬件</strong>任意通过 ROS 2 话题接收 <code>geometry_msgs/Twist</code> 的底盘</div>
</div>

> 说明：本包在 Robonix 语义里是 **service**（不产生用户可调用的导航意图，不注册为
> `skill` 类型，Pilot 不会把它当成一项任务去规划）。仓库名沿用 `skill-` 前缀
> 只是为了与同系列社区包保持一致；部署清单中放在 `service:` 段。

## 前置条件

- 已有一个可启动的 Robonix 部署仓库；
- 各命令源能通过配置把速度输出改到 `/chassis/request/<name>`（或你自定义的 `sources` 话题）；
- 原直接向 `/cmd_vel` 写速度的组件均已改走请求话题。

## 在清单中声明

```yaml
service:
  - name: chassis_arbiter
    url: https://github.com/syswonder/skill-chassis-arbiter-rbnx
    branch: main
    config:
      output_topic: /cmd_vel
      sources:
        nav2: /chassis/request/nav2
        vln: /chassis/request/vln
      owner_timeout_s: 0.5
      publish_hz: 50.0
      zero_epsilon: 0.005
```

`rbnx boot` 会拉取仓库并先在包内执行 `build.sh`，再启动 `start.sh`。

### 配置命令源

`sources` 支持两种写法：

```yaml
# 写法一：映射（推荐）
sources:
  nav2: /chassis/request/nav2
  vln: /chassis/request/vln
```

```yaml
# 写法二：列表
sources:
  - {name: nav2, topic: /chassis/request/nav2}
  - {name: vln,  topic: /chassis/request/vln}
```

配置 `sources` 后，服务**只**订阅列出的这些话题；即使某个话题在
`request_prefix` 下，未在 `sources` 中列出也不会被采纳。

不配置 `sources`（或留空）时保持旧的自动发现行为：扫描
`request_prefix`（默认 `/chassis/request/`）下的所有 `Twist` 话题，话题后缀即源名。

## 启动与验证

```bash
bash start.sh
```

在容器内确认服务已注册：

```bash
rbnx caps -v | grep -A4 chassis_arbiter
```

应看到 `chassis_arbiter [ACTIVE] robonix/service/chassis_arbiter`。
日志里会打印生效的配置与订阅情况：

```text
[chassis_arbiter] config: prefix=/chassis/request/ output=/cmd_vel timeout=0.50s hz=50.0 eps=0.005 sources={'nav2': '/chassis/request/nav2', 'vln': '/chassis/request/vln'}
[chassis_arbiter] watching configured request topic /chassis/request/nav2 (source=nav2)
[chassis_arbiter] watching configured request topic /chassis/request/vln (source=vln)
```

## 查询仲裁状态

```jsonc
// robonix/service/chassis_arbiter/status
{"query": ""}
```

返回 JSON：

```json
{
  "owner": "vln",
  "owner_nonzero_age_s": 0.04,
  "latest": {"vx": 0.12, "wz": 0.0},
  "dropped": {"nav2": 17},
  "accepted": {"vln": 42, "nav2": 31},
  "transitions": 3,
  "last_release": {"owner": "nav2", "age_s": 0.53},
  "config": {
    "output_topic": "/cmd_vel",
    "request_prefix": "/chassis/request/",
    "owner_timeout_s": 0.5,
    "publish_hz": 50.0,
    "zero_epsilon": 0.005,
    "sources": {"nav2": "/chassis/request/nav2", "vln": "/chassis/request/vln"}
  }
}
```

`owner` 为当前持有者，`null` 表示空闲输出零速；`dropped` 记录非所有者被丢弃的命令数。

## 仲裁规则

1. 空闲时，第一个发出有限、非零 Twist 的源获得所有权；
2. 持有期间只转发所有者的命令，其他源的命令被丢弃且不排队；
3. 所有者的零速命令会被转发（用于停车），但不刷新租约；
4. 所有者超过 `owner_timeout_s` 未发非零命令，租约释放、输出归零，下一个有效非零命令重新抢占；
5. 非有限值（NaN/inf）始终丢弃。

## 与 lightnav-rbnx-next 对齐的融合配置

```yaml
# Nav2（service-navigation-rbnx）
- name: nav2
  config:
    velocity_output_topic: /chassis/request/nav2

# LightNav 技能（skill-agilex-ranger-lightnav-rbnx）
- name: lightnav_navigation
  config:
    guard_input_topic: /ranger/vln/selected_cmd_vel
    guard_output_topic: /chassis/request/vln

# 仲裁器（本包）
- name: chassis_arbiter
  config:
    output_topic: /cmd_vel
    sources:
      nav2: /chassis/request/nav2
      vln: /chassis/request/vln
```

## 停止与清理

正常 `rbnx shutdown` 会发 Driver(CMD_SHUTDOWN)，服务停止 ROS 循环并发布最终零速。
本包无独立子进程，不需要额外的 `stop.sh`。

## 已知限制

- 没有优先级或抢占：空闲后谁先发非零命令谁拿所有权；
- 不校验速度幅值，只校验有限性；限速需由各命令源或底盘守卫负责；
- 被丢弃的命令不会排队，源需要持续发布自己的目标速度；
- 仅接收 `geometry_msgs/Twist` 的 `linear.x` 与 `angular.z`，不转发 `linear.y`。
