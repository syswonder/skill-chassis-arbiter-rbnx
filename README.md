# Chassis command arbiter

Robonix 服务：把多个底盘速度命令源（如 Nav2、VLN 技能）汇聚到唯一输出话题，
按"先到先得"的所有权租约仲裁，避免多个导航源互相覆盖 `/cmd_vel`。

- Provider ID：`chassis_arbiter`
- 命名空间：`robonix/service/chassis_arbiter`
- 契约：`robonix/service/chassis_arbiter/status`（MCP）
- 输出：默认 `/cmd_vel`，是底盘唯一的写入者

## 融合示例（Nav2 + VLN）

`lightnav-rbnx-next` 的用法：Nav2 把速度发到 `/chassis/request/nav2`，
LightNav 技能把速度发到 `/chassis/request/vln`，由本服务仲裁后统一写 `/cmd_vel`。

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

同时在对应服务/技能里把速度输出指到自己的请求话题：

- Nav2：`velocity_output_topic: /chassis/request/nav2`
- LightNav 技能：`guard_output_topic: /chassis/request/vln`

## 配置项

| 字段 | 默认 | 说明 |
| --- | --- | --- |
| `output_topic` | `/cmd_vel` | 唯一输出话题 |
| `sources` | `{}`（自动发现） | `{源名: 话题}` 映射；配置后只监听这些话题，未配置的话题被忽略 |
| `request_prefix` | `/chassis/request/` | `sources` 为空时按前缀自动发现，后缀即源名 |
| `owner_timeout_s` | `0.5` | 所有者无有效非零命令超过此时间后释放租约 |
| `publish_hz` | `50.0` | 输出发布频率 |
| `zero_epsilon` | `0.005` | 低于此值视为零速：转发但不刷新租约、不能抢所有权 |
| `discovery_interval_s` | `1.0` | 自动发现模式下的重扫间隔 |

`config.spec` 给出完整字段说明。

## 仲裁规则

1. 空闲时，第一个发出有限、非零 Twist 的源获得所有权；
2. 持有期间只转发所有者的命令，其他源的命令被丢弃且不排队；
3. 所有者的零速命令会被转发（用于停车），但不刷新租约；
4. 所有者超过 `owner_timeout_s` 未发非零命令，租约释放、输出归零，下一个有效非零命令重新抢占；
5. 非有限值（NaN/inf）始终丢弃。

## 状态查询

```jsonc
// robonix/service/chassis_arbiter/status
{"query": ""}
```

返回 JSON，含 `owner`、`owner_nonzero_age_s`、`latest`、`dropped`、`accepted`、
`transitions`、`last_release`、`config`（含已配置的 `sources`）。

## 测试

```bash
python3 -m unittest discover -s tests -q
```
