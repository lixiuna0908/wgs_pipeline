import pandas as pd
import json

# 读取现有的模板
template_path = "/root/report_template.json"
with open(template_path, 'r', encoding='utf-8') as f:
    template = json.load(f)

# 读取 Excel 文件
excel_path = '/root/workspace/基因检测检测项目及详细指标.xlsx'
xls = pd.ExcelFile(excel_path)

# 因为 Excel 的结构非常复杂，且很多是描述性的文本而不是严格的层级结构（比如 "肺癌、胃癌、肝癌..." 放在一个格子里），
# 如果要完全按照这个 Excel 重构 JSON 模板，我们需要把这些逗号分隔的字符串拆开，或者保留大类。
# 为了保持 JSON 模板的结构化特性，我们提取出大类和细分项。

def get_items_from_sheet(sheet_name):
    df = pd.read_excel(xls, sheet_name=sheet_name)
    items = []
    
    # 尝试找到包含项目的列
    item_col = None
    for col in df.columns:
        if '项目' in col or '名称' in col or '指标' in col or '示例' in col:
            item_col = col
            break
            
    if item_col:
        for val in df[item_col].dropna():
            # 有些是用顿号、逗号分隔的
            parts = str(val).replace('、', ',').replace('，', ',').split(',')
            for p in parts:
                p = p.strip()
                # 去除括号及里面的内容
                if '(' in p: p = p[:p.find('(')].strip()
                if '（' in p: p = p[:p.find('（')].strip()
                if p and p not in items and not p.endswith('等'):
                    items.append(p)
    return items

# 演示提取 '健康风险'
health_risks = get_items_from_sheet('健康风险')
print("Health Risks extracted:", health_risks[:10])

# 如果用户希望用这个 Excel *完全替换* 现有的 JSON 结构，
# 我们需要构建一个新的 JSON 结构。
