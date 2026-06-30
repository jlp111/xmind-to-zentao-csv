#!/usr/bin/env python3
"""
将 XMind 测试用例脑图转换为禅道测试用例导入 CSV 格式。

支持：
- 单个或多个 XMind 文件合并导入
- 根据用例内容关键词自动匹配禅道所属模块（MODULE_KEYWORD_MAP）
- 自定义平台、模块、关键词、优先级规则
- 自动识别 XMind 层级（模块→功能点→用例→前置/步骤/预期）
- 输出符合禅道模板的 CSV（UTF-8 BOM 编码，全字段引号包裹）

用法：
  # 自动匹配模块（默认行为）
  python3 xmind_to_zentao_csv.py \
    --xmind input.xmind \
    --output output.csv \
    --keyword "高尔夫赛事奖项"

  # 强制指定模块
  python3 xmind_to_zentao_csv.py \
    --xmind input.xmind \
    --output output.csv \
    --module "/首页(#259)" \
    --keyword "高尔夫赛事奖项"

  # 多文件合并（每个文件作为一个"阶段"标签）
  python3 xmind_to_zentao_csv.py \
    --xmind 赛中.xmind 赛后.xmind \
    --phase 赛中 赛后 \
    --output 合并.csv \
    --keyword "高尔夫赛事奖项"
"""
import argparse
import zipfile
import xml.etree.ElementTree as ET
import csv
import re
import sys

NS = '{urn:xmind:xmap:xmlns:content:2.0}'

# ============================================================
# XMind marker-id → 禅道优先级 映射
# 与 prototype-to-testcase skill 阶段五输出的 marker 保持一致：
#   priority-1 (红) → P0 → 禅道 1（高）
#   priority-2 (橙) → P1 → 禅道 2（中）
#   priority-3 (黄) → P2 → 禅道 3（低）
#   priority-4 (绿) → P3 → 禅道 4（最低）
# ============================================================
MARKER_TO_PRIORITY = {
    'priority-1': '1',  # P0 → 禅道 1
    'priority-2': '2',  # P1 → 禅道 2
    'priority-3': '3',  # P2 → 禅道 3
    'priority-4': '4',  # P3 → 禅道 4
}

# 禅道模板下拉选项（参考值列表，仅首行数据填充）
TYPE_OPTIONS = '\n单元测试\n接口测试\n功能测试\n安装部署\n配置相关\n性能测试\n安全相关\n其他'
STAGE_OPTIONS = '\n单元测试阶段\n功能测试阶段\n集成测试阶段\n系统测试阶段\n冒烟测试阶段\n版本验证阶段'
PLATFORM_OPTIONS = '主干(#0)\nServer(#1)\nIOS(#2)\nAndroid(#3)\nHMOS(#4)\nWeChat(#5)\n小程序(#6)\n元服务(#13)\n旧后台(#14)\n新后台(#15)'

