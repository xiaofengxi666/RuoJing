# 若境 Web Application

## 项目概述
若境是一个参加支付宝黑客松比赛的创新 Web 应用项目，基于现代化的前端技术栈构建。

## 技术栈
- **框架**: React 18 - 使用函数式组件和 Hooks
- **构建工具**: Vite 5.x - 快速的开发体验和 HMR
- **开发语言**: TypeScript - 类型安全
- **包管理器**: npm
- **样式方案**: 待定（建议 Tailwind CSS 或 CSS Modules）
- **状态管理**: 待定（根据复杂度选择 Zustand/Context API）
- **路由**: 待定（如需要可使用 React Router）

## 项目结构
```
web/
├── src/
│   ├── components/    # 可复用组件
│   ├── pages/         # 页面组件
│   ├── hooks/         # 自定义 Hooks
│   ├── utils/         # 工具函数
│   ├── types/         # TypeScript 类型定义
│   ├── assets/        # 静态资源（图片、字体等）
│   ├── styles/        # 全局样式
│   └── App.tsx        # 根组件
├── public/            # 公共静态资源
├── dist/              # 构建输出（不提交到 git）
├── .claude/           # Claude 配置和记忆
└── node_modules/      # 依赖包（不提交到 git）
```

## 开发命令
```bash
npm install          # 安装依赖
npm run dev          # 启动开发服务器 (http://localhost:5173)
npm run build        # 构建生产版本
npm run preview      # 预览生产构建
npm run lint         # 代码检查（如已配置）
```

## 代码规范
### TypeScript
- 优先使用接口（interface）定义对象类型
- 避免使用 `any`，必要时使用 `unknown`
- 为函数参数和返回值提供明确的类型
- 使用类型推导，不需要显式声明所有类型

### React 组件
- 使用函数式组件，避免类组件
- 自定义 Hook 以 `use` 开头
- Props 接口以组件名 + `Props` 命名，如 `ButtonProps`
- 组件文件使用 PascalCase 命名
- 一个文件一个主要组件，辅助组件可以放在同一文件

### 命名约定
- 组件：PascalCase（如 `UserProfile.tsx`）
- 函数/变量：camelCase（如 `getUserData`）
- 常量：UPPER_SNAKE_CASE（如 `API_BASE_URL`）
- 文件夹：kebab-case（如 `user-profile/`）

### 代码组织
- 导入顺序：React → 第三方库 → 本地模块 → 样式
- 组件内部顺序：Props → State → Effects → Handlers → Render
- 保持函数简短，单一职责
- 复杂逻辑提取为自定义 Hook

## Git 工作流
- 主分支：`main`
- 功能开发：创建特性分支 `feature/功能名`
- 提交信息：使用中文，格式：`类型: 描述`
  - `feat: 新功能`
  - `fix: 修复问题`
  - `refactor: 重构代码`
  - `style: 样式调整`
  - `docs: 文档更新`

## Claude 工作指南
### 代码生成
- 生成的代码要完整、可运行
- 包含必要的导入语句和类型定义
- 添加适当的中文注释说明关键逻辑
- 考虑边界情况和错误处理

### 文件操作
- 创建新组件时同时创建对应的类型文件（如需要）
- 修改代码前先读取文件了解现有结构
- 保持代码风格与项目一致

### 问题处理
- 遇到错误时，先分析错误信息
- 提供具体的解决方案，不只是建议
- 如需要安装依赖，使用 npm 而非 yarn

### 用户体验
- 优先考虑交互体验和视觉呈现
- 确保响应式设计，支持移动端
- 注意加载状态和错误提示
- 考虑无障碍访问（语义化 HTML、键盘导航）

## 性能优化建议
- 使用 `React.memo` 避免不必要的重渲染
- 合理使用 `useMemo` 和 `useCallback`
- 图片使用懒加载
- 代码分割（React.lazy + Suspense）
- 避免在渲染函数中创建新对象/数组

## 安全注意事项
- 不在前端代码中存储敏感信息
- 对用户输入进行验证和清理
- 使用 HTTPS 进行 API 通信
- 实现适当的 CORS 策略

## 支付宝黑客松相关
- 关注创新性和实用性
- 注重产品完成度和用户体验
- 准备演示和展示材料
- 考虑商业价值和可扩展性
