---
name: component-generator
description: 生成标准的 React + TypeScript 组件
triggers:
  - 创建组件
  - 生成组件
  - 新建组件
---

# React 组件生成器

当用户请求创建新的 React 组件时，使用此技能确保生成符合项目规范的组件。

## 生成规范

### 1. 组件文件结构
```
components/
└── ComponentName/
    ├── index.tsx           # 组件实现
    ├── ComponentName.types.ts  # 类型定义（如需要）
    └── ComponentName.module.css  # 样式文件（如使用 CSS Modules）
```

### 2. 组件模板

```typescript
import { FC } from 'react';
import styles from './ComponentName.module.css';

interface ComponentNameProps {
  // 定义 props 类型
}

/**
 * ComponentName 组件
 * @description 组件功能描述
 */
export const ComponentName: FC<ComponentNameProps> = (props) => {
  const {} = props;

  return (
    <div className={styles.container}>
      {/* 组件内容 */}
    </div>
  );
};

export default ComponentName;
```

### 3. 必须包含

1. **类型定义**: Props 接口必须明确定义
2. **JSDoc 注释**: 说明组件用途和主要功能
3. **语义化 HTML**: 使用合适的 HTML 标签
4. **错误处理**: 对可能失败的操作进行处理
5. **默认导出**: 方便懒加载

### 4. 可选增强

- **PropTypes 验证**: 运行时类型检查（如需要）
- **测试文件**: ComponentName.test.tsx
- **Storybook 故事**: ComponentName.stories.tsx
- **示例用法**: README.md 中的使用示例

## 常见组件类型

### 展示组件（Presentational）
- 主要负责 UI 展示
- 通过 props 接收数据
- 无状态或只有 UI 状态
- 可高度复用

### 容器组件（Container）
- 负责数据获取和业务逻辑
- 包含多个展示组件
- 管理状态和副作用
- 与路由或上下文交互

### 页面组件（Page）
- 对应路由的页面级组件
- 组织布局和各个区块
- 处理页面级的数据加载
- 设置页面标题和元数据

## 生成检查清单

在生成组件后，确认：

- [ ] 文件命名符合 PascalCase
- [ ] Props 接口完整定义
- [ ] 包含必要的导入语句
- [ ] 添加了中文注释
- [ ] 考虑了响应式设计
- [ ] 处理了加载和错误状态
- [ ] 导出方式正确
- [ ] 无 TypeScript 类型错误

## 使用示例

**用户请求**: "创建一个用户卡片组件，显示头像、名字和简介"

**生成内容**:
1. 创建 `src/components/UserCard/index.tsx`
2. 定义 `UserCardProps` 接口
3. 实现组件逻辑和布局
4. 添加样式文件
5. 提供使用示例

## 注意事项

- 保持组件职责单一
- 优先使用组合而非继承
- 避免过度设计，从简单开始
- 考虑组件的可测试性
- 使用语义化的 props 命名