# ============================================================
# 模块自动映射配置
# 根据 XMind 用例内容中的关键词，自动匹配禅道所属模块路径。
# 匹配优先级：从上到下，第一个命中的关键词即采用。
#
# 模块树结构（带禅道模块 ID）：
#   首页(#221)
#     ├── 球队成员(#224)、球队场数(#225)、个人场数(#226)
#     ├── 球队章程(#227)、费用账单(#228)、队史相册(#229)
#     ├── 个人消息(#230)、管理架构(#231)、物品清单(#232)
#     ├── 成员审批(#233)、球队商城(#234)、赛事(#235)
#   约球(#222)
#     ├── 约小组(#236)
#     │   ├── 广场(#252)、我参与的(#253)、筛选(#254)、发起约球(#255)
#     └── 约单人(#237)
#         ├── 广场(#256)、私信(#257)、筛选(#258)
#   我的(#223)
#     └── 顶部资料(#241)、球队卡片(#242)、我的订单(#243)、约球数据(#244)、个人相册(#245)
#   设置(#246)
#     └── 个人资料(#247)、地址管理(#248)、个人喜好(#249)、球队凭证(#250)、隐私设置(#251)
#
# 格式要求：/父模块/子模块(#ID)
#   - 父级模块只写名称（不带 ID）
#   - 最后一级模块带 (#ID) 后缀
#   - 例：/首页/赛事(#235)、/约球/约小组(#236)、/设置(#246)
# ============================================================
MODULE_KEYWORD_MAP = [
    # --- 首页 > 赛事（高尔夫赛事管理相关）---
    {
        'keywords': ['赛事', '奖项', '比赛', '成绩', '排名', '积分', '杆数',
                     '总杆', '净杆', 'par', '鸟', '鹰', '柏忌', '双柏忌',
                     '队管', '队长', '参赛', '赛中', '赛后', '赛前',
                     '获奖', '奖品', '冠军', '亚军', '自定义奖'],
        'module_path': '/首页/赛事(#235)',
    },
    # --- 首页 > 球队成员 ---
    {
        'keywords': ['球队成员', '成员管理', '队员管理'],
        'module_path': '/首页/球队成员(#224)',
    },
    # --- 首页 > 球队场数 ---
    {
        'keywords': ['球队场数', '球队场次'],
        'module_path': '/首页/球队场数(#225)',
    },
    # --- 首页 > 个人场数 ---
    {
        'keywords': ['个人场数', '个人场次'],
        'module_path': '/首页/个人场数(#226)',
    },
    # --- 首页 > 球队章程 ---
    {
        'keywords': ['球队章程', '章程规则'],
        'module_path': '/首页/球队章程(#227)',
    },
    # --- 首页 > 费用账单 ---
    {
        'keywords': ['费用账单', '账单', '费用明细', 'AA'],
        'module_path': '/首页/费用账单(#228)',
    },
    # --- 首页 > 队史相册 ---
    {
        'keywords': ['队史相册', '相册', '照片'],
        'module_path': '/首页/队史相册(#229)',
    },
    # --- 首页 > 个人消息 ---
    {
        'keywords': ['个人消息', '消息通知', '系统消息'],
        'module_path': '/首页/个人消息(#230)',
    },
    # --- 首页 > 管理架构 ---
    {
        'keywords': ['管理架构', '组织架构', '球队管理'],
        'module_path': '/首页/管理架构(#231)',
    },
    # --- 首页 > 物品清单 ---
    {
        'keywords': ['物品清单', '物品管理', '装备'],
        'module_path': '/首页/物品清单(#232)',
    },
    # --- 首页 > 成员审批 ---
    {
        'keywords': ['成员审批', '加入审批', '申请'],
        'module_path': '/首页/成员审批(#233)',
    },
    # --- 首页 > 球队商城 ---
    {
        'keywords': ['球队商城', '商城', '商品', '购买'],
        'module_path': '/首页/球队商城(#234)',
    },
    # --- 约球 > 约小组 ---
    {
        'keywords': ['约小组', '小组约球', '组队约球', '多人约球',
                     '我参与的', '发起约球'],
        'module_path': '/约球/约小组(#236)',
    },
    # --- 约球 > 约单人 ---
    {
        'keywords': ['约单人', '单人约球', '个人约球', '1v1', '私信'],
        'module_path': '/约球/约单人(#237)',
    },
    # --- 约球（通用，含广场/筛选等跨子模块关键词）---
    {
        'keywords': ['约球', '约球广场', '约球筛选', '约球私信',
                     '广场', '筛选'],
        'module_path': '/约球(#222)',
    },
    # --- 我的 > 我的订单 ---
    {
        'keywords': ['我的订单', '订单'],
        'module_path': '/我的/我的订单(#243)',
    },
    # --- 我的 > 约球数据 ---
    {
        'keywords': ['约球数据', '约球统计'],
        'module_path': '/我的/约球数据(#244)',
    },
    # --- 我的 > 球队卡片 ---
    {
        'keywords': ['球队卡片', '球队信息卡'],
        'module_path': '/我的/球队卡片(#242)',
    },
    # --- 我的 > 顶部资料 ---
    {
        'keywords': ['顶部资料', '个人资料卡', '资料头部'],
        'module_path': '/我的/顶部资料(#241)',
    },
    # --- 我的 > 个人相册 ---
    {
        'keywords': ['个人相册', '我的相册'],
        'module_path': '/我的/个人相册(#245)',
    },
    # --- 我的（通用）---
    {
        'keywords': ['我的主页', '个人中心', '我的'],
        'module_path': '/我的(#223)',
    },
    # --- 设置 > 个人资料 ---
    {
        'keywords': ['个人资料', '资料编辑'],
        'module_path': '/设置/个人资料(#247)',
    },
    # --- 设置 > 地址管理 ---
    {
        'keywords': ['地址管理', '收货地址', '地址'],
        'module_path': '/设置/地址管理(#248)',
    },
    # --- 设置 > 个人喜好 ---
    {
        'keywords': ['个人喜好', '偏好设置', '喜好'],
        'module_path': '/设置/个人喜好(#249)',
    },
    # --- 设置 > 球队凭证 ---
    {
        'keywords': ['球队凭证', '凭证', '邀请码'],
        'module_path': '/设置/球队凭证(#250)',
    },
    # --- 设置 > 隐私设置 ---
    {
        'keywords': ['隐私设置', '隐私'],
        'module_path': '/设置/隐私设置(#251)',
    },
    # --- 设置（通用）---
    {
        'keywords': ['设置', '配置', '账户设置'],
        'module_path': '/设置(#246)',
    },
]

