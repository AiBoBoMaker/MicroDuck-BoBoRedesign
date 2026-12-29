# R18 HD1910 扩展动作

适用带 plaza_guard 1 的 BoBoMaker robotd。安装器检查程序能力、核对动作包 SHA-256、保留原包和配置备份，只追加四个独立动作。默认不改手柄。中控连接后展开手柄按键映射，刷新、选动作、保存更改。Y 保留头部控制。切勿把未验证的模型直接放进旧版配置。

- 深蹲按 823 g 训练，蹲 3 秒，1.5 秒自动起立。抖一抖运行 3.1 秒。
- 跳跃需原地站稳，前方留出空间，1 秒动作后收尾 0.3 秒。倒立需手动倒置、全程托住，最长 30 秒，结束交回行走。两个动作均有跌落风险，尚未在本机做动态验证。首次测试请用支架和软垫，避开人和桌边。
- 新动作只从行走或站立进入，要求实时 IMU、摇杆回中、无其他动作。倒立需重力 Z ≥ 0.85，其他三个需 Z ≤ -0.95。跳跃与倒立使用训练端目标滤波 1.0，保留当前舵机增益。保护只检查开始条件，不保证平衡或落地。
- 安装完成后需重启运动服务或按镜像安装流程重启。备份在 /etc/robot/robotd.toml.before-plaza-*。

## 来源

[动作广场](https://github.com/fanhao375/microduck-replica/tree/17bdf1c13d3a6e95c4e25da04a8036a8e13c3a42/docs/motion-plaza/motions) 的 crouch-leywl.zip（Ley-WL，Apache-2.0，原许可见包内）、idle_chest.zip、handstand.zip。
跳跃取自 [Studio 2026.12.20](https://github.com/fanhao375/microduck-replica/releases/tag/microduck-software-v2026.12.20) 的 studio/studio/more-motions/hop_stable.zip。保留原包。项目维护者已确认本次随仓库分发这四个动作包的授权。
tomli 2.0.1 用于 Python 3.10，MIT 许可见 tomli/LICENSE。
