# 重写 README 并润色 CONTRIBUTING

- 目标与验收条件：参照经典开源项目写法，重写中文 `README.md`，新增英文 `README.en.md` 并互设语言切换，润色 `CONTRIBUTING.md`；文中链接指向真实存在的文件。
- 关键变更与决策依据：
  - [CONTRIBUTING.md](../../../CONTRIBUTING.md)：重排为贡献方式、项目结构与环境、提交流程、验证、PR 清单、隐私与安全、Agent 协作、许可证。
  - [README.md](../../../README.md)：重写为简介、功能特性、快速开始（配置、启动、登录 Codex）、常见问题折叠、文档入口、技术栈；顶部加徽章与语言切换。登录、局域网、端口顺延等说明沿用开发日志 09～13 的现行行为，细节仍以 `app/backend/README.md` 为准。
  - [README.en.md](../../../README.en.md)：与中文版逐节对应。界面为中文，按钮名保留原文并加英文释义。
- 验证结果：核对了 `CONTRIBUTING.md` 全部相对链接存在，克隆地址与 `origin` 一致，版本号与 `app/frontend/package.json` 一致；文档改动无自动化测试，两份 README 的渲染效果未预览。
- 遗留问题与下一步：徽章中的版本号为手写，升版本时需同步 `README.md` 与 `README.en.md`；「数据不上传到第三方（模型请求除外）」为按本地优先设计的概括，待维护者确认措辞。