# 所有关键词都未命中时的兜底模块
FALLBACK_MODULE = '/首页(#221)'


def resolve_module(case, custom_module=None):
    """根据用例内容自动匹配禅道模块路径。

    匹配逻辑：
    1. 优先使用 --module 参数指定的模块（如果用户显式指定）
    2. 否则遍历 MODULE_KEYWORD_MAP，按顺序匹配关键词
    3. 关键词来源：用例标题 + 功能点名 + 模块名 + 步骤 + 预期
    4. 全部未命中则使用 FALLBACK_MODULE
    """
    if custom_module:
        return custom_module

    # 收集所有可匹配文本
    text = ' '.join([
        case.get('title', ''),
        case.get('feature', ''),
        case.get('module', ''),
        case.get('steps_raw', ''),
        case.get('expected_raw', ''),
    ])

    for entry in MODULE_KEYWORD_MAP:
        if any(kw in text for kw in entry['keywords']):
            return entry['module_path']

    return FALLBACK_MODULE


def parse_xmind(filepath):
    """解析 xmind 文件，提取测试用例列表。

    XMind 层级结构（约定）：
      根节点（脑图标题）
        └── 模块名                      ← path[1]
            └── 功能点名                ← path[2]
                └── 验证xxx（用例标题）  ← path[3]
                    ├── 前置条件：xxx
                    └── 步骤：1、xxx
                        └── 预期：1、xxx

    返回：[ {module, feature, title, precondition, steps_raw, expected_raw}, ... ]
    """
    with zipfile.ZipFile(filepath, 'r') as z:
        content_xml = z.read('content.xml')

    root = ET.fromstring(content_xml)
    sheet = root.find(f'{NS}sheet')
    root_topic = sheet.find(f'{NS}topic')

    test_cases = []

    def get_title(topic):
        # XMind 8 格式中，标题是 <title> 子元素的 text，不是属性
        title_el = topic.find(f'{NS}title')
        return title_el.text if title_el is not None and title_el.text else ''

    def get_marker_priority(topic):
        """从 topic 的 marker-refs 中提取优先级 marker-id。
        返回 marker-id（如 'priority-1'）或 None。
        """
        marker_refs = topic.find(f'{NS}marker-refs')
        if marker_refs is None:
            return None
        for marker_ref in marker_refs.findall(f'{NS}marker-ref'):
            marker_id = marker_ref.get('marker-id', '')
            if marker_id.startswith('priority-'):
                return marker_id
        return None

    def get_children(topic):
        children = topic.find(f'{NS}children')
        if children is None:
            return []
        topics = children.find(f'{NS}topics')
        if topics is None:
            return []
        return topics.findall(f'{NS}topic')

    def walk(topic, path):
        title = get_title(topic)
        current_path = path + [title]
        children = get_children(topic)

        # 用例节点识别：标题以"验证"开头
        if title.startswith('验证'):
            precondition = ''
            steps_raw = ''
            expected_raw = ''
            marker_id = get_marker_priority(topic)  # 读取用例节点的优先级 marker

            for child in children:
                ct = get_title(child)
                if ct.startswith('前置条件：'):
                    precondition = ct[len('前置条件：'):]
                elif ct.startswith('步骤：'):
                    steps_raw = ct[len('步骤：'):]
                    # 预期是步骤的子节点
                    for gc in get_children(child):
                        gct = get_title(gc)
                        if gct.startswith('预期：'):
                            expected_raw = gct[len('预期：'):]

            module = path[1] if len(path) > 1 else ''
            feature = path[2] if len(path) > 2 else ''
            test_cases.append({
                'module': module,
                'feature': feature,
                'title': title,
                'precondition': precondition,
                'steps_raw': steps_raw,
                'expected_raw': expected_raw,
                'marker_id': marker_id,  # XMind marker-id（如 'priority-1'）
            })
        else:
            for child in children:
                walk(child, current_path)

    walk(root_topic, [])
    return test_cases


