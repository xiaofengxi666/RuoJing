---
name: coding-standards
description: 项目的代码规范和最佳实践
metadata:
  type: reference
---

# 代码规范

若境项目的统一代码规范，确保代码质量和可维护性。

## TypeScript 规范

- **严格模式**: 启用 TypeScript 严格模式
- **类型优先**: 优先使用 `interface` 而非 `type`
- **避免 any**: 禁止使用 `any`，必要时使用 `unknown`
- **明确返回类型**: 函数返回类型要明确声明

**Why:** TypeScript 的类型系统能在开发阶段发现大量潜在问题，严格的类型约束提高代码质量。

**How to apply:**
```typescript
// ✅ 推荐
interface UserData {
  id: string;
  name: string;
}

function getUser(id: string): Promise<UserData> {
  return fetch(`/api/users/${id}`).then(res => res.json());
}

// ❌ 避免
function getUser(id: any): any {
  return fetch(`/api/users/${id}`).then(res => res.json());
}
```

## React 组件规范

- **函数式组件**: 使用函数式组件和 Hooks
- **Props 接口**: 组件 Props 使用独立的接口定义
- **默认导出**: 组件使用默认导出，便于懒加载
- **单一职责**: 每个组件只负责一件事

**Why:** 函数式组件更简洁，Hooks 提供更好的逻辑复用，单一职责使组件易于测试和维护。

**How to apply:**
- 将复杂组件拆分为多个小组件
- 提取通用逻辑为自定义 Hook
- 保持组件文件在 200 行以内

相关记忆: [[project-setup]]
