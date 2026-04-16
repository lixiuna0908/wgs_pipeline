import pandas as pd
import json
import re

# 英文翻译字典 (简易版，用于生成 JSON key)
def to_key(cn_str):
    # 移除特殊字符
    cn_str = re.sub(r'[^\w\s\u4e00-\u9fa5]', '', cn_str)
    # 对于中文，这里我们直接用拼音库太麻烦，为了省事，如果找不到英文映射，就直接用中文作为 key (很多现代系统支持)
    # 但为了规范，我们写一个基础映射
    mapping = {
        "祖源分析": "ancestryAnalysis",
        "营养代谢": "nutritional_metabolism",
        "健康风险": "health_risks",
        "遗传性疾病": "genetic_diseases",
        "遗传特征": "genetic_traits",
        "遗传倾向": "genetic_propensities",
        "心理特质": "psychological_traits",
        "运动基因": "exercise_genetics",
        "皮肤特性": "skin_characteristics",
        "感染抗性": "anti_infectivity",
        "生活指导": "lifestyle_guidance",
        "饮食偏好": "dietary_preferences",
        "暴露风险": "exposure_risks",
        "药物指南": "medication_guide",
        "体检分析助手": "physical_examination_assistant",
        "研究项目": "research_projects"
    }
    return mapping.get(cn_str, cn_str)

excel_path = '/root/workspace/基因检测检测项目及详细指标.xlsx'
xls = pd.ExcelFile(excel_path)

new_template = {
    "genetic_testing": {
        "cn": "基因检测"
    }
}

# 获取 sheet 列表并过滤
sheets_to_process = [s for s in xls.sheet_names if s not in ['基因检测检测项目', '全基因组WGS']]

for sheet in sheets_to_process:
    df = pd.read_excel(xls, sheet_name=sheet)
    sheet_key = to_key(sheet)
    
    sheet_dict = {"cn": sheet}
    
    # 寻找包含项目的列
    item_col = None
    for col in df.columns:
        if any(keyword in col for keyword in ['项目', '名称', '指标', '示例', '包含内容']):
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
                if p and not p.endswith('等') and not p.startswith('计算示例'):
                    # 将每个项目作为一个字段
                    # 因为没有英文名，我们直接用中文拼音或中文作为 key
                    # 为了简化，这里直接用中文作为 JSON 的 key，或者在外部包一层
                    # 实际上如果原模板是 "lung_cancer": {"cn": "肺癌", "analysis": "", "score": ""}
                    # 我们这里生成相同的结构
                    item_key = "item_" + str(hash(p))[-6:] # 临时用 hash 生成 key，或者直接用中文
                    sheet_dict[p] = {"cn": p, "analysis": "", "score": ""}
                    
    new_template["genetic_testing"][sheet_key] = sheet_dict

# 为了兼容原有的 Ancestry 结构
new_template["genetic_testing"]["ancestryAnalysis"] = {
  "cn": "祖源分析",
  "ancestryComposition": {
    "cn": "祖源成分",
    "chineseNations": {
      "cn": "中华民族",
      "list": [
        {"name": "", "percentage": ""}
      ]
    },
    "worldNations": {
      "cn": "世界其他民族",
      "list": [
        {"name": "", "percentage": ""}
      ]
    }
  },
  "paternalHaplogroup": {"cn": "父亲单倍体", "result": ""},
  "maternalHaplogroup": {"cn": "母亲单倍体", "result": ""}
}

with open('/root/report_template_new.json', 'w', encoding='utf-8') as f:
    json.dump(new_template, f, ensure_ascii=False, indent=2)

print("Generated new template at /root/report_template_new.json")