def format_numbered_text(raw):
    """将 '1、xxx\n2、xxx' 转换为禅道格式 '1. xxx\n2. xxx\n'

    禅道要求步骤/预期以 "数字. " 编号，每行一条，末尾换行。
    XMind 中通常用中文编号 "1、"，需统一转换。
    """
    if not raw or not raw.strip():
        return '1. \n'
    lines = raw.split('\n')
    formatted = []
    for line in lines:
        line = line.strip()
        if not line:
            continue
        # 中文编号 1、 → 英文编号 1.
        line = re.sub(r'^(\d+)、', r'\1. ', line)
        # 已是英文编号则保留
        if not re.match(r'^\d+\. ', line):
            # 无编号的行自动加编号
            line = f'{len(formatted) + 1}. {line}'
        formatted.append(line)
    return '\n'.join(formatted) + '\n'


def get_priority(case):
    """判定禅道优先级 (1=高, 2=中, 3=低, 4=最低)

    优先级判定顺序（重要）：
    1. **优先使用 XMind marker**：若用例节点携带 priority-1/2/3/4 marker，
       直接映射为禅道 1/2/3/4。这是与 prototype-to-testcase skill 阶段五
       输出对齐的"准确优先级"。
    2. **回退到关键词判定**：无 marker 时（如旧版 XMind），用功能点关键词
       粗判（边界/小程序/输入框/缺省 → 中优先级 2，其他 → 高优先级 1）。

    返回值：'1' / '2' / '3' / '4'
    """
    # ── 第1优先级：XMind marker 准确识别 ──
    marker_id = case.get('marker_id')
    if marker_id and marker_id in MARKER_TO_PRIORITY:
        return MARKER_TO_PRIORITY[marker_id]

    # ── 第2优先级：关键词回退（无 marker 时）──
    feature = case.get('feature', '')
    module = case.get('module', '')
    text = feature + module
    if any(k in text for k in ['边界', '小程序', '输入框', '缺省', '数据联动', '状态联动']):
        return '2'
    return '1'


