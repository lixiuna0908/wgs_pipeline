import json
import tomli
from openai import AsyncOpenAI
import os
from pathlib import Path
import argparse
import asyncio

def load_config():
    with open("config.toml", "rb") as f:
        config = tomli.load(f)
    return config["llm"]

def get_llm_client():
    config = load_config()
    client = AsyncOpenAI(
        api_key=config.get("api_key"),
        base_url=config.get("base_url")
    )
    return client, config.get("model")

def load_json(filepath):
    with open(filepath, 'r', encoding='utf-8') as f:
        return json.load(f)

async def process_template(client, model_name, user_id, wgs_data, template_file, output_dir):
    print(f"Processing template: {template_file.name}...")
    template_data = load_json(template_file)
    
    system_prompt = """
你是一个专业的基因组学数据分析和解读专家。
你的任务是将原始的变异数据（JSON格式）映射并解读为一个预定义的结构化JSON报告模板。

要求：
1. 仔细阅读提供的原始变异数据。
2. 根据变异数据中的基因（GeneSymbol）、临床意义（ClinVar_Significance）等信息，推断其对各个健康、特征、疾病模块的影响。
3. 严格按照提供的JSON模板格式输出，不要改变原有的键名（keys）。
4. 在模板的 "analysis" 字段中填入专业的中文解读分析文本。
5. 在模板的 "level" 字段中填入一个评估分数或风险等级（例如：高、中、低，或者具体的百分比/数值，根据上下文合理编造或推断）。
6. 特别注意：对于祖源分析中的“父系单倍群”和“母系单倍群”，其 "level" 字段**不要**填写风险或可能性，而是**必须填写具体的单倍群基因型号**（例如：O2a2b1a1, D4 等）。如果原始数据中没有明确的单倍群信息，请默认填写中国最常见的单倍群型号（父系默认填写 O 系如 O2a，母系默认填写 D 系如 D4 或 M 系如 M7）。但是，**当用户没有Y染色体的时候，模板中的“父系单倍群”必须填“无”**。
7. **极其重要（祖源分析百分比）**：在处理《祖源分析.json》时，如果 "level" 字段需要填写百分比，请**务必参考原始数据中的 `ancestry` 字段（Pop1 到 Pop26）**。
以下是 Pop1 到 Pop26 对应的真实人群名称映射表，请**严格按照此表将比例映射到模板中具体的民族/人群**：
Pop1: GBR (英国), Pop2: FIN (芬兰), Pop3: CHS (南方汉族), Pop4: PUR (波多黎各), Pop5: CDX (傣族), 
Pop6: CLM (哥伦比亚), Pop7: IBS (伊比利亚), Pop8: PEL (秘鲁), Pop9: PJL (旁遮普), Pop10: KHV (京族), 
Pop11: ACB (非裔加勒比), Pop12: GWD (冈比亚), Pop13: ESN (埃桑), Pop14: BEB (孟加拉), Pop15: MSL (门德), 
Pop16: STU (斯里兰卡泰米尔), Pop17: ITU (印度泰米尔), Pop18: CEU (北西欧), Pop19: YRI (约鲁巴), Pop20: CHB (北京汉族), 
Pop21: JPT (日本), Pop22: LWK (卢希亚), Pop23: ASW (非裔美国), Pop24: MXL (墨西哥), Pop25: TSI (意大利), Pop26: GIH (古吉拉特)。
所有亚群的百分比总和**必须严格等于 100%**。绝对不能出现所有基因都是 0% 的情况。请根据原始数据中的小数（如 0.45 代表 45%）如实转换，如果原始数据中某个亚群的值很低，就如实填写低百分比（如 0.1% 或 <0.1%）。
8. **跨模块联想与推断**：对于像《暴露风险.json》、《饮食偏好.json》、《心理特质.json》等模板，其中的项目可能在原始变异数据中没有直接对应的明确基因。你需要发挥专业知识进行**合理联想与推断**。例如：如果用户携带某种高风险疾病基因（如心血管疾病风险高），则在“暴露风险”中，对于“吸烟”、“高脂饮食”等不良暴露，应推断为“高风险/不建议”，并在 analysis 中结合其疾病基因给出解释。
9. **重要留空规则**：除了《祖源分析.json》外，对于其他所有模板：
   - 如果在原始变异数据中**未检测到**与某项直接相关的基因变异，**并且**通过第8点的“跨模块联想”也**无法推断**出有意义的关联，或者推断出的风险等级较低/正常。
   - 那么，请**务必将该项的 `level` 和 `analysis` 字段留空（即填入空字符串 "" 或 null）**，绝对不要编造正常值或默认分析。
10. 你的输出必须是一个合法的、可解析的JSON字符串，不要包含任何Markdown代码块标记（如 ```json ）。
"""

    # 提取关键信息，确保 LLM 能看到，防止被截断
    ancestry_data = wgs_data.get("ancestry", {})
    
    # 检查是否有 Y 染色体变异
    metadata = wgs_data.get("metadata", {})
    gender = metadata.get("gender", "unknown")
    
    if gender == "male":
        has_y_chromosome = True
    elif gender == "female":
        has_y_chromosome = False
    else:
        # Fallback logic if gender is not in metadata
        haplogroups_path = f"/mnt/oss/reports/{user_id}/{user_id}_haplogroups.json"
        if os.path.exists(haplogroups_path):
            haplo_data = load_json(haplogroups_path)
            if haplo_data.get("paternal_haplogroup") == "Female":
                has_y_chromosome = False
            else:
                has_y_chromosome = any(v.get("CHROM") == "Y" or v.get("CHROM") == "chrY" for v in wgs_data.get("variants", []))
        else:
            has_y_chromosome = any(v.get("CHROM") == "Y" or v.get("CHROM") == "chrY" for v in wgs_data.get("variants", []))

    gender_info = "该用户有Y染色体（男性）。" if has_y_chromosome else "该用户没有Y染色体（女性）。"
    
    user_prompt = f"""
【用户性别与染色体信息】
{gender_info}

【原始变异数据关键提取】
祖源成分 (Ancestry): {json.dumps(ancestry_data, ensure_ascii=False)}

【原始变异数据 (部分截断)】
{json.dumps(wgs_data, ensure_ascii=False)[:10000]} # 截断以防超出Token限制

【目标JSON模板】
{json.dumps(template_data, ensure_ascii=False)}

请根据原始数据填充目标模板中的 level 和 analysis 字段，并直接返回填充后的JSON字符串。
"""

    print(f"Calling LLM to interpret data for user {user_id} using {template_file.name}...")
    
    try:
        response = await client.chat.completions.create(
            model=model_name,
            messages=[
                {"role": "system", "content": "你是一个专业的基因组学数据解读专家。请严格输出合法的JSON格式数据，不要带有任何多余的解释或Markdown标记。"},
                {"role": "user", "content": system_prompt + "\n" + user_prompt}
            ],
            max_tokens=32768,
            stream=False # 异步并发时关闭流式输出以避免终端打印混乱
        )
        
        result_content = response.choices[0].message.content
        
        # Clean up the markdown JSON blocks if present
        if result_content.startswith("```json"):
            result_content = result_content.replace("```json", "", 1)
        if result_content.startswith("```"):
            result_content = result_content.replace("```", "", 1)
        if result_content.endswith("```"):
            result_content = result_content[:-3]
        result_content = result_content.strip()
        
        # 尝试修复由于截断导致的缺失右括号
        open_braces = result_content.count('{')
        close_braces = result_content.count('}')
        if open_braces > close_braces:
            result_content += '}' * (open_braces - close_braces)
            
        # 尝试解析返回的JSON以验证其合法性
        try:
            final_json = json.loads(result_content)
            
            # 保存最终报告
            output_file = output_dir / template_file.name
            with open(output_file, 'w', encoding='utf-8') as f:
                json.dump(final_json, f, ensure_ascii=False, indent=2)
                
            print(f"Successfully generated interpreted report: {output_file}")
            
        except json.JSONDecodeError:
            print(f"Error: The LLM did not return a valid JSON string for {template_file.name}. Raw output:")
            print(result_content)
            
    except Exception as e:
        print(f"Error calling LLM for {template_file.name}: {e}")

async def generate_final_report(user_id):
    # 1. Load the WGS pipeline output
    pipeline_output_path = f"/mnt/oss/reports/{user_id}/{user_id}_report.json"
    if not os.path.exists(pipeline_output_path):
        print(f"Error: Pipeline output not found at {pipeline_output_path}")
        return
        
    wgs_data = load_json(pipeline_output_path)
    
    # 2. Iterate over all templates in the workspace directory
    workspace_dir = Path("/root/workspace")
    output_dir = Path(f"/mnt/oss/reports/{user_id}/interpreted")
    output_dir.mkdir(parents=True, exist_ok=True)
    
    client, model_name = get_llm_client()
    
    tasks = []
    for template_file in workspace_dir.glob("*.json"):
        task = asyncio.create_task(process_template(client, model_name, user_id, wgs_data, template_file, output_dir))
        tasks.append(task)
        
    await asyncio.gather(*tasks)

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Interpret WGS JSON output using LLM")
    parser.add_argument("-u", "--user", required=True, help="User ID (e.g., 10086)")
    args = parser.parse_args()
    
    asyncio.run(generate_final_report(args.user))