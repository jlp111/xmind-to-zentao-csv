# XMind 测试用例脑图结构规范

## 约定的层级结构

本 skill 处理的 XMind 文件需遵循以下层级约定（与 `prototype-to-testcase` skill 阶段五输出一致）：

```
根节点（脑图标题，如"xxx 测试用例功能点"）
 └── 模块名                          ← 第1层（path[1]）
     └── 功能点名（不带 FP 编号）    ← 第2层（path[2]）
         └── 验证xxx（用例标题）     ← 第3层（path[3]）
             ├── 前置条件：xxx
             └── 步骤：1、步骤描述1
                 2、步骤描述2
                 └── 预期：1、预期结果1
                        2、预期结果2
```

## 节点识别规则

### 用例节点识别

**判定条件**：节点标题以 `验证` 开头。

```
验证总杆奖展示总杆数          ← ✅ 识别为用例
验证自定义奖项仅设冠军时...   ← ✅ 识别为用例
总杆奖                        ← ❌ 不是用例（是功能点）
```

### 子节点识别

用例节点的子节点按前缀识别：

| 前缀 | 含义 | 提取内容 |
|------|------|---------|
| `前置条件：` | 前置条件 | 前缀后的文本 |
| `步骤：` | 测试步骤 | 前缀后的文本 |
| `预期：` | 预期结果 | 前缀后的文本（**注意：预期是步骤的子节点**） |

### 预期节点的层级（重要）

**预期是步骤的子节点，不是用例的直接子节点**：

```
验证xxx                        ← 用例
 ├── 前置条件：xxx              ← 用例的子节点
 └── 步骤：1、xxx               ← 用例的子节点
     2、xxx
     └── 预期：1、xxx           ← 步骤的子节点（用例的孙节点）
            2、xxx
```

解析时需要递归查找步骤节点的子节点来获取预期。

## XMind 文件格式

### 支持的版本

XMind 8 XML 格式（`.xmind` 文件本质是 ZIP 压缩包，内含 `content.xml`）。

### XML 命名空间

```python
NS = '{urn:xmind:xmap:xmlns:content:2.0}'
```

所有元素都在该命名空间下，解析时需带命名空间前缀。

### 关键 XML 结构

```xml
<xmap-content xmlns="urn:xmind:xmap:xmlns:content:2.0">
  <sheet id="xxx" title="脑图标题">
    <topic id="xxx" type="root">
      <title>根节点标题</title>
      <children>
        <topics>
          <topic id="xxx">
            <title>子节点标题</title>
            <children>
              <topics>...</topics>
            </children>
          </topic>
        </topics>
      </children>
    </topic>
  </sheet>
</xmap-content>
```

### 标题提取（关键）

**标题是 `<title>` 子元素的 text，不是 topic 元素的属性**：

```python
# ✅ 正确
title_el = topic.find(f'{NS}title')
title = title_el.text

# ❌ 错误（title 不是属性）
title = topic.get('title')  # 返回 None
```

### 子节点提取

```python
def get_children(topic):
    children = topic.find(f'{NS}children')
    if children is None:
        return []
    topics = children.find(f'{NS}topics')
    if topics is None:
        return []
    return topics.findall(f'{NS}topic')
```

## 字段映射表（XMind → 禅道 CSV）

| XMind 节点 | 路径位置 | 禅道 CSV 列 | 说明 |
|-----------|---------|------------|------|
| 根节点 | path[0] | - | 脑图标题，不映射 |
| 模块名 | path[1] | - | 用于内部分类，不直接映射到 CSV |
| 功能点名 | path[2] | - | 用于优先级判定 |
| 用例标题 | path[3] | C（用例名称） | 直接映射，多文件时加 `[阶段]` 前缀 |
| 前置条件：xxx | 用例子节点 | D（前置条件） | 去除前缀 |
| 步骤：xxx | 用例子节点 | E（步骤） | 去除前缀 + 编号转换 |
| 预期：xxx | 步骤子节点 | F（预期） | 去除前缀 + 编号转换 |

## 多文件合并规则

当传入多个 XMind 文件时：

1. 每个文件可指定一个**阶段标签**（如 `赛中`、`赛后`）
2. 用例名称自动加前缀：`[阶段] 验证xxx`
3. 关键词自动拼接：`关键词前缀_阶段`
4. 所有用例合并到同一个 CSV，按文件顺序排列

## 不符合规范的 XMind 处理

如果 XMind 不符合上述层级约定，脚本会：

- **找不到用例节点**：返回 0 条用例（输出空 CSV，仅表头）
- **缺少前置条件**：该字段留空
- **缺少步骤/预期**：填充占位符 `1. \n`
- **预期不在步骤子节点**：预期留空

建议先用 `prototype-to-testcase` skill 生成标准 XMind，再用本 skill 转换。