def build_csv(xmind_files, phases, platform, module_path, keyword_prefix,
              case_type, stage, output_path):
    """构建禅道 CSV 文件。

    module_path=None 时，根据用例内容自动匹配模块（resolve_module）。
    module_path 有值时，所有用例统一使用该模块。
    """
    all_cases = []
    for filepath, phase in zip(xmind_files, phases):
        cases = parse_xmind(filepath)
        for case in cases:
            case['phase'] = phase
            all_cases.append(case)

    # 自动模块匹配统计
    module_stats = {}
    # 优先级分布统计（来源：marker / 关键词回退）
    priority_stats = {'1': 0, '2': 0, '3': 0, '4': 0}
    marker_source_count = 0  # 通过 marker 识别的数量
    fallback_source_count = 0  # 通过关键词回退的数量

    with open(output_path, 'w', newline='', encoding='utf-8-sig') as f:
        writer = csv.writer(f, quoting=csv.QUOTE_ALL)

        # 表头（15 列，与禅道导出模板完全一致）
        writer.writerow([
            '平台', '所属模块', '用例名称', '前置条件', '步骤', '预期',
            '关键词', '优先级', '用例类型', '适用阶段', '',
            '类型可选值列表', '阶段可选值列表', '平台', ''
        ])

        for i, case in enumerate(all_cases):
            # 用例名称：[阶段] 验证xxx（多文件合并时区分来源）
            if case['phase']:
                title = f"[{case['phase']}] {case['title']}"
            else:
                title = case['title']

            # 所属模块：自动匹配或统一指定
            resolved_module = resolve_module(case, module_path)
            module_stats[resolved_module] = module_stats.get(resolved_module, 0) + 1

            # 关键词：前缀_阶段 或 前缀_模块
            if case['phase']:
                keyword = f"{keyword_prefix}_{case['phase']}" if keyword_prefix else case['phase']
            else:
                keyword = keyword_prefix or case['module']

            steps = format_numbered_text(case['steps_raw'])
            expected = format_numbered_text(case['expected_raw'])
            priority = get_priority(case)

            # 优先级来源统计
            priority_stats[priority] = priority_stats.get(priority, 0) + 1
            if case.get('marker_id') and case['marker_id'] in MARKER_TO_PRIORITY:
                marker_source_count += 1
            else:
                fallback_source_count += 1

            # 参考值列表仅首行数据填充（与禅道模板一致）
            if i == 0:
                col12, col13, col14 = TYPE_OPTIONS, STAGE_OPTIONS, PLATFORM_OPTIONS
            else:
                col12 = col13 = col14 = ''

            writer.writerow([
                platform, resolved_module, title, case['precondition'],
                steps, expected, keyword, priority, case_type, stage, '',
                col12, col13, col14, ''
            ])

    # 打印模块分配统计
    print(f'已生成 {len(all_cases)} 条测试用例')
    if not module_path:
        print('模块自动匹配结果：')
        for mod, count in sorted(module_stats.items(), key=lambda x: -x[1]):
            print(f'  {mod}: {count} 条')

    # 打印优先级分布
    total = len(all_cases)
    print(f'\n优先级分布（禅道 1=高 / 2=中 / 3=低 / 4=最低）：')
    print(f'  1（P0 核心流程）: {priority_stats["1"]} 条 ({priority_stats["1"]/total*100:.1f}%)')
    print(f'  2（P1 非核心功能）: {priority_stats["2"]} 条 ({priority_stats["2"]/total*100:.1f}%)')
    print(f'  3（P2 异常及边界）: {priority_stats["3"]} 条 ({priority_stats["3"]/total*100:.1f}%)')
    print(f'  4（P3 兜底）: {priority_stats["4"]} 条 ({priority_stats["4"]/total*100:.1f}%)')
    print(f'  优先级来源：marker 识别 {marker_source_count} 条 / 关键词回退 {fallback_source_count} 条')

    print(f'\n输出文件: {output_path}')

    return len(all_cases)


def main():
    parser = argparse.ArgumentParser(
        description='将 XMind 测试用例脑图转换为禅道测试用例导入 CSV'
    )
    parser.add_argument('--xmind', nargs='+', required=True,
                        help='XMind 文件路径（可多个）')
    parser.add_argument('--phase', nargs='+', default=None,
                        help='每个 XMind 文件对应的阶段标签（如：赛中 赛后），数量需与 --xmind 一致')
    parser.add_argument('--output', required=True,
                        help='输出 CSV 文件路径')
    parser.add_argument('--platform', default='小程序(#6)',
                        help='禅道平台（默认：小程序(#6)）')
    parser.add_argument('--module', default=None,
                        help='禅道所属模块路径（默认：自动匹配，根据用例内容关键词匹配 MODULE_KEYWORD_MAP）')
    parser.add_argument('--keyword', default='',
                        help='关键词前缀（如：高尔夫赛事奖项，将自动拼接 _阶段）')
    parser.add_argument('--type', default='功能测试',
                        help='用例类型（默认：功能测试）')
    parser.add_argument('--stage', default='功能测试阶段',
                        help='适用阶段（默认：功能测试阶段）')
    args = parser.parse_args()

    # 阶段标签处理
    if args.phase:
        if len(args.phase) != len(args.xmind):
            print('错误：--phase 数量需与 --xmind 一致', file=sys.stderr)
            sys.exit(1)
        phases = args.phase
    else:
        phases = [''] * len(args.xmind)

    count = build_csv(
        xmind_files=args.xmind,
        phases=phases,
        platform=args.platform,
        module_path=args.module,
        keyword_prefix=args.keyword,
        case_type=args.type,
        stage=args.stage,
        output_path=args.output
    )

    print(f'已生成 {count} 条测试用例')
    print(f'输出文件: {args.output}')


if __name__ == '__main__':
    main()
