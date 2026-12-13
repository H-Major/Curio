# 隐私要求
由于仓库后期会公开，所以不要将敏感信息提交。敏感信息使用.gitignore防止进入git。

# Agent回答要求

尽量简洁明了，不要输出一大堆冗余的东西。

# 项目目录结构

```text
CurioTree/
├── .github/       # GitHub 工作流与协作模板
├── app/           # 前后端应用源码
├── docs/          # 项目文档
├── experiments/   # 技术验证与原型
├── scripts/       # 项目级自动化脚本
├── tests/         # 系统集成与端到端测试
├── .editorconfig  # 编辑器格式规范
├── .gitattributes # Git 文本与换行规则
├── .gitignore     # Git 忽略规则
├── AGENTS.md      # Agent 工作指南
├── LICENSE        # 非商业源码许可证
└── README.md      # 项目介绍与使用入口
```

# Agent 协作规范索引

每当 `docs/Agent协作/` 新增规范文件时，在本节追加一行指引，格式为`涉及 XXX 时，可按需查阅 [规范名称](docs/Agent协作/文件名.md)`。

- 编写 Git 提交信息时，可按需查阅 [Git Commit 命名规范](<docs/Agent协作/git%20commit命名规范.md>)。
- 创建或重命名 Git 分支时，可按需查阅 [Git 分支命名规范](docs/Agent协作/git分支命名规范.md)。
- 规划或调整项目目录时，可按需查阅 [目录结构设计原则](docs/Agent协作/目录结构设计原则.md)。
- 开始或接续开发任务时，可按需查阅 [开发记录与任务接续机制](docs/Agent协作/开发记录与任务接续机制.md)。
